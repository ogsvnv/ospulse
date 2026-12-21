import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ospulse_agent
from buffer import MetricBuffer


def metrics(i):
    return {'cpu': float(i), 'ram': 10.0, 'swap': 0.0, 'disk': 20.0, 'rx': 1.0, 'tx': 2.0,
            'uptime': 100.0, 'load': 0.5, 'os': 'linux'}


class BufferTests(unittest.TestCase):
    def test_append_plan_commit_order_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            buf = MetricBuffer(tmp)
            for i in range(3):
                self.assertTrue(buf.append(metrics(i), sampled_at=1000 + i))
            plan = buf.plan()
            self.assertEqual([e['sampled_at'] for e in plan], [1000, 1001, 1002])
            self.assertEqual([e['cpu'] for e in plan], [0.0, 1.0, 2.0])
            buf.commit(2)
            self.assertEqual(buf.pending, 1)
            # A fresh instance reads the same committed state from disk.
            again = MetricBuffer(tmp)
            self.assertEqual(again.pending, 1)
            self.assertEqual([e['sampled_at'] for e in again.plan()], [1002])

    def test_buffer_id_is_unique_and_metrics_flat(self):
        with tempfile.TemporaryDirectory() as tmp:
            buf = MetricBuffer(tmp)
            buf.append(metrics(1), sampled_at=5)
            buf.append(metrics(2), sampled_at=6)
            ids = [e['buffer_id'] for e in buf.plan()]
            self.assertEqual(len(set(ids)), 2)
            for e in buf.plan():
                self.assertEqual(set(e), {'buffer_id', 'sampled_at', 'cpu', 'ram', 'swap',
                                          'disk', 'rx', 'tx', 'uptime', 'load', 'os'})

    def test_byte_cap_drops_oldest_and_counts_losses(self):
        with tempfile.TemporaryDirectory() as tmp:
            buf = MetricBuffer(tmp, max_bytes=400)
            for i in range(20):
                buf.append(metrics(i), sampled_at=100 + i)
            self.assertLessEqual(buf.bytes, 400)
            plan = buf.plan()
            self.assertLess(len(plan), 20)
            self.assertGreater(buf.dropped, 0)
            # Newest entries survive.
            self.assertEqual(plan[-1]['cpu'], 19.0)

    def test_entry_cap_and_age_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            buf = MetricBuffer(tmp, max_entries=3, now=lambda: 106)
            for i in range(6):
                buf.append(metrics(i), sampled_at=100 + i)
            self.assertEqual([e['cpu'] for e in buf.plan()], [3.0, 4.0, 5.0])
        with tempfile.TemporaryDirectory() as tmp:
            buf = MetricBuffer(tmp, max_age=10, now=lambda: 1000)
            buf.append(metrics(1), sampled_at=900)   # older than max_age -> dropped on compaction
            buf.append(metrics(2), sampled_at=999)
            # Force a compaction pass by exceeding the entry cap of 1.
            buf.max_entries = 1
            buf._compact()
            self.assertEqual([e['sampled_at'] for e in buf.plan()], [999])

    def test_disabled_when_directory_not_writable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ro'
            path.mkdir()
            os.chmod(path, 0o555)
            try:
                buf = MetricBuffer(str(path))
                # Either buffering is disabled, or (if running as root) it still works;
                # the key guarantee is that append never raises.
                result = buf.append(metrics(1))
                self.assertIsInstance(result, bool)
                if not buf.enabled:
                    self.assertEqual(buf.plan(), [])
            finally:
                os.chmod(path, 0o755)

    def test_clear_resets_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            buf = MetricBuffer(tmp)
            buf.append(metrics(1), sampled_at=1)
            buf.clear()
            self.assertEqual(buf.plan(), [])
            self.assertEqual(buf.pending, 0)
            self.assertFalse((Path(tmp) / 'buffer.jsonl').exists())


class FlushTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.buffer = MetricBuffer(self.tmp.name)
        self.config = {'url': 'https://example.test', 'token': 't', 'interval': 5}

    def tearDown(self):
        self.tmp.cleanup()

    @patch.object(ospulse_agent, 'post_buffered')
    def test_flush_sends_in_order_and_clears(self, post):
        post.return_value = {'ok': True, 'accepted': 2}
        self.buffer.append(metrics(1), sampled_at=1)
        self.buffer.append(metrics(2), sampled_at=2)
        flushed = ospulse_agent.flush_buffer(self.config, self.buffer)
        self.assertEqual(flushed, 2)
        self.assertEqual(self.buffer.pending, 0)
        post.assert_called_once()
        sent = post.call_args.args[1]
        self.assertEqual([s['sampled_at'] for s in sent], [1, 2])

    @patch.object(ospulse_agent, 'post_buffered')
    def test_flush_stops_on_failure_and_keeps_tail(self, post):
        post.side_effect = [{'ok': True}, OSError('boom')]
        for i in range(3):
            self.buffer.append(metrics(i), sampled_at=i)
        # batch=2 -> first batch of 2 succeeds, second batch fails.
        flushed = ospulse_agent.flush_buffer(self.config, self.buffer, batch=2)
        self.assertEqual(flushed, 2)
        self.assertEqual(self.buffer.pending, 1)
        self.assertEqual([e['sampled_at'] for e in self.buffer.plan()], [2])

    @patch.object(ospulse_agent, 'post_buffered')
    def test_flush_batches_are_limited(self, post):
        post.return_value = {'ok': True}
        for i in range(5):
            self.buffer.append(metrics(i), sampled_at=i)
        ospulse_agent.flush_buffer(self.config, self.buffer, batch=2)
        self.assertEqual(post.call_count, 3)  # 2 + 2 + 1
        sizes = [len(c.args[1]) for c in post.call_args_list]
        self.assertEqual(sizes, [2, 2, 1])

    def test_flush_noop_when_empty_or_disabled(self):
        self.assertEqual(ospulse_agent.flush_buffer(self.config, self.buffer), 0)
        self.buffer.enabled = False
        self.buffer.append(metrics(1))
        self.assertEqual(ospulse_agent.flush_buffer(self.config, self.buffer), 0)


class PayloadTests(unittest.TestCase):
    def test_sample_payload_keeps_only_time_series(self):
        full = {**metrics(1), 'devices': {'disk:sda': {'r': 1, 'w': 2, 'rb': 3, 'wb': 4}},
                'disks': [{'device': 'sda'}], 'interfaces': [{'name': 'eth0'}],
                'inventory': {'cpu_model': 'x'}, 'modules': {'docker': {}}}
        payload = ospulse_agent.sample_payload(full)
        self.assertEqual(set(payload), {'cpu', 'ram', 'swap', 'disk', 'rx', 'tx', 'uptime',
                                        'load', 'os', 'devices'})

    def test_buffer_failure_logs_throttled(self):
        with tempfile.TemporaryDirectory() as tmp:
            buf = MetricBuffer(tmp)
            with patch('builtins.print') as pr:
                ospulse_agent._buffer_failure(buf, metrics(1))
                self.assertEqual(pr.call_count, 1)
                for i in range(2, 61):
                    ospulse_agent._buffer_failure(buf, metrics(i))
                # printed at pending==1 and pending==60
                self.assertEqual(pr.call_count, 2)


if __name__ == '__main__':
    unittest.main()