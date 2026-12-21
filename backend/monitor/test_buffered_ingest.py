import hashlib
from datetime import timedelta, datetime, timezone as dt_timezone
from django.test import TestCase
from django.utils import timezone
from .models import Host, Sample


def core(cpu=1.0, ram=2.0):
    return dict(cpu=cpu, ram=ram, swap=0.0, disk=3.0, rx=0.0, tx=0.0, uptime=100.0, load=0.1, os='linux')


class BufferedIngestTests(TestCase):
    def setUp(self):
        self.host = Host.objects.create(name='test', token_hash=hashlib.sha256(b'test').hexdigest())
        self.now = int(timezone.now().timestamp())

    def post(self, samples, token='test'):
        return self.client.post('/api/ingest/buffered/', {'samples': samples},
                                content_type='application/json',
                                HTTP_AUTHORIZATION=f'Bearer {token}')

    def sample(self, **over):
        item = {**core(), 'sampled_at': self.now - 60, 'buffer_id': 'a' * 32}
        item.update(over)
        return item

    def test_requires_valid_token(self):
        self.assertEqual(self.post([self.sample()], token='').status_code, 401)
        self.assertEqual(self.post([self.sample()], token='wrong').status_code, 401)
        self.assertEqual(Sample.objects.count(), 0)

    def test_stores_samples_with_past_timestamps(self):
        old = self.now - 3600
        resp = self.post([self.sample(sampled_at=old, buffer_id='b' * 32)])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {'ok': True, 'accepted': 1, 'duplicates': 0, 'rejected': 0})
        sample = Sample.objects.get()
        self.assertEqual(sample.buffer_id, 'b' * 32)
        self.assertEqual(sample.timestamp, datetime.fromtimestamp(old, tz=dt_timezone.utc))
        self.assertEqual(sample.metrics['cpu'], 1.0)
        self.assertNotIn('modules', sample.metrics)

    def test_deduplicates_by_buffer_id(self):
        self.assertEqual(self.post([self.sample()]).json()['accepted'], 1)
        resp = self.post([self.sample()])
        self.assertEqual(resp.json()['duplicates'], 1)
        self.assertEqual(resp.json()['accepted'], 0)
        self.assertEqual(Sample.objects.count(), 1)

    def test_rejects_too_old_and_future_samples(self):
        too_old = self.now - 8 * 24 * 3600
        future = self.now + 3600
        resp = self.post([self.sample(sampled_at=too_old, buffer_id='c' * 32),
                          self.sample(sampled_at=future, buffer_id='d' * 32)])
        self.assertEqual(resp.json()['rejected'], 2)
        self.assertEqual(Sample.objects.count(), 0)

    def test_rejects_invalid_metrics_and_shapes(self):
        resp = self.post([
            self.sample(cpu='x', buffer_id='e' * 32),          # bad type
            self.sample(cpu=150.0, buffer_id='f' * 32),         # percent > 100
            self.sample(sampled_at='nope', buffer_id='0' * 32),  # bad sampled_at
            'not-a-dict',                                        # bad shape
        ])
        self.assertEqual(resp.json()['rejected'], 4)
        self.assertEqual(Sample.objects.count(), 0)

    def test_batch_limit(self):
        self.assertEqual(self.post([self.sample()] * 201).status_code, 400)

    def test_does_not_touch_host_liveness_or_latest(self):
        Host.objects.filter(pk=self.host.pk).update(latest={'cpu': 9}, last_seen=None)
        self.post([self.sample(sampled_at=self.now - 120)])
        self.host.refresh_from_db()
        self.assertEqual(self.host.latest, {'cpu': 9})
        self.assertIsNone(self.host.last_seen)

    def test_keeps_only_time_series_and_cleans_devices(self):
        item = self.sample(devices={'disk:sda': {'r': 1, 'w': 2, 'rb': 3, 'wb': 4}},
                           disks=[{'device': 'sda'}], inventory={'cpu_model': 'x'})
        self.post([item])
        metrics = Sample.objects.get().metrics
        self.assertEqual(metrics['devices'], {'disk:sda': {'r': 1, 'w': 2, 'rb': 3, 'wb': 4}})
        self.assertNotIn('disks', metrics)
        self.assertNotIn('inventory', metrics)

    def test_mixed_batch_counts_each_outcome(self):
        resp = self.post([
            self.sample(buffer_id='1' * 32),
            self.sample(cpu='x', buffer_id='2' * 32),
            self.sample(sampled_at=self.now - 8 * 24 * 3600, buffer_id='3' * 32),
        ])
        self.assertEqual(resp.json(), {'ok': True, 'accepted': 1, 'duplicates': 0, 'rejected': 2})
        self.assertEqual(Sample.objects.count(), 1)

    def test_late_sample_compacts_into_past_bucket(self):
        from monitor.history import compact_batch, bucket_time
        from .models import Rollup
        late = self.now - 25 * 3600  # older than the 24h raw retention window
        self.post([self.sample(sampled_at=late, buffer_id='9' * 32)])
        self.assertEqual(compact_batch(), 1)
        self.assertEqual(Sample.objects.count(), 0)
        rollup = Rollup.objects.get(host=self.host, seconds=60)
        self.assertEqual(rollup.bucket, bucket_time(datetime.fromtimestamp(late, tz=dt_timezone.utc), 60))