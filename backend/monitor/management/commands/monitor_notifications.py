import time
from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections
from monitor.telegram_delivery import deliver_once, cleanup


class Command(BaseCommand):
    help = 'Send Telegram outbox notifications'

    def add_arguments(self, parser):
        parser.add_argument('--once',action='store_true')

    def handle(self,*args,**options):
        last=None
        while True:
            try:
                close_old_connections()
                deliver_once()
                if last is None or time.monotonic()-last>=3600:
                    cleanup()
                    last=time.monotonic()
            except DatabaseError as exc:
                if options['once']:raise
                self.stderr.write('Notification database unavailable: '+type(exc).__name__)
            if options['once']:return
            time.sleep(2)
