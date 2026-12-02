import contextlib
import gzip
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('nezha_fel', ROOT / 'scripts/nezha-fel.py')
fel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fel)


class FelFlash(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        work = Path(temp.name)
        self.image = gzip.decompress((ROOT / 'tests/fixtures/ubi-volume.gz').read_bytes())
        self.sys_size = len(self.image) + 2 * fel.PEB
        self.chip_size = fel.SYS_START + self.sys_size
        self.nand = bytearray(b'\xff' * self.chip_size)
        self.nand[4:12] = b'eGON.BT0'
        self.nand[0x100000:0x100014] = b'sunxi-package\0\0\0\x00\x98\x11\x89'
        self.nand[fel.SYS_START:fel.SYS_START + len(self.image)] = self.image
        self.nand[fel.SYS_START + fel.PEB + 123:fel.SYS_START + fel.PEB + 126] = b'old'
        self.nand[-3:] = b'old'
        self.original = bytes(self.nand)
        fake_usb = work / 'usb' / '1-1'
        fake_usb.mkdir(parents=True)
        for name, value in {'idVendor': '1f3a', 'idProduct': 'efe8', 'devnum': '004'}.items():
            (fake_usb / name).write_text(value)

        mtd = {**fel.MTD, 'size': self.sys_size}
        self.mtd = work / 'sys-mtd.txt'
        self.mtd.write_text(''.join(f'{key}={value}\n' for key, value in mtd.items()))
        image = work / 'rootfs.ubi'
        image.write_bytes(self.image)
        (work / 'manifest.json').write_text(json.dumps({
            'board': fel.BOARD, 'artifacts': {
                'rootfs.ubi': {'bytes': len(self.image), 'sha256': fel.digest(image)},
            },
        }))
        self.args = SimpleNamespace(artifacts=work, mtd_info=self.mtd,
                                    backup=work / 'original.bin', write=True)
        self.commands = []
        patches = patch.multiple(fel, USB=fake_usb.parent, CHIP_SIZE=self.chip_size,
                                 SYS_SIZE=self.sys_size, MTD=mtd)
        patches.start()
        self.addCleanup(patches.stop)
        runner = patch.object(fel.subprocess, 'run', side_effect=self.fake_xfel)
        runner.start()
        self.addCleanup(runner.stop)
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def fake_xfel(self, argv, **kwargs):
        self.assertEqual(argv[0], 'xfel')
        self.commands.append(argv[1:])
        match argv[1:]:
            case ['version']:
                output = 'AWUSBFEX ID=0x00185900(D1/F133)'
            case ['spinand']:
                output = f"Found spi nand flash 'MX35LF2GE4AD' with {self.chip_size} bytes"
            case ['spinand', 'read', addr, length, target]:
                start, size = int(addr, 0), int(length, 0)
                Path(target).write_bytes(self.nand[start:start + size])
                output = ''
            case ['spinand', 'write', addr, source]:
                start, data = int(addr, 0), Path(source).read_bytes()
                self.nand[start:start + len(data)] = data
                output = ''
            case ['spinand', 'erase', addr, length]:
                start, size = int(addr, 0), int(length, 0)
                self.nand[start:start + size] = b'\xff' * size
                output = ''
            case _:
                self.fail(f'Unexpected XFEL command {argv}')
        return subprocess.CompletedProcess(argv, 0, output, '')

    def test_backup_preserves_original_and_flash_clears_only_sys(self):
        self.args.write = False
        fel.flash_sys(self.args)
        self.assertEqual(self.commands, [])

        self.args.write = True
        fel.flash_sys(self.args)
        self.assertEqual(self.args.backup.read_bytes(), self.original)
        self.assertEqual(self.args.backup.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.nand[:fel.SYS_START], self.original[:fel.SYS_START])
        self.assertEqual(self.nand[fel.SYS_START:fel.SYS_START + len(self.image)], self.image)
        self.assertEqual(set(self.nand[fel.SYS_START + len(self.image):]), {255})

    def test_exclusive_usb_lock(self):
        with fel.locked_fel(), self.assertRaisesRegex(ValueError, 'Another nezha-fel'):
            fel.flash_sys(self.args)
        self.assertEqual(self.commands, [])

    def test_bad_blocks_and_missing_boot_magic_stop_before_write(self):
        good_mtd = self.mtd.read_text()
        self.mtd.write_text(good_mtd.replace('bad_blocks=0', 'bad_blocks=1'))
        with self.assertRaisesRegex(ValueError, 'bad_blocks'):
            fel.flash_sys(self.args)
        self.assertEqual(self.commands, [])

        self.mtd.write_text(good_mtd)
        self.nand[0x100000] = 0
        with self.assertRaisesRegex(ValueError, 'TOC1'):
            fel.flash_sys(self.args)
        self.assertFalse(self.args.backup.exists())
        self.assertFalse(any(cmd[:2] in [['spinand', 'write'], ['spinand', 'erase']]
                             for cmd in self.commands))
