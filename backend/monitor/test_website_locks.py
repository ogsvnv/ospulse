from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone
from monitor.websites.models import Website, CheckCycle
from monitor.websites.service import DEFAULTS, tick, claim, finish


@skipUnlessDBFeature("has_select_for_update_skip_locked")
class WebsiteLockTests(TransactionTestCase):
    def race(self, fn):
        barrier = Barrier(2)

        def run():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return fn()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run) for _ in range(2)]
            return [f.result(timeout=15) for f in futures]

    def test_concurrent_schedule_claim_and_completion(self):
        site = Website.objects.create(
            name="Only once", url="https://example.com", probes=[0], options=DEFAULTS
        )
        now = timezone.now()
        self.race(lambda: tick(now))
        self.assertEqual(CheckCycle.objects.filter(site=site).count(), 1)
        leases = [j for j in self.race(lambda: claim(0, now)) if j]
        self.assertEqual(len(leases), 1)
        j = leases[0]
        accepted = self.race(
            lambda: finish(
                0, j["id"], j["lease"], {"http": 200, "error": "", "ms": 5, "hops": []}, now
            )
        )
        self.assertCountEqual(accepted, [True, False])
        self.assertEqual(site.spans.filter(probe=-1).count(), 1)
