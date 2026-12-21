import unittest
from types import SimpleNamespace

from ospulse_agent import device_metrics, MAX_DISK_DEVICES, MAX_INTERFACE_DEVICES


def disk(read_count, write_count, read_bytes, write_bytes):
    return SimpleNamespace(read_count=read_count, write_count=write_count,
                           read_bytes=read_bytes, write_bytes=write_bytes)


def iface(bytes_recv, bytes_sent, errin=0, errout=0):
    return SimpleNamespace(bytes_recv=bytes_recv, bytes_sent=bytes_sent, errin=errin, errout=errout)


class DeviceMetricsTests(unittest.TestCase):
    def test_disk_and_interface_rates(self):
        devices = device_metrics(
            {'sda': disk(100, 50, 1000, 500)},
            {'sda': disk(110, 70, 3000, 1500)},
            {'eth0': iface(1000, 2000)},
            {'eth0': iface(3000, 6000, errin=1, errout=2)},
            2)
        self.assertEqual(devices['disk:sda'], {'r': 5.0, 'w': 10.0, 'rb': 1000.0, 'wb': 500.0})
        self.assertEqual(devices['iface:eth0'], {'rx': 1000.0, 'tx': 2000.0, 'err': 1.5})

    def test_new_device_without_history_is_skipped(self):
        devices = device_metrics({}, {'sda': disk(1, 1, 1, 1)}, {}, {'eth0': iface(1, 1)}, 1)
        self.assertEqual(devices, {})

    def test_wrapped_counter_is_skipped(self):
        devices = device_metrics(
            {'sda': disk(100, 100, 1000, 1000)},
            {'sda': disk(50, 100, 1000, 1000)},
            {'eth0': iface(1000, 1000)},
            {'eth0': iface(10, 1000)},
            1)
        self.assertEqual(devices, {})

    def test_cardinality_limits(self):
        disks = {f'sd{chr(97 + i // 26)}{chr(97 + i % 26)}': disk(i, i, i, i) for i in range(40)}
        ifaces = {f'veth{i}': iface(i, i) for i in range(70)}
        devices = device_metrics(disks, disks, ifaces, ifaces, 1)
        self.assertLessEqual(sum(1 for key in devices if key.startswith('disk:')), MAX_DISK_DEVICES)
        self.assertLessEqual(sum(1 for key in devices if key.startswith('iface:')), MAX_INTERFACE_DEVICES)
        # Same counters on both sides -> zero deltas, rows still present.
        self.assertEqual(len(devices), MAX_DISK_DEVICES + MAX_INTERFACE_DEVICES)

    def test_device_name_is_capped(self):
        devices = device_metrics({'x' * 100: disk(0, 0, 0, 0)}, {'x' * 100: disk(1, 1, 1, 1)}, {}, {}, 1)
        self.assertEqual(list(devices), ['disk:' + 'x' * 64])


if __name__ == '__main__':
    unittest.main()