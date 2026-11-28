from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError
from monitor.tokens import create_host


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument('name')

    def handle(self, *args, **opts):
        try:
            _, token = create_host(opts['name'])
        except (ValueError, IntegrityError):
            raise CommandError('Invalid or existing host')
        self.stdout.write(token)
