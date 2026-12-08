import hashlib
import json
import tempfile
import threading
from contextlib import contextmanager
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from django.conf import settings
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from account.models import User, UserType
from company.models import Company
from store.models import Product, MediaObject, MediaReplica
from store.test_deployment import png
from utils.local_media import media_path, publish
from utils.media_replication import sync_cycle, sync_one, retire_object


@override_settings(SECURE_SSL_REDIRECT=False, MEDIA_STORAGE_MODE='local', MEDIA_MIN_FREE_BYTES=0,
                   MEDIA_PROBE_FILE='', MEDIA_REQUIRE_MOUNT=False, MEDIA_WRITE_STATUS_FILE='', WRITE_LOCK_FILE='',
                   STORAGES={'default': {'BACKEND': 'utils.media.ProductImageStorage'},
                             'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class LocalMediaTests(TransactionTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.media = self.root / 'media'
        self.media.mkdir()
        self.config = override_settings(MEDIA_ROOT=self.media, MEDIA_CLEANUP_DIR=self.root/'cleanup', MEDIA_NODES_FILE='', MEDIA_REPLICATION_STATUS_FILE=str(self.root/'status.json'))
        self.config.enable()
        self.addCleanup(self.config.disable)
        self.company = Company.objects.create(name='Local media', code='local-media')
        self.user = User.objects.create_user(username='local-media-test', company=self.company, user_type=UserType.ENTERPRISE_LEADER)
        self.client.defaults['HTTP_AUTHORIZATION'] = 'Bearer ' + jwt.encode({'user_id': self.user.pk}, settings.SECRET_KEY, algorithm='HS256')
        self.product = Product.objects.create(code='local-media', name='Local', product_type='accessory', company=self.company, selling_price=1, image=png())

    def update(self, **data):
        return self.client.post(f'/api/store/products/{self.product.pk}/update/', data)

    def node(self):
        self.node_files, self.node_puts, self.node_deletes = {}, [], []
        self.node_alive, self.bad_ack, self.bad_download = True, False, False
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def respond(self, status, data=b''):
                self.send_response(status)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            def do_GET(self):
                if not owner.node_alive:
                    self.respond(503); return
                if self.path == '/health':
                    self.respond(200, b'{"ok":true}'); return
                if self.path == '/manifest':
                    files = [{'name': k, 'size': len(v), 'sha256': hashlib.sha256(v).hexdigest()} for k,v in owner.node_files.items()]
                    self.respond(200, json.dumps({'files': files}).encode()); return
                key = self.path.removeprefix('/objects/')
                if key not in owner.node_files:
                    self.respond(404); return
                self.respond(200, b'corrupt' if owner.bad_download else owner.node_files[key])
            def do_PUT(self):
                key = self.path.removeprefix('/objects/')
                data = self.rfile.read(int(self.headers['Content-Length']))
                owner.node_puts.append(key)
                owner.node_files[key] = data
                checksum = '0'*64 if owner.bad_ack else hashlib.sha256(data).hexdigest()
                self.respond(201, json.dumps({'sha256': checksum}).encode())
            def do_DELETE(self):
                key = self.path.removeprefix('/objects/')
                owner.node_deletes.append(key)
                owner.node_files.pop(key, None)
                self.respond(204)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def stop():
            server.shutdown(); server.server_close(); thread.join()
        self.addCleanup(stop)
        credentials = self.root/'credentials.json'
        credentials.write_text(json.dumps({'read_token':'r'*40,'write_token':'w'*40}))
        node = {'id':'fixture','url':f'http://127.0.0.1:{server.server_port}','credentials_file':str(credentials)}
        config = self.root/'nodes.json';config.write_text(json.dumps({'nodes':[node]}))
        self.node_config = override_settings(MEDIA_NODES_FILE=str(config))
        self.node_config.enable();self.addCleanup(self.node_config.disable)
        return node

    def test_no_nodes_upload_and_readiness_are_local(self):
        from utils.media import default_storage
        real_save = default_storage.save
        def save(*args, **kwargs):
            self.assertFalse(connection.in_atomic_block)
            return real_save(*args, **kwargs)
        with patch('utils.media_replication.node_request', side_effect=AssertionError('No node required')), patch('utils.media.default_storage.save', side_effect=save):
            response = self.update(image=png())
        self.assertEqual(response.status_code, 200, response.content)
        self.product.refresh_from_db()
        self.assertTrue(media_path(self.product.image.name).is_file())
        self.assertEqual(MediaObject.objects.get(name=self.product.image.name).state, 'active')
        result = sync_cycle()
        self.assertTrue(result['ok'])
        self.assertEqual(result['mode'], 'local_only')
        self.assertEqual(self.client.get('/health/ready/').status_code, 200)
        self.assertEqual(self.client.get('/health/replication/').status_code, 200)

    def test_offline_node_does_not_block_upload_replace_delete(self):
        self.node();self.node_alive=False
        old = self.product.image.name
        response = self.update(image=png())
        self.assertEqual(response.status_code, 200, response.content)
        self.product.refresh_from_db()
        self.assertTrue(media_path(self.product.image.name).is_file())
        self.assertFalse(media_path(old).exists())
        result = sync_cycle()
        self.assertFalse(result['ok'])
        self.assertEqual(self.client.get('/health/ready/').status_code, 200)
        self.assertEqual(self.update(remove_image='true').status_code, 200)
        self.product.refresh_from_db()
        self.assertFalse(self.product.image)

    def test_rejoining_node_gets_verified_copy(self):
        self.node();self.node_alive=False
        self.assertEqual(self.update(image=png()).status_code, 200)
        sync_cycle()
        self.assertEqual(self.node_files, {})
        self.node_alive=True
        sync_cycle()
        self.product.refresh_from_db()
        obj=MediaObject.objects.get(name=self.product.image.name)
        self.assertEqual(hashlib.sha256(self.node_files[obj.name]).hexdigest(),obj.sha256)
        self.assertEqual(obj.replicas.get(node_id='fixture').status,'synced')

    def test_bad_node_ack_retries_without_changing_local_image(self):
        self.node();self.bad_ack=True
        sync_cycle()
        obj=MediaObject.objects.get(name=self.product.image.name)
        task=obj.replicas.get()
        self.assertEqual(task.status,'pending')
        self.assertEqual(task.attempts,1)
        self.assertTrue(media_path(obj.name).exists())
        self.bad_ack=False
        MediaReplica.objects.filter(pk=task.pk).update(due_at=timezone.now())
        sync_cycle()
        task.refresh_from_db();self.assertEqual(task.status,'synced')

    def test_expired_worker_lease_can_be_reclaimed(self):
        self.node();sync_cycle()
        task=MediaReplica.objects.get(media__name=self.product.image.name)
        MediaReplica.objects.filter(pk=task.pk).update(status='working',lease_until=timezone.now()-timedelta(seconds=1))
        sync_cycle();task.refresh_from_db()
        self.assertEqual(task.status,'synced')
        self.assertGreaterEqual(len(self.node_puts),2)

    def test_shared_reference_and_tombstone_on_rejoin(self):
        self.node();sync_cycle()
        old=self.product.image.name
        other=Product.objects.create(code='shared',name='Shared',product_type='accessory',company=self.company,selling_price=1,image=old)
        self.assertEqual(self.update(remove_image='true').status_code,200)
        self.assertTrue(media_path(old).is_file())
        self.node_alive=False
        other.image='';other.save()
        self.assertTrue(retire_object(old))
        sync_cycle()
        self.assertIn(old,self.node_files)
        self.node_alive=True;sync_cycle()
        self.assertNotIn(old,self.node_files)
        self.assertIn(old,self.node_deletes)

    def test_stale_upload_ack_cannot_override_new_delete_generation(self):
        node=self.node();sync_cycle()
        task=MediaReplica.objects.get(media__name=self.product.image.name)
        MediaReplica.objects.filter(pk=task.pk).update(status='pending')
        old=self.product.image.name
        @contextmanager
        def delayed_ack(*args, **kwargs):
            Product.objects.filter(pk=self.product.pk).update(image='')
            retire_object(old)
            yield SimpleNamespace(status_code=201,json=lambda:{'sha256':task.media.sha256})
        with patch('utils.media_replication.node_request',side_effect=delayed_ack):
            sync_one(task.pk,node)
        task.refresh_from_db()
        self.assertEqual(task.status,'pending')
        self.assertEqual(task.generation,MediaObject.objects.get(name=old).generation)
        sync_cycle()
        self.assertNotIn(old,self.node_files)

    def test_existing_missing_reference_recovers_from_node(self):
        self.node()
        data=png().read();name='products/legacy.png'
        self.node_files[name]=data
        Product.objects.filter(pk=self.product.pk).update(image=name)
        sync_cycle()
        self.assertEqual(media_path(name).read_bytes(),data)
        self.assertEqual(media_path(name).stat().st_mode & 0o777, 0o640)
        self.assertEqual(MediaObject.objects.get(name=name).state,'active')
        sync_cycle()
        self.assertEqual(MediaReplica.objects.get(media__name=name).status,'synced')

    def test_corrupt_recovery_keeps_missing_state(self):
        self.node();self.bad_download=True
        name='products/missing.png';self.node_files[name]=png().read()
        Product.objects.filter(pk=self.product.pk).update(image=name)
        sync_cycle()
        self.assertFalse(media_path(name).exists())
        self.assertEqual(MediaObject.objects.get(name=name).state,'missing')
        self.assertEqual(self.client.get('/health/ready/').status_code,200)

    def test_failed_database_commit_keeps_original_image(self):
        old=self.product.image.name
        with patch.object(Product,'save',side_effect=RuntimeError('DB failure')):
            response=self.update(image=png())
        self.assertEqual(response.status_code,500)
        self.product.refresh_from_db()
        self.assertEqual(self.product.image.name,old)
        self.assertTrue(media_path(old).is_file())
        self.assertEqual(len(list((self.media/'products').rglob('*.png'))),1)

    def test_capacity_and_cross_company_rejection_preserve_reference(self):
        old=self.product.image.name
        with patch('utils.local_media.shutil.disk_usage',return_value=SimpleNamespace(free=0)):
            response=self.update(image=png())
        self.assertEqual(response.status_code,503)
        other=Company.objects.create(name='Other',code='other-local')
        self.product.company=other;self.product.save()
        with patch('utils.media.default_storage.save') as save:
            self.assertEqual(self.update(image=png()).status_code,403)
        save.assert_not_called()
        self.product.refresh_from_db();self.assertEqual(self.product.image.name,old)

    def test_unsafe_path_and_symlink_cannot_publish(self):
        from django.core.exceptions import SuspiciousFileOperation
        for name in ('../outside.png','products/../outside.png','products\\outside.png'):
            with self.assertRaises(SuspiciousFileOperation):
                publish(name,png())
        (self.media/'products'/'linked').symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(SuspiciousFileOperation):
            publish('products/linked/outside.png',png())

    def test_malformed_node_configuration_does_not_block_local_upload(self):
        path=self.root/'bad-nodes.json';path.write_text('not JSON')
        with override_settings(MEDIA_NODES_FILE=str(path)):
            self.assertEqual(self.update(image=png()).status_code,200)
            self.assertFalse(sync_cycle()['ok'])

    def test_deletion_during_recovery_never_revives_local_image(self):
        self.node()
        name='products/late-recovery.png';self.node_files[name]=png().read()
        Product.objects.filter(pk=self.product.pk).update(image=name)
        from utils import media_replication
        original=media_replication.node_request
        @contextmanager
        def request(node,method,route,**kwargs):
            with original(node,method,route,**kwargs) as response:
                if method=='GET' and route=='/objects/'+name:
                    Product.objects.filter(pk=self.product.pk).update(image='')
                    retire_object(name)
                yield response
        with patch('utils.media_replication.node_request',side_effect=request): sync_cycle()
        self.assertFalse(media_path(name).exists())
        self.assertEqual(MediaObject.objects.get(name=name).state,'deleted')
        sync_cycle()
        self.assertNotIn(name,self.node_files)
