#!/usr/bin/env python3
"""Restore only into a new directory, verify every file, then check SQLite."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tarfile
from backup import verify_archive, database_connection


def restore(archive_path, destination, media_root=None):
    manifest = verify_archive(archive_path)
    destination.mkdir(parents=True, exist_ok=False)
    # verify_archive has rejected absolute paths, traversal, links and duplicates.
    with tarfile.open(archive_path, 'r:gz') as archive:
        for member in archive.getmembers():
            target = destination / member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, 'wb') as out:
                shutil.copyfileobj(archive.extractfile(member), out)
    with database_connection('file:' + str(destination / 'db.sqlite3') + '?mode=ro', uri=True) as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        counts = {table: db.execute('SELECT COUNT(*) FROM "' + table.replace('"', '""') + '"').fetchone()[0] for table in tables}
        images = [row[0] for row in db.execute("SELECT image FROM product WHERE image IS NOT NULL AND image != ''")]
    external = (destination / 'media-manifest.json').exists()
    source_media = media_root if media_root else destination / 'media'
    missing = [name for name in images if not (source_media / name).is_file()]
    if external and not media_root:
        inventory = json.loads((destination / 'media-manifest.json').read_text())
        missing = sorted(set(inventory['references']))
        verified = False
    verified = not external or media_root is not None
    corrupt = []
    if external and media_root:
        from media_files import find_image, image_path
        from backup import digest
        inventory = json.loads((destination / 'media-manifest.json').read_text())
        missing = []
        for item in inventory['files']:
            source = find_image(media_root, item['name'])
            if source is None:
                missing.append(item['name'])
                continue
            if digest(source) != item['sha256']:
                corrupt.append(item['name'])
                continue
            recovered = image_path(destination / 'media', item['name'])
            recovered.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, recovered)
        missing = sorted(set(missing) | {name for name in images if not image_path(destination / 'media', name).is_file()})
        verified = not missing and not corrupt
    elif not external:
        verified = not missing
    # Restored task leases must never replay old deletions without reconciliation.
    with database_connection(str(destination / 'db.sqlite3')) as db:
        if 'media_replica' in tables:
            db.execute('DELETE FROM media_replica')
    result = {'batch': manifest['batch'], 'integrity': 'ok', 'foreign_keys': 'ok', 'tables': counts, 'image_references': len(images), 'missing_images': missing, 'media_verified': verified, 'corrupt_images': corrupt, 'media_external': external}
    (destination / 'restore-report.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    return result


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--media-root', type=Path, help='Required to verify external N1 originals against the manifest')
    args = parser.parse_args()
    print(json.dumps(restore(args.archive, args.destination, args.media_root), ensure_ascii=False))
