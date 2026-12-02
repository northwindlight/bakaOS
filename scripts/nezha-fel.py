#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Probe Nezha FEL and install the sys UBI image on the supported SPI NAND."""
import argparse
from contextlib import contextmanager
import fcntl
import filecmp
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

BOARD = 'allwinner-d1-nezha-1gb-256mb-nand'
CHIP_SIZE = 0x10000000
SYS_START = 0x500000
SYS_SIZE = CHIP_SIZE - SYS_START
PEB = 0x20000
# Leave room for UBI wear leveling, atomic updates and the bad-block reserve.
MAX_UBI = SYS_SIZE - 48 * PEB
MTD = {
    'name': 'sys', 'offset': SYS_START, 'size': SYS_SIZE, 'erasesize': PEB,
    'writesize': 2048, 'bad_blocks': 0, 'bbt_blocks': 0,
}
USB = Path('/sys/bus/usb/devices')
DEFAULT_ARTIFACTS = Path(__file__).resolve().parents[1] / 'out/artifacts'


def fel_device():
    devices = []
    for path in USB.glob('*'):
        try:
            vendor = (path / 'idVendor').read_text().strip()
            product = (path / 'idProduct').read_text().strip()
        except FileNotFoundError:
            continue
        if (vendor, product) == ('1f3a', 'efe8'):
            devices.append((path.name, (path / 'devnum').read_text().strip()))
    if len(devices) != 1:
        raise ValueError(f'Expected exactly one FEL USB device (1f3a:efe8), found {len(devices)}')
    return devices[0]


@contextmanager
def locked_fel():
    device = fel_device()
    with (USB / device[0] / 'devnum').open('rb') as descriptor:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError('Another nezha-fel command is using this device') from exc
        if descriptor.read().decode().strip() != device[1]:
            raise ValueError('FEL USB device changed')
        yield device


def xfel(device, *args):
    if fel_device() != device:
        raise ValueError('FEL USB device changed')
    result = subprocess.run(['xfel', *map(str, args)], text=True, errors='replace', capture_output=True)
    output = result.stdout + result.stderr
    if result.returncode or re.search(r"error|can't |failed", output, re.I):
        raise ValueError(f'xfel {" ".join(map(str, args[:2]))} failed\n{output.strip()}')
    return output.strip()


def probe(device):
    version = xfel(device, 'version')
    if not re.search(r'AWUSBFEX ID=0x00185900\(D1/F133\)', version, re.I):
        raise ValueError(f'Unexpected FEL SoC\n{version}')
    nand = xfel(device, 'spinand')
    if f"Found spi nand flash 'MX35LF2GE4AD' with {CHIP_SIZE} bytes" not in nand:
        raise ValueError(f'Unsupported SPI NAND\n{nand}')
    print(version, nand, sep='\n', flush=True)


