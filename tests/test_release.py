import gzip
import importlib.util
import io
import os
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import unittest
import hashlib

R = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('baka_archive', R / 'scripts/archive.py')
archive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)
spec = importlib.util.spec_from_file_location('baka_check', R / 'scripts/check.py')
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class Archives(unittest.TestCase):
    def test_real_ubinize_fixture_and_header_corruption(self):
        data = gzip.decompress((R/'tests/fixtures/ubi-volume.gz').read_bytes())
        payload = b'bakaOS UBI readback\n'*100
        recovered = check.ubi_volume(data)
        self.assertEqual(recovered[:len(payload)], payload)
        self.assertEqual(set(recovered[len(payload):]), {255})
        bad = bytearray(data)
        bad[60] ^= 1
        with self.assertRaisesRegex(AssertionError, 'CRC'):
            check.ubi_volume(bytes(bad))

    def test_tar_is_root_owned_deterministic_and_does_not_follow_links(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'root'
            root.mkdir()
            (root / 'file').write_bytes(b'payload')
            (root / 'link').symlink_to('/must/not/be/read')
            a, b = Path(td) / 'a.gz', Path(td) / 'b.gz'
            archive.write_archive('rootfs', root, a)
            os.utime(root / 'file', (42, 42))
            archive.write_archive('rootfs', root, b)
            self.assertEqual(a.read_bytes(), b.read_bytes())
            with tarfile.open(a) as tf:
                for member in tf.getmembers():
                    self.assertEqual((member.uid, member.gid), (0, 0))
                self.assertTrue(tf.getmember('link').issym())
                self.assertEqual(tf.extractfile('file').read(), b'payload')

    def test_cpio_contains_console_device_and_stable_entries(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / 'init').write_text('#!/bin/sh\n')
            (root / 'init').chmod(0o755)
            data = archive.cpio(root)
            self.assertEqual(data, archive.cpio(root))
            offset = 0
            records = {}
            while offset < len(data):
                self.assertEqual(data[offset:offset+6], b'070701')
                values = [int(data[offset+6+i*8:offset+14+i*8], 16) for i in range(13)]
                start = offset + 110
                name = data[start:start+values[11]-1].decode()
                content = (start + values[11] + 3) & ~3
                records[name] = values
                offset = (content + values[6] + 3) & ~3
            self.assertEqual(records['dev/console'][9:11], [5, 1])
            self.assertEqual(records['init'][2:4], [0, 0])
            self.assertIn('TRAILER!!!', records)


class Configuration(unittest.TestCase):
    def test_source_patch_applies_inside_parent_git_checkout(self):
        spec = importlib.util.spec_from_file_location('baka_prepare', R/'scripts/baka.py')
        baka = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(baka)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            cache = root/'out/cache'
            cache.mkdir(parents=True)
            package = cache/'fixture.tar.gz'
            with tarfile.open(package, 'w:gz') as tf:
                info = tarfile.TarInfo('fixture/file')
                data = b'before\n'
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            (root/'change.patch').write_text('--- a/file\n+++ b/file\n@@ -1 +1 @@\n-before\n+after\n')
            baka.ROOT, baka.OUT = root, root/'out'
            baka.LOCK = {'fixture': {'kind': 'tar', 'file': package.name, 'url': 'unused',
                'sha256': hashlib.sha256(package.read_bytes()).hexdigest(), 'patches': ['change.patch']}}
            baka.prepare(['fixture'])
            self.assertEqual((root/'out/src/fixture/file').read_text(), 'after\n')

    def test_image_absolute_links_resolve_inside_image(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root/'bin').mkdir()
            (root/'bin/busybox').write_bytes(b'image file')
            (root/'sbin').mkdir()
            (root/'sbin/init').symlink_to('/bin/busybox')
            self.assertEqual(check.rooted(root, 'sbin/init').read_bytes(), b'image file')
            (root/'bad').symlink_to('../../etc/shadow')
            with self.assertRaisesRegex(AssertionError, 'Escaping'):
                check.rooted(root, 'bad')

    def test_missing_or_modular_storage_driver_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            config = Path(td) / '.config'
            config.write_text('CONFIG_DMA_SUN6I=m\n')
            with self.assertRaisesRegex(AssertionError, 'DMA_SUN6I'):
                check.kernel_config(config)

    def test_mac_rejects_multicast_and_cannot_rewrite_other_settings(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'header.h'
            p.write_text('"ethaddr=@BAKA_ETHADDR@\\0"\n')
            bad = subprocess.run(['python3', str(R / 'scripts/set-board-mac.py'), str(p)],
                                 env={**os.environ, 'BAKA_ETHADDR': '03:00:00:00:00:01'}, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn('@BAKA_ETHADDR@', p.read_text())
            subprocess.run(['python3', str(R / 'scripts/set-board-mac.py'), str(p)],
                           env={**os.environ, 'BAKA_ETHADDR': '02:00:00:00:00:01'}, check=True)
            self.assertEqual(p.read_text(), '"ethaddr=02:00:00:00:00:01\\0"\n')

    def test_config_replace_does_not_duplicate_or_truncate_equals(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / '.config'
            p.write_text('# CONFIG_FOO is not set\nCONFIG_CMDLINE="old"\n')
            subprocess.run(['python3', str(R / 'scripts/configure.py'), str(p),
                            'CONFIG_FOO=y', 'CONFIG_CMDLINE="mitigations=off"'], check=True)
            self.assertEqual(p.read_text().count('CONFIG_FOO'), 1)
            self.assertIn('CONFIG_CMDLINE="mitigations=off"', p.read_text())


if __name__ == '__main__':
    unittest.main()
