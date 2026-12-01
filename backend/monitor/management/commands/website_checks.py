import os
import time
from concurrent.futures import ThreadPoolExecutor
from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections
from django.utils import timezone
from monitor.websites.service import claim, finish, tick
from monitor.websites.models import WebsiteWorkerHeartbeat
from website_probe import execute


def local_job(task):
    close_old_connections()
    try:
        hosts = os.getenv("OSPULSE_WEBSITE_HOSTS", "").split(",")
        allowed = [h.strip().lower() for h in hosts if h.strip()] or None
        result = execute(task["spec"], allowed)
        finish(0, task["id"], task["lease"], result, timezone.now())
    finally:
        close_old_connections()


class Command(BaseCommand):
    help = "Schedule website cycles and process central probe jobs"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        with ThreadPoolExecutor(max_workers=4) as pool:
            running = set()
            next_heartbeat = 0
            while True:
                try:
                    close_old_connections()
                    tick(timezone.now())
                    if time.monotonic() >= next_heartbeat:
                        WebsiteWorkerHeartbeat.objects.update_or_create(pk=1, defaults={"seen":timezone.now()})
                        next_heartbeat = time.monotonic() + 15
                    for f in tuple(running):
                        if f.done():
                            running.remove(f)
                            f.result()
                    while len(running) < 4:
                        task = claim(0, timezone.now())
                        if not task:
                            break
                        running.add(pool.submit(local_job, task))
                except DatabaseError as exc:
                    if options["once"]:
                        raise
                    self.stderr.write("Website database unavailable: " + type(exc).__name__)
                if options["once"]:
                    for f in running:
                        f.result()
                    return
                time.sleep(1)
