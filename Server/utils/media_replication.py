"""Local-first media catalog and restart-safe replication to registered nodes."""
import json
import logging
import os
import shutil
from datetime import timedelta
from pathlib import Path
import re
import uuid
from urllib.parse import quote, urlparse

import requests
from django.conf import settings
from django.core.files import File
from django.db import close_old_connections, transaction
from django.db.models import Q
from django.utils import timezone
from .local_media import digest, media_path, install_prepared, trash_file

logger = logging.getLogger(__name__)


def nodes():
    path = getattr(settings, 'MEDIA_NODES_FILE', '')
    if not path:
        return []
    values = json.loads(Path(path).read_text())['nodes']
    result, seen = [], set()
    for entry in values:
        if not entry.get('enabled', True):
            continue
        node = dict(entry)
        parsed = urlparse(node['url'])
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', node['id']) or node['id'] in seen:
            raise ValueError('Invalid or duplicate media node ID')
        if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port or parsed.path not in ('', '/') or parsed.query or parsed.fragment or parsed.username:
            raise ValueError('Media nodes require a dedicated loopback tunnel')
        node['url'] = node['url'].rstrip('/')
        if node.get('backup_ack_file') and not Path(node['backup_ack_file']).is_absolute():
            raise ValueError('Backup acknowledgement must use an absolute path')
        if not Path(node['credentials_file']).is_absolute():
            raise ValueError('Media credentials must use an absolute path')
        seen.add(node['id'])
        result.append(node)
    return result


def safe_nodes():
    try:
        return nodes()
    except (OSError, ValueError, KeyError, TypeError):
        logger.error('Media node configuration unavailable; local writes remain enabled')
        return []


def node_request(node, method, route, **kwargs):
    credentials = json.loads(Path(node['credentials_file']).read_text())
    token = credentials['read_token' if method in ('GET', 'HEAD') else 'write_token']
    if not isinstance(token, str) or len(token) < 32:
        raise ValueError('Invalid node credential')
    headers = kwargs.pop('headers', {})
    headers['Authorization'] = 'Bearer ' + token
    session = requests.Session()
    session.trust_env = False
    try:
        response = session.request(method, node['url'] + route, headers=headers,
                                   timeout=kwargs.pop('timeout', (1, 120 if method == 'PUT' else 5)), allow_redirects=False, **kwargs)
        return response
    finally:
        session.close()


def ensure_replicas(obj, configured):
    from store.models import MediaReplica
    for node in configured:
        replica, created = MediaReplica.objects.get_or_create(media=obj, node_id=node['id'], defaults={'generation': obj.generation, 'due_at': timezone.now()})
        if not created and replica.generation != obj.generation:
            MediaReplica.objects.filter(pk=replica.pk).update(generation=obj.generation, status='pending', attempts=0, due_at=timezone.now(), lease_until=None, lease_token='', last_error='')


def register_object(name, checksum, size):
    from store.models import MediaObject
    with transaction.atomic():
        obj, created = MediaObject.objects.get_or_create(name=name, defaults={'sha256': checksum, 'size': size, 'state': 'active'})
        if not created:
            if obj.sha256 and obj.sha256 != checksum:
                raise ValueError('Immutable media hash changed')
            if obj.state != 'active' or not obj.sha256:
                obj.generation += 1
                obj.sha256, obj.size, obj.state = checksum, size, 'active'
                obj.save()
        ensure_replicas(obj, safe_nodes())
    return obj


def retire_object(name):
    from store.models import MediaObject, Product
    path = media_path(name)
    metadata = {}
    if path.is_file():
        metadata = {'sha256': digest(path), 'size': path.stat().st_size}
    # Hashing is outside the transaction; only atomic rename and DB updates remain.
    with transaction.atomic():
        if Product.objects.filter(image=name).exists():
            return False
        obj, _ = MediaObject.objects.get_or_create(name=name, defaults={'state': 'deleted'})
        if obj.state != 'deleted':
            obj.state = 'deleted'
            obj.generation += 1
            obj.save()
        trash_file(name, metadata)
        ensure_replicas(obj, safe_nodes())
    return True


