"""Transfer without a real stick (stick = temporary folder):  cd web && python3 -m unittest discover -s tests -v
Most important case: a corrupt copy must be detected and must never count as verified."""
import hashlib
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config, export  # noqa: E402


class FakeUsb:
    def __init__(self, root):
        self.root = root
        self.ejected = False

    def detect(self):
        u = shutil.disk_usage(self.root)
        return {'usable': True, 'problem': None, 'mounted': True, 'free': u.free, 'uuid': 'TEST', 'model': 'Fake'}

    def mount(self):
        return self.detect()

    remount = mount

    def rescan(self):
        return self.detect()

    def eject(self):
        self.ejected = True


class TestExport(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bags = self.tmp / 'bags'
        self.stick = self.tmp / 'stick'
        self.bags.mkdir()
        self.stick.mkdir()
        self.scan = self.bags / 'scan1'
        self.scan.mkdir()
        (self.scan / 'scan1_0.mcap').write_bytes(bytes(range(256)) * 40000)   # ~10 MB
        (self.scan / 'metadata.yaml').write_text('x: 1\n')
        self.usb = FakeUsb(self.stick)
        self.patches = [
            mock.patch.object(config, 'BAGS_HOST', self.bags),
            mock.patch.object(config, 'STICK_MOUNT', self.stick),
            mock.patch.object(config, 'EXPORTS_FILE', self.tmp / 'exports.json'),
            mock.patch.object(config, 'STICK_MARGIN_BYTES', 0),
            mock.patch.object(export, 'usb', self.usb),
            mock.patch.object(export.os, 'sync', lambda: None, create=True),   # Windows has no os.sync
        ]
        for p in self.patches:
            p.start()
        self.ex = export.Exporter(is_closed=lambda n: True, is_recording=lambda n: False)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp)

    def _wait(self):
        for _ in range(200):
            if not self.ex.busy() and not (self.ex._thread and self.ex._thread.is_alive()):
                return self.ex.status()['history'][0]
            time.sleep(0.02)
        self.fail('transfer hangs')

    def test_good_copy(self):
        self.ex.enqueue('scan1')
        j = self._wait()
        self.assertTrue(j['ok'], j['error'])
        dst = self.stick / 'scans' / 'scan1'
        self.assertTrue((dst / 'SHA256SUMS').exists())
        self.assertFalse((self.stick / 'scans' / 'scan1.partial').exists())
        want = hashlib.sha256((self.scan / 'scan1_0.mcap').read_bytes()).hexdigest()
        self.assertIn(f'{want}  scan1_0.mcap', (dst / 'SHA256SUMS').read_text())
        self.assertIn('scan1', export.load_registry())
        self.assertTrue(self.usb.ejected)
        with self.assertRaises(RuntimeError):     # second time: already verified
            self.ex.enqueue('scan1')

    def test_corrupt_copy_is_detected(self):
        orig_copy = export.Exporter._copy

        def corrupt_copy(self_, src, dst):
            h = orig_copy(self_, src, dst)        # returns the checksum of the original …
            if dst.suffix == '.mcap':
                with open(dst, 'r+b') as f:       # … but one byte flips on the "stick"
                    f.seek(5000)
                    b = f.read(1)
                    f.seek(5000)
                    f.write(bytes([b[0] ^ 0xFF]))
            return h

        with mock.patch.object(export.Exporter, '_copy', corrupt_copy):
            self.ex.enqueue('scan1')
            j = self._wait()
        self.assertFalse(j['ok'])
        self.assertIn('Checksum mismatch', j['error'])
        self.assertNotIn('scan1', export.load_registry())          # never register as verified
        self.assertFalse((self.stick / 'scans' / 'scan1').exists())  # only .partial, never the final folder

    def test_open_recording_is_rejected(self):
        ex = export.Exporter(is_closed=lambda n: False, is_recording=lambda n: False)
        with self.assertRaisesRegex(RuntimeError, 'not closed cleanly'):
            ex.enqueue('scan1')


if __name__ == '__main__':
    unittest.main()
