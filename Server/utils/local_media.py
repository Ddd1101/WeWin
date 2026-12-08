"""Immutable local media publishing and recovery, with bounded disk use."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import time
import uuid
from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation


def media_path(name, root=None):
    if not isinstance(name, str):
        raise SuspiciousFileOperation('Invalid media key')
    key = PurePosixPath(name)
    if not isinstance(name, str) or not name.startswith('products/') or '\\' in name or key.is_absolute() or any(p in ('', '.', '..') or p.startswith('.') for p in name.split('/')):
        raise SuspiciousFileOperation('Invalid media key')
    if key.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.gif', '.webp'):
        raise SuspiciousFileOperation('Invalid media extension')
    target = Path(root if root is not None else settings.MEDIA_ROOT)
    for part in key.parts:
        target = target / part
        if target.is_symlink():
            raise SuspiciousFileOperation('Symbolic media path rejected')
    return target


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(name, content, expected=None):
    from .media import StorageUnavailable, validate_image
    target = media_path(name)
    extension = validate_image(content)
    if target.suffix.lower() != extension and not (extension == '.jpg' and target.suffix.lower() == '.jpeg'):
        raise StorageUnavailable('图片内容与扩展名不一致')
    root = Path(settings.MEDIA_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root).free - content.size < settings.MEDIA_MIN_FREE_BYTES:
        raise StorageUnavailable('本地图片空间不足，请扩容后重试')
    staging = root / '.tmp'
    if staging.is_symlink():
        raise StorageUnavailable('图片暂存目录异常')
    staging.mkdir(exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=staging, prefix='upload-', delete=False) as out:
            temporary = Path(out.name)
            h = hashlib.sha256()
            size = 0
            content.seek(0)
            for chunk in content.chunks():
                size += len(chunk)
                if size > settings.PRODUCT_IMAGE_MAX_BYTES or size > content.size:
                    raise StorageUnavailable('图片大小不一致')
                out.write(chunk)
                h.update(chunk)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temporary, 0o640)
        checksum = h.hexdigest()
        if size != content.size or (expected and checksum != expected):
            raise StorageUnavailable('图片哈希校验失败')
        existing = digest(target) if target.is_file() else None
        install_prepared(name, temporary, checksum, existing)
        return checksum, size
    except OSError as exc:
        if isinstance(exc, StorageUnavailable):
            raise
        raise StorageUnavailable('本地图片写入失败，请稍后重试') from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def install_prepared(name, temporary, checksum, existing_checksum=None):
    target = media_path(name)
    target.parent.mkdir(parents=True, exist_ok=True)
    media_path(name)
    try:
        os.link(temporary, target)
    except FileExistsError:
        if existing_checksum != checksum:
            from .media import StorageUnavailable
            raise StorageUnavailable('图片路径已存在，需重新核对')
    sync_directory(target.parent)


def trash_file(name, metadata=None):
    target = media_path(name)
    if not target.exists():
        return
    trash_root = Path(settings.MEDIA_ROOT) / '.trash'
    if trash_root.is_symlink():
        raise OSError('Invalid media trash directory')
    directory = trash_root / uuid.uuid4().hex
    directory.mkdir(parents=True)
    metadata = dict(metadata or {})
    metadata.update(name=name, deleted_at=time.time())
    (directory / 'metadata.json').write_text(json.dumps(metadata))
    target.rename(directory / 'image')
    sync_directory(target.parent)
    sync_directory(directory)


def prune_trash():
    root = Path(settings.MEDIA_ROOT)
    now = time.time()
    items = []
    for meta in (root / '.trash').glob('*/metadata.json'):
        try:
            value = json.loads(meta.read_text())
            image = meta.parent / 'image'
            if image.is_symlink() or meta.is_symlink() or meta.parent.is_symlink():
                continue
            items.append((value['deleted_at'], meta.parent, image.stat().st_size if image.exists() else 0))
        except (OSError, ValueError, KeyError):
            continue
    total = sum(item[2] for item in items)
    for deleted_at, directory, size in sorted(items):
        if now - deleted_at > 7 * 86400 or total > 5 * 1024**3:
            shutil.rmtree(directory)
            total -= size
    for temporary in (root / '.tmp').glob('upload-*'):
        if not temporary.is_symlink() and now - temporary.stat().st_mtime > 86400:
            temporary.unlink(missing_ok=True)
