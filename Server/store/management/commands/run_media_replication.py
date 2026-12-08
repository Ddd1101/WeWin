import json
import signal
import threading
from concurrent.futures import ThreadPoolExecutor
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from utils.media_replication import sync_cycle
from utils.local_media import prune_trash


class Command(BaseCommand):
    help = 'Reconcile local images and replicate to registered data nodes.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')

    def handle(self, *args, **options):
        if options['once']:
            self.stdout.write(json.dumps(sync_cycle()))
            prune_trash()
            return
        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        with ThreadPoolExecutor(max_workers=2) as executor:
            running = {}
            while not stop.is_set():
                try:
                    sync_cycle(executor, running)
                    prune_trash()
                except Exception:
                    self.stderr.write('Media replication cycle deferred; local business remains available')
                finally:
                    close_old_connections()
                stop.wait(30)