def refresh_catalog(configured):
    from store.models import MediaObject, Product
    references = set(Product.objects.exclude(image='').exclude(image__isnull=True).values_list('image', flat=True))
    for name in references:
        try:
            path = media_path(name)
            obj = MediaObject.objects.filter(name=name).first()
            if path.is_file():
                if obj is None or obj.state != 'active' or not obj.sha256:
                    register_object(name, digest(path), path.stat().st_size)
            else:
                obj, _ = MediaObject.objects.get_or_create(name=name, defaults={'state': 'missing'})
                if obj.state == 'active':
                    obj.state = 'missing'
                    obj.generation += 1
                    obj.save()
        except (OSError, ValueError):
            logger.error('Local media catalog reconciliation failed')
    for obj in MediaObject.objects.filter(Q(name__in=references) | Q(state='deleted')):
        with transaction.atomic():
            ensure_replicas(obj, configured)


def recover(obj, node):
    import tempfile
    import hashlib
    metadata = None
    with node_request(node, 'GET', '/manifest') as response:
        response.raise_for_status()
        for item in response.json()['files']:
            if item['name'] == obj.name:
                metadata = item
                break
    if metadata is None:
        raise FileNotFoundError('Node has no copy')
    expected = obj.sha256 or metadata['sha256']
    if not re.fullmatch('[0-9a-f]{64}', expected) or metadata['sha256'] != expected or not 0 <= metadata['size'] <= settings.PRODUCT_IMAGE_MAX_BYTES:
        raise ValueError('Invalid recovery manifest')
    if shutil.disk_usage(settings.MEDIA_ROOT).free - metadata['size'] < settings.MEDIA_MIN_FREE_BYTES:
        raise OSError('Insufficient recovery capacity')
    staging = Path(settings.MEDIA_ROOT) / '.tmp'
    if staging.is_symlink():
        raise OSError('Invalid recovery staging directory')
    staging.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=staging, prefix='upload-', delete=False) as out:
            temporary = Path(out.name)
            h, size = hashlib.sha256(), 0
            with node_request(node, 'GET', '/objects/' + quote(obj.name, safe='/'), stream=True) as response:
                response.raise_for_status()
                for chunk in response.iter_content(1024 * 1024):
                    size += len(chunk)
                    if size > metadata['size'] or size > settings.PRODUCT_IMAGE_MAX_BYTES:
                        raise ValueError('Recovery exceeds size limit')
                    out.write(chunk)
                    h.update(chunk)
            out.flush()
            os.fsync(out.fileno())
        if size != metadata['size'] or h.hexdigest() != expected:
            raise ValueError('Recovery checksum mismatch')
        from .media import validate_image
        with open(temporary, 'rb') as stream:
            extension = validate_image(File(stream))
        if Path(obj.name).suffix.lower() != extension and not (extension == '.jpg' and Path(obj.name).suffix.lower() == '.jpeg'):
            raise ValueError('Recovery content does not match extension')
        os.chmod(temporary, 0o640)
        target = media_path(obj.name)
        existing = digest(target) if target.is_file() else None
        from store.models import MediaObject, Product
        with transaction.atomic():
            current = MediaObject.objects.get(pk=obj.pk)
            if current.generation != obj.generation or current.state != 'missing' or not Product.objects.filter(image=obj.name).exists():
                return  # A deletion while downloading must not revive this image.
            install_prepared(obj.name, temporary, expected, existing)
            register_object(obj.name, expected, size)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def sync_one(replica_id, node):
    from store.models import MediaReplica, Product
    close_old_connections()
    token = uuid.uuid4().hex
    now = timezone.now()
    try:
        with transaction.atomic():
            task = MediaReplica.objects.select_related('media').get(pk=replica_id)
            if task.due_at > now or task.status == 'synced' or (task.status == 'working' and task.lease_until and task.lease_until > now):
                return
            generation = task.generation
            MediaReplica.objects.filter(pk=task.pk).update(status='working', lease_until=now + timedelta(minutes=5), lease_token=token)
        obj = task.media
        if obj.state == 'missing':
            recover(obj, node)
            return
        route = '/objects/' + quote(obj.name, safe='/')
        if obj.state == 'deleted':
            if Product.objects.filter(image=obj.name).exists():
                raise ValueError('Object is referenced again; reconciliation required')
            with node_request(node, 'DELETE', route) as response:
                if response.status_code not in (204, 404):
                    raise OSError('Node deletion failed')
        else:
            if not Product.objects.filter(image=obj.name).exists():
                raise ValueError('Orphan object awaits cleanup')
            path = media_path(obj.name)
            if digest(path) != obj.sha256:
                raise ValueError('Local checksum mismatch')
            with open(path, 'rb') as source:
                with node_request(node, 'PUT', route, data=source, headers={'X-Content-SHA256': obj.sha256, 'Content-Length': str(obj.size)}) as response:
                    if response.status_code not in (200, 201) or response.json().get('sha256') != obj.sha256:
                        raise ValueError('Node did not confirm checksum')
        MediaReplica.objects.filter(pk=task.pk, generation=generation, lease_token=token).update(status='synced', verified_at=timezone.now(), lease_until=None, lease_token='', last_error='', attempts=0)
    except Exception as exc:
        task = MediaReplica.objects.filter(pk=replica_id, lease_token=token).first()
        if task:
            attempts = min(task.attempts + 1, 20)
            MediaReplica.objects.filter(pk=task.pk, lease_token=token).update(status='pending', attempts=attempts, due_at=timezone.now() + timedelta(seconds=min(300, 5 * 2**min(attempts-1, 6))), lease_until=None, lease_token='', last_error=type(exc).__name__)
        logger.warning('Media replica deferred: node=%s error=%s', node['id'], type(exc).__name__)
    finally:
        close_old_connections()


