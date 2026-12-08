import hashlib
import json
import sqlite3
import tarfile
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from backup import create_batch, database_connection
from restore_backup import restore


class LocalBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.db=self.root/'db.sqlite3';self.media=self.root/'media'
        (self.media/'products').mkdir(parents=True)
        self.content=b'example image bytes';(self.media/'products/image.png').write_bytes(self.content)
        with database_connection(self.db) as db:
            db.execute('CREATE TABLE product (id INTEGER PRIMARY KEY, image TEXT)')
            db.execute('INSERT INTO product VALUES (1,?)',('products/image.png',))
        self.output=self.root/'backups';self.status=self.root/'status.json'
    def backup(self,**kwargs):
        return create_batch(self.db,self.media,self.output,self.root/'lock',self.status,**kwargs)
    def test_offline_origin_does_not_block_local_database_backup(self):
        with patch.dict('os.environ',{'MEDIA_ORIGIN_URL':'http://127.0.0.1:1'}),patch('urllib.request.urlopen',side_effect=AssertionError('Network forbidden')):
            info=self.backup()
        with tarfile.open(self.output/(info['batch']+'.tar.gz')) as packed:
            self.assertIn('db.sqlite3',packed.getnames())
            self.assertIn('media-manifest.json',packed.getnames())
            self.assertNotIn('media/products/image.png',packed.getnames())
        self.assertEqual(json.loads(self.status.read_text())['batch'],info['batch'])
    def test_missing_images_do_not_prevent_snapshot_and_are_reported(self):
        (self.media/'products/image.png').unlink()
        info=self.backup();report=restore(self.output/(info['batch']+'.tar.gz'),self.root/'restore',self.media)
        self.assertFalse(report['media_verified'])
        self.assertEqual(report['missing_images'],['products/image.png'])
    def test_local_retention_rotates_without_remote_acknowledgement(self):
        for _ in range(4): self.backup(retain=2)
        self.assertEqual(len(list(self.output.glob('*.tar.gz'))),2)
    def test_restore_verifies_original_and_trash_and_clears_old_leases(self):
        with database_connection(self.db) as db:
            db.execute('CREATE TABLE media_replica (id INTEGER PRIMARY KEY,status TEXT)')
            db.execute("INSERT INTO media_replica VALUES (1,'working')")
        info=self.backup()
        trash=self.media/'.trash'/'old';trash.mkdir(parents=True)
        (self.media/'products/image.png').rename(trash/'image')
        (trash/'metadata.json').write_text(json.dumps({'name':'products/image.png'}))
        destination=self.root/'restored'
        report=restore(self.output/(info['batch']+'.tar.gz'),destination,self.media)
        self.assertTrue(report['media_verified'])
        self.assertEqual((destination/'media/products/image.png').read_bytes(),self.content)
        with database_connection(destination/'db.sqlite3') as db:
            self.assertEqual(db.execute('SELECT count(*) FROM media_replica').fetchone()[0],0)
    def test_corrupt_image_is_reported_without_false_verification(self):
        info=self.backup();(self.media/'products/image.png').write_bytes(b'changed')
        report=restore(self.output/(info['batch']+'.tar.gz'),self.root/'bad-restore',self.media)
        self.assertFalse(report['media_verified'])
        self.assertEqual(report['corrupt_images'],['products/image.png'])
    def test_manifest_only_restore_is_not_image_recovery(self):
        info=self.backup();report=restore(self.output/(info['batch']+'.tar.gz'),self.root/'db-only')
        self.assertFalse(report['media_verified'])
        self.assertEqual(report['missing_images'],['products/image.png'])
    def test_snapshot_keeps_known_hash_for_temporarily_missing_file(self):
        with database_connection(self.db) as db:
            db.execute('CREATE TABLE media_object (name TEXT,sha256 TEXT,size INTEGER)')
            db.execute('INSERT INTO media_object VALUES (?,?,?)',('products/image.png',hashlib.sha256(self.content).hexdigest(),len(self.content)))
        (self.media/'products/image.png').unlink();info=self.backup()
        with tarfile.open(self.output/(info['batch']+'.tar.gz')) as archive:
            manifest=json.load(archive.extractfile('media-manifest.json'))
        self.assertEqual(manifest['files'][0]['sha256'],hashlib.sha256(self.content).hexdigest())
        self.assertEqual(manifest['unknown'],[])
    def test_invalid_image_reference_cannot_escape_restore_root(self):
        with database_connection(self.db) as db: db.execute("UPDATE product SET image='../../outside.png'")
        info=self.backup()
        with tarfile.open(self.output/(info['batch']+'.tar.gz')) as archive:
            manifest=json.load(archive.extractfile('media-manifest.json'))
        self.assertEqual(manifest['missing'],['../../outside.png'])
        self.assertEqual(manifest['files'],[])

    def test_backup_and_restore_close_database_connections(self):
        opened=[]
        original=sqlite3.connect
        def connect(*args,**kwargs):
            connection=original(*args,**kwargs);opened.append(connection);return connection
        with patch('backup.sqlite3.connect',side_effect=connect):
            info=self.backup()
            restore(self.output/(info['batch']+'.tar.gz'),self.root/'closed',self.media)
        for connection in opened:
            with self.assertRaises(sqlite3.ProgrammingError): connection.execute('SELECT 1')

    def test_online_local_backup_allows_shared_business_barrier(self):
        import fcntl
        from contextlib import contextmanager
        import backup
        original=backup.database_connection
        @contextmanager
        def connection(*args,**kwargs):
            with original(*args,**kwargs) as db:
                with open(self.root/'lock','a') as business:
                    fcntl.flock(business,fcntl.LOCK_SH | fcntl.LOCK_NB)
                    yield db
        with patch('backup.database_connection',side_effect=connection): self.backup()
