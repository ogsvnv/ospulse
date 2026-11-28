import hashlib,secrets
from django.core.management.base import BaseCommand,CommandError
from monitor.models import Host
class Command(BaseCommand):
    def add_arguments(self,p): p.add_argument('name')
    def handle(self,*args,**opts):
        name=opts['name']
        if not name or len(name)>128 or Host.objects.filter(name=name).exists(): raise CommandError('Invalid or existing host')
        token=secrets.token_urlsafe(32)
        Host.objects.create(name=name,token_hash=hashlib.sha256(token.encode()).hexdigest())
        self.stdout.write(token)
