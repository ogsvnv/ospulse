import time
from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections
from monitor.history import compact_batch, policy
from monitor.websites.operations import cleanup as website_cleanup
from monitor.websites.incidents import reconcile
from django.utils import timezone
from monitor.availability import scan_offline
from monitor.alerts import scan_problems


class Command(BaseCommand):
    help = 'Compact expired metrics and detect offline hosts'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')

    def handle(self, *args, **options):
        policy()
        last = -60
        while True:
            try:
                close_old_connections()
                scan_offline()
                scan_problems()
                if options['once'] or time.monotonic()-last >= 60:
                    website_cleanup(timezone.now())
                    reconcile(timezone.now())
                    total = 0
                    for _ in range(10):
                        count = compact_batch()
                        if not count:
                            break
                        total += count
                        if count < 2000:
                            break
                    self.stdout.write(f'Compacted raw samples: {total}')
                    last = time.monotonic()
            except DatabaseError as exc:
                if options['once']:
                    raise
                self.stderr.write('Maintenance database unavailable: '+type(exc).__name__)
            if options['once']:
                return
            time.sleep(10)