def digest(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def verify_image(image, expected):
    size = image.stat().st_size
    if not 0 < size <= MAX_UBI or size % PEB:
        raise ValueError('rootfs.ubi must use whole 128 KiB eraseblocks and leave 48 PEBs free')
    with image.open('rb') as src:
        magic = src.read(4)
        src.seek(16)
        offsets = src.read(8)
    if magic != b'UBI#' or offsets != bytes.fromhex('00000800 00001000'):
        raise ValueError('rootfs.ubi must use VID/data offsets 2048/4096')
    if size != expected['bytes'] or digest(image) != expected['sha256']:
        raise ValueError('rootfs.ubi differs from manifest.json')
    return size


def read_flash(device, offset, length, path):
    xfel(device, 'spinand', 'read', hex(offset), hex(length), path)
    if path.stat().st_size != length:
        raise ValueError(f'Incomplete NAND read at {offset:#x}')


def read_boot_area(backup):
    with backup.open('rb') as src:
        head = src.read(SYS_START)
        sys_header = src.read(24)
    if not any(head[block + 4:block + 12] == b'eGON.BT0'
               for block in range(0, 0x100000, PEB)):
        raise ValueError('NAND backup has no boot0 header in its expected region')
    if not any(head[block:block + 20] == b'sunxi-package\0\0\0\x00\x98\x11\x89'
               for block in range(0x100000, 0x400000, PEB)):
        raise ValueError('NAND backup has no TOC1 header in its expected region')
    if sys_header[:4] != b'UBI#' or sys_header[16:24] != bytes.fromhex('00000800 00001000'):
        raise ValueError('NAND backup has no matching UBI header at sys; use rescue Linux')
    return head


def save_backup(source, backup):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    with source.open('rb') as src, os.fdopen(os.open(backup, flags, 0o600), 'wb') as dst:
        shutil.copyfileobj(src, dst)
        dst.flush()
        os.fsync(dst.fileno())
    parent = os.open(backup.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)
    if not filecmp.cmp(source, backup, shallow=False):
        raise ValueError('NAND backup verification failed')


def flash_sys(args):
    recorded_mtd = dict(line.split('=', 1) for line in args.mtd_info.read_text().splitlines())
    for key, expected in MTD.items():
        if key not in recorded_mtd:
            raise ValueError(f'Missing sys MTD attribute: {key}')
        actual = recorded_mtd[key]
        if isinstance(expected, int):
            actual = int(actual, 0)
        if actual != expected:
            raise ValueError(f'Unexpected sys MTD {key}: {actual!r} (expected {expected!r})')
    manifest = json.loads((args.artifacts / 'manifest.json').read_text())
    if manifest['board'] != BOARD:
        raise ValueError('Wrong board in manifest.json')
    source = args.artifacts / 'rootfs.ubi'
    expected = manifest['artifacts']['rootfs.ubi']
    size = verify_image(source, expected)
    if os.path.lexists(args.backup):
        raise ValueError('Choose a new path for the NAND backup')
    tail = SYS_SIZE - size
    print(f'Backup: {CHIP_SIZE} bytes from NAND data area to {args.backup}')
    print(f'Write: {size} bytes at {SYS_START:#x} (rootfs.ubi SHA256 {expected["sha256"]})')
    if tail:
        print(f'Erase: {tail} bytes at {SYS_START + size:#x} (old UBI data beyond the image)')
    if not args.write:
        print('Plan only. Pass --write after verifying the board and its recovery path.')
        return

    with (locked_fel() as device,
          tempfile.TemporaryDirectory(prefix='nezha-fel-', dir=args.backup.parent) as temp):
        probe(device)
        work = Path(temp)
        image = work / 'rootfs.ubi'
        shutil.copyfile(source, image)
        verify_image(image, expected)

        print('Reading NAND backup…', flush=True)
        temporary = work / 'nand.bin'
        read_flash(device, 0, CHIP_SIZE, temporary)
        boot_area = read_boot_area(temporary)
        save_backup(temporary, args.backup)
        print(f'Backup SHA256: {digest(args.backup)}', flush=True)
        temporary.unlink()

        read_flash(device, 0, SYS_START, temporary)
        if temporary.read_bytes() != boot_area:
            raise ValueError('NAND boot area differs from its backup before writing')
        temporary.unlink()

        print('Writing rootfs.ubi to sys…', flush=True)
        xfel(device, 'spinand', 'write', hex(SYS_START), image)
        if tail:
            print('Erasing the remainder of sys…', flush=True)
            xfel(device, 'spinand', 'erase', hex(SYS_START + size), hex(tail))

        print('Reading back sys…', flush=True)
        read_flash(device, SYS_START, size, temporary)
        if not filecmp.cmp(image, temporary, shallow=False):
            raise ValueError('NAND readback differs from rootfs.ubi')
        if tail:
            temporary.unlink()
            read_flash(device, SYS_START + size, tail, temporary)
            with temporary.open('rb') as data:
                for chunk in iter(lambda: data.read(1024 * 1024), b''):
                    if chunk.count(b'\xff') != len(chunk):
                        raise ValueError('NAND tail is not fully erased')
        temporary.unlink()
        read_flash(device, 0, SYS_START, temporary)
        if temporary.read_bytes() != boot_area:
            raise ValueError('NAND boot area differs from its backup after writing')
    print('sys image, erased tail and unchanged boot area verified. Check the next boot on UART.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('probe', help='identify the attached FEL SoC and SPI NAND')
    flash = commands.add_parser('flash-sys', help='plan or write the sys UBI partition')
    flash.add_argument('--artifacts', type=Path, default=DEFAULT_ARTIFACTS)
    flash.add_argument('--mtd-info', type=Path, required=True, help='sys MTD properties from Linux')
    flash.add_argument('--backup', type=Path, required=True, help='new path for the NAND data backup')
    flash.add_argument('--write', action='store_true', help='perform the backup, write and readback')
    args = parser.parse_args()
    try:
        if args.command == 'probe':
            with locked_fel() as device:
                probe(device)
        else:
            flash_sys(args)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f'nezha-fel: {exc}\n')


if __name__ == '__main__':
    main()
