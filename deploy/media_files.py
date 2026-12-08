"""Validate image paths and locate local originals or recycled files."""
import json
from pathlib import Path, PurePosixPath


def image_path(root, name):
    if not isinstance(name, str) or not name.startswith('products/') or '\\' in name or any(p in ('', '.', '..') or p.startswith('.') for p in name.split('/')):
        raise ValueError('Unsafe media reference')
    key = PurePosixPath(name)
    if key.is_absolute() or key.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.gif', '.webp'):
        raise ValueError('Unsafe media extension')
    path = Path(root)
    for part in key.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError('Symbolic image paths rejected')
    return path


def find_image(root, name):
    path = image_path(root, name)
    if path.is_file():
        return path
    for metadata in sorted((Path(root) / '.trash').glob('*/metadata.json'), reverse=True):
        if metadata.is_symlink() or metadata.parent.is_symlink():
            continue
        try:
            record = json.loads(metadata.read_text())
        except (OSError, ValueError):
            continue
        candidate = metadata.parent / 'image'
        if record.get('name') == name and candidate.is_file() and not candidate.is_symlink():
            return candidate
    return None
