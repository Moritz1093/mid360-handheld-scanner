"""Tests without VIM3/Docker:  cd web && python3 -m unittest discover -s tests -v"""
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config, naming, storage  # noqa: E402


class TestNaming(unittest.TestCase):
    def test_example_name(self):
        t = datetime(2026, 11, 21, 14, 30)
        self.assertEqual(naming.scan_name(2, 'custom', 'wald1', t), '2026-11-21_1430_ros2_custom_wald1')

    def test_without_label(self):
        t = datetime(2026, 11, 21, 9, 5)
        self.assertEqual(naming.scan_name(1, 'pc2', '', t), '2026-11-21_0905_ros1_pc2')

    def test_clean_label(self):
        self.assertEqual(naming.clean_label('  Wald Süd / Weg 2!! '), 'wald-sued-weg-2')
        self.assertEqual(naming.clean_label('../../etc'), 'etc')
        self.assertEqual(naming.clean_label('$$$'), '')
        self.assertEqual(len(naming.clean_label('x' * 100)), naming.MAX_LABEL)

    def test_unique(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(naming.unique_name('a', d), 'a')
            (Path(d) / 'a').mkdir()
            self.assertEqual(naming.unique_name('a', d), 'a_2')
            (Path(d) / 'a_2').mkdir()
            self.assertEqual(naming.unique_name('a', d), 'a_3')


class TestStorage(unittest.TestCase):
    def test_all_combinations_have_rate(self):
        for ros, info in config.ROS.items():
            for st in info['storages']:
                for fmt in config.FORMATS:
                    for comp in (False, True):
                        s = {'storage': st, 'format': fmt, 'compression': comp}
                        self.assertGreater(storage.expected_rate(ros, s), 0)

    def test_default_ros2_30min(self):
        rate = storage.expected_rate(2, config.DEFAULTS[2])          # 3.57 MB/s × 1.1
        p = storage.plan(17e9, rate)
        self.assertAlmostEqual(p['need_bytes'] / 1e9, 3.57 * 1.1 * 1800 / 1000, places=2)  # ~7.1 GB
        self.assertTrue(p['fits_full_scan'])

    def test_not_enough_space(self):
        rate = 4e6
        p = storage.plan(int(1.5e9) + int(4e6 * 60 * 12), rate)    # exactly 12 min above the reserve
        self.assertFalse(p['fits_full_scan'])
        self.assertEqual(p['remaining_min'], 12)

    def test_below_reserve(self):
        p = storage.plan(int(1e9), 4e6)
        self.assertEqual(p['remaining_min'], 0)
        self.assertFalse(p['fits_full_scan'])


if __name__ == '__main__':
    unittest.main()
