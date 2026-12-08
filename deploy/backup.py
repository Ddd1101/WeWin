#!/usr/bin/env python3
"""Create a consistent SQLite/media batch while holding the app write barrier."""
from contextlib import contextmanager
import argparse
import fcntl
import hashlib
import json
import urllib.request
import os
from pathlib import Path
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone


@contextmanager
def database_connection(path, **kwargs):
    connection = sqlite3.connect(path, **kwargs)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def digest(path):
    value = hashlib.sha256()
    with open(path, 'rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def verify_archive(path):
    with tarfile.open(path, 'r:gz') as archive:
        members = archive.getmembers()
        names = [member.name for member in members]
        if len(names) != len(set(names)):
            raise ValueError('Duplicate archive paths')
        for member in members:
            p = Path(member.name)
            if p.is_absolute() or '..' in p.parts or not member.isfile():
                raise ValueError('Unsafe archive entry')
        manifest = json.load(archive.extractfile('manifest.json'))
        if set(names) != set(manifest['files']) | {'manifest.json'}:
            raise ValueError('Manifest does not match archive')
        for name, expected in manifest['files'].items():
            h = hashlib.sha256()
            stream = archive.extractfile(name)
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                h.update(chunk)
            if h.hexdigest() != expected:
                raise ValueError('Checksum mismatch: ' + name)
    return manifest


def _prune_local(output, retain, reserve, budget):
    archives = sorted(output.glob('*.tar.gz'))
    def usage():
        return sum(p.stat().st_size for p in output.rglob('*') if p.is_file())
    while len(archives) > 1 and (len(archives) >= retain or usage() + reserve > budget):
        old = archives.pop(0)
        old.unlink()
        old.with_name(old.name.replace('.tar.gz', '.json')).unlink(missing_ok=True)
    if usage() + reserve > budget:
        raise OSError('Database backup staging budget exhausted')


def create_batch(database, media, output, lock_path, status_path=None, *, local_only=True, retain=24, budget=512 * 1024 * 1024):
    output.mkdir(parents=True, exist_ok=True)
    origin = os.getenv('MEDIA_ORIGIN_URL', '').rstrip('/')
    # Local retention must not depend on acknowledgements from offline nodes.
    if retain < 2:
        raise ValueError('At least two backup batches must be retained')
    if local_only:
        _prune_local(output, retain, database.stat().st_size * 2 + 1024 * 1024, budget)
    elif sum(p.stat().st_size for p in output.rglob('*') if p.is_file()) + database.stat().st_size * 2 > budget:
        raise OSError('Database backup staging budget exhausted')
    batch = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    with tempfile.TemporaryDirectory(dir=output, prefix='.staging-') as staging:
        stage = Path(staging)
        with open(lock_path, 'a') as lock:
            # SQLite online backup is consistent; local metadata lives in that snapshot.
            # A shared barrier permits business requests while local backups run.
            fcntl.flock(lock, fcntl.LOCK_SH if local_only else fcntl.LOCK_EX)
            with database_connection('file:' + str(database) + '?mode=ro', uri=True) as source:
                with database_connection(str(stage / 'db.sqlite3')) as target:
                    source.backup(target)
                    if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                        raise ValueError('Database integrity check failed')
                    if target.execute('PRAGMA foreign_key_check').fetchall():
                        raise ValueError('Database foreign key check failed')
            if local_only:
                with database_connection(str(stage / 'db.sqlite3')) as db:
                    references = [r[0] for r in db.execute("SELECT DISTINCT image FROM product WHERE image IS NOT NULL AND image != ''")]
                    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    catalog = {r[0]: {'name': r[0], 'sha256': r[1], 'size': r[2]} for r in db.execute('SELECT name,sha256,size FROM media_object')} if 'media_object' in tables else {}
            elif origin:
                request = urllib.request.Request(origin + '/manifest', headers={'Authorization': 'Bearer ' + os.environ['MEDIA_ORIGIN_READ_TOKEN']})
                with urllib.request.urlopen(request, timeout=10) as response:
                    origin_manifest = json.load(response)
                with database_connection('file:' + str(stage / 'db.sqlite3') + '?mode=ro', uri=True) as db:
                    references = [r[0] for r in db.execute("SELECT DISTINCT image FROM product WHERE image IS NOT NULL AND image != ''")]
                manifest_by_name = {r['name']: r for r in origin_manifest['files']}
                media_inventory = {'storage': 'n1', 'references': references, 'files': origin_manifest['files'],
                                   'missing': [name for name in references if name not in manifest_by_name]}
                (stage / 'media-manifest.json').write_text(json.dumps(media_inventory, ensure_ascii=False, indent=2))
            else:
                shutil.copytree(media, stage / 'media')
            fcntl.flock(lock, fcntl.LOCK_UN)
        if local_only:
            from media_files import find_image
            inventory = {'storage': 'local-replicated', 'references': references, 'files': [], 'missing': [], 'unknown': []}
            # Network-free and outside the backup write barrier.
            for name in references:
                try:
                    source = find_image(media, name)
                    entry = catalog.get(name)
                    if entry and entry['sha256']:
                        inventory['files'].append(entry)
                    if source is None:
                        inventory['missing'].append(name)
                        if not entry or not entry['sha256']:
                            inventory['unknown'].append(name)
                    elif not entry or not entry['sha256']:
                        inventory['files'].append({'name': name, 'sha256': digest(source), 'size': source.stat().st_size})
                except (OSError, ValueError):
                    inventory['missing'].append(name)
                    inventory['unknown'].append(name)
            inventory['complete'] = not inventory['missing'] and not inventory['unknown']
            (stage / 'media-manifest.json').write_text(json.dumps(inventory, ensure_ascii=False, indent=2))
        files = {str(p.relative_to(stage)): digest(p) for p in sorted(stage.rglob('*')) if p.is_file()}
        manifest = {'batch': batch, 'created_at': datetime.now(timezone.utc).isoformat(), 'files': files}
        (stage / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
        temporary = output / ('.' + batch + '.part')
        with tarfile.open(temporary, 'w:gz') as archive:
            for p in sorted(stage.rglob('*')):
                if p.is_file():
                    archive.add(p, arcname=str(p.relative_to(stage)), recursive=False)
        verify_archive(temporary)
        archive_path = output / (batch + '.tar.gz')
        temporary.rename(archive_path)
        info = {'batch': batch, 'sha256': digest(archive_path), 'size': archive_path.stat().st_size}
        (output / (batch + '.json')).write_text(json.dumps(info))
        (output / 'latest.json.tmp').write_text(json.dumps(info))
        (output / 'latest.json.tmp').replace(output / 'latest.json')
        # Never expire a batch that N1 has not acknowledged. Keep 14 confirmed
        # batches locally; an unavailable N1 must not silently discard the queue.
        if local_only:
            if status_path:
                status_path.parent.mkdir(parents=True, exist_ok=True)
                local_status = dict(info, completed_at=datetime.now(timezone.utc).timestamp(), source_created_at=datetime.strptime(batch, '%Y%m%dT%H%M%S%fZ').replace(tzinfo=timezone.utc).timestamp())
                temporary_status = status_path.with_name(status_path.name + '.tmp')
                temporary_status.write_text(json.dumps(local_status))
                os.chmod(temporary_status, 0o640)
                temporary_status.replace(status_path)
            return info
        acknowledged = ''
        if status_path and status_path.exists():
            acknowledged = json.loads(status_path.read_text()).get('batch', '')
        for old in sorted(output.glob('*.tar.gz'))[:-14]:
            if old.name.removesuffix('.tar.gz') <= acknowledged:
                old.unlink()
                old.with_name(old.name.replace('.tar.gz', '.json')).unlink(missing_ok=True)
        return info


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--media', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--lock', required=True)
    parser.add_argument('--status', type=Path)
    parser.add_argument('--retain', type=int, default=24)
    parser.add_argument('--include-local-images', action='store_true', help='Legacy full local archive; not used in production')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with open(args.output / '.backup.lock', 'a') as backup_lock:
        fcntl.flock(backup_lock, fcntl.LOCK_EX)
        print(json.dumps(create_batch(args.database, args.media, args.output, args.lock, args.status, local_only=not args.include_local_images, retain=args.retain)))