def status(configured, healthy, config_error=False):
    from store.models import MediaObject, MediaReplica
    configured_ids = [n['id'] for n in configured]
    pending = MediaReplica.objects.filter(node_id__in=configured_ids).exclude(status='synced').count()
    try:
        latest_backup = json.loads(Path(settings.BACKUP_STATUS_FILE).read_text()).get('batch', '')
    except (OSError, ValueError):
        latest_backup = ''
    pending_backup = 0
    for node in configured:
        ack_path = node.get('backup_ack_file', str(Path(settings.MEDIA_ROOT).parent / ('backup-node-' + node['id'] + '.json')))
        try:
            ack = json.loads(Path(ack_path).read_text()).get('batch', '')
        except (OSError, ValueError):
            ack = ''
        if not latest_backup or ack != latest_backup:
            pending_backup += 1
    result = {'ok': not config_error and (not configured or (len(healthy) == len(configured) and pending == 0 and pending_backup == 0)),
              'mode': 'local_only' if not configured else 'replicated' if len(healthy) == len(configured) else 'degraded',
              'pending_backup_nodes': pending_backup, 'configured_nodes': len(configured), 'healthy_nodes': len(healthy), 'pending': pending,
              'missing_images': MediaObject.objects.filter(state='missing').count(), 'checked_at': timezone.now().timestamp()}
    output = getattr(settings, 'MEDIA_REPLICATION_STATUS_FILE', '')
    if output:
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
        temporary.write_text(json.dumps(result))
        temporary.replace(path)
    return result


def sync_cycle(executor=None, running=None):
    from store.models import MediaReplica
    running = running if running is not None else {}
    config_error = False
    try:
        configured = nodes()
    except (OSError, ValueError, KeyError, TypeError):
        configured, config_error = [], True
    refresh_catalog(configured)
    healthy = {}
    for node in configured:
        try:
            with node_request(node, 'GET', '/health', timeout=(1, 2)) as response:
                if response.status_code == 200:
                    healthy[node['id']] = node
        except Exception:
            pass
    for key, future in list(running.items()):
        if future.done():
            future.result()
            running.pop(key)
    now = timezone.now()
    tasks = MediaReplica.objects.filter(node_id__in=healthy, due_at__lte=now).filter(Q(status='pending') | Q(status='working', lease_until__lte=now)).order_by('due_at', 'id')
    slots = max(0, 2 - len(running))
    for task in tasks[:slots]:
        if executor:
            running[task.pk] = executor.submit(sync_one, task.pk, healthy[task.node_id])
        else:
            sync_one(task.pk, healthy[task.node_id])
    return status(configured, healthy, config_error)
