from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from .models import Host, AvailabilityEvent

TIMEOUT = timedelta(seconds=30)


def record(host, online, at):
    last = AvailabilityEvent.objects.filter(host=host).order_by('-timestamp','-pk').first()
    if last is None or last.online != online:
        AvailabilityEvent.objects.create(host=host, online=online, timestamp=at)


def observe_offline(host, now):
    if host.last_seen and host.last_seen + TIMEOUT <= now:
        record(host, False, host.last_seen+TIMEOUT)


def observe_ingest(host, now):
    observe_offline(host, now)
    record(host, True, now)


def scan_offline(now=None):
    now = now or timezone.now()
    for pk in Host.objects.filter(last_seen__lte=now-TIMEOUT).values_list('pk',flat=True).iterator():
        with transaction.atomic():
            host = Host.objects.select_for_update().filter(pk=pk).first()
            if host:
                observe_offline(host, now)
