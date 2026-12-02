#!/usr/bin/env python3
"""D1 spare head + vendor update_uboot + dragonsecboot. Never writes a device."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile

R = Path(__file__).resolve().parents[1]
ART = R / 'out/artifacts'
STAMP = 0x5f0a6c39


def wrap(raw, template):
    if len(template) < 0x640 or template[4:9] != b'uboot':
        raise ValueError('Header template must be a valid D1 U-Boot spare head')
    if not raw:
        raise ValueError('Empty mainline U-Boot binary')
    head = bytearray(template[:0x640])
    length = (len(raw) + len(head) + 0x3fff) & ~0x3fff
    struct.pack_into('<I', head, 0, 0x6400006f)  # jal x0,+0x640
    struct.pack_into('<I', head, 0x0c, STAMP)
    struct.pack_into('<I', head, 0x10, 0x4000)  # align_size, not file length
    struct.pack_into('<I', head, 0x14, length)
    struct.pack_into('<I', head, 0x18, len(head) + len(raw))
    struct.pack_into('<I', head, 0x2c, 0x42000000)
    return bytes(head) + raw + b'\0' * (length - len(head) - len(raw))


def verify(data):
    if len(data) < 0x640 or len(data) % 4:
        raise ValueError('Malformed normalized U-Boot size')
    length = struct.unpack_from('<I', data, 0x14)[0]
    if length != len(data):
        raise ValueError('Normalized U-Boot header length differs from file')
    checksum = struct.unpack_from('<I', data, 0x0c)[0]
    values = list(struct.unpack('<' + 'I' * (len(data)//4), data))
    values[3] = STAMP
    if checksum != sum(values) & 0xffffffff:
        raise ValueError('Normalized U-Boot additive checksum mismatch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-inputs', action='store_true', help='validate external vendor inputs before a full build')
    args = parser.parse_args()
    required = ['D1_PACK_TOOLS', 'D1_SYS_CONFIG', 'D1_UBOOT_HEADER']
    missing = [x for x in required if not os.environ.get(x)]
    if missing:
        sys.exit('Supply externally obtained inputs: ' + ', '.join(missing))
    tools = Path(os.environ['D1_PACK_TOOLS']).resolve()
    config = Path(os.environ['D1_SYS_CONFIG']).resolve()
    header = Path(os.environ['D1_UBOOT_HEADER']).resolve()
    # Optional explicit emulator prefix, e.g. qemu-x86_64 -L /path/to/root.
    runner = shlex.split(os.environ.get('D1_PACK_RUNNER', ''))
    raw = ART / 'u-boot.bin'
    sbi = ART / 'opensbi.bin'
    dtb = ART / 'dtb'
    for p in [config, header, tools/'update_uboot', tools/'dragonsecboot']:
        if not p.is_file():
            sys.exit(f'Missing external pack input: {p}')
    if args.check_inputs:
        return
    for p in [raw, sbi, dtb]:
        if not p.is_file():
            sys.exit(f'Missing build artifact: {p}')
    with tempfile.TemporaryDirectory(dir=R/'out') as td:
        work = Path(td)
        (work/'u-boot.fex').write_bytes(wrap(raw.read_bytes(), header.read_bytes()))
        shutil.copy2(config, work/'sys_config.bin')
        result = subprocess.run([*runner, str(tools/'update_uboot'), '-no_merge', 'u-boot.fex', 'sys_config.bin'], cwd=work)
        # Some versions return 2 on success. File validation, not a loose exit-code
        # exception, determines whether that version produced a valid result.
        if result.returncode not in (0, 2):
            sys.exit(f'update_uboot failed ({result.returncode})')
        verify((work/'u-boot.fex').read_bytes())
        normalized = (work/'u-boot.fex').read_bytes()
        if normalized[0x640:0x640+raw.stat().st_size] != raw.read_bytes():
            sys.exit('update_uboot changed mainline code or its embedded DTB')
        shutil.copy2(sbi, work/'opensbi.fex')
        shutil.copy2(dtb, work/'board.dtb')
        (work/'boot_package.cfg').write_bytes(b'[package]\r\nitem=opensbi, opensbi.fex\r\nitem=u-boot, u-boot.fex\r\nitem=dtb, board.dtb\r\n')
        subprocess.run([*runner, str(tools/'dragonsecboot'), '-pack', 'boot_package.cfg'], cwd=work, check=True)
        package = work/'boot_package.fex'
        data = package.read_bytes()
        if data[:13] != b'sunxi-package' or struct.unpack_from('<I', data, 0x20)[0] != 3:
            sys.exit('Invalid boot_package output')
        if len(data) > 0x300000:
            sys.exit('boot_package exceeds Nezha uboot partition')
        expected = {'opensbi': (work/'opensbi.fex').read_bytes(),
                    'u-boot': (work/'u-boot.fex').read_bytes(),
                    'dtb': (work/'board.dtb').read_bytes()}
        seen = set()
        for index in range(3):
            descriptor = 0x40 + index * 0x170
            name = data[descriptor:descriptor+64].split(b'\0', 1)[0].decode('ascii')
            start, size = struct.unpack_from('<II', data, descriptor+0x40)
            if name not in expected or name in seen or start+size > len(data):
                sys.exit('Invalid or duplicate boot_package item')
            if data[start:start+size] != expected[name]:
                sys.exit(f'Packer changed {name} or used a different input')
            seen.add(name)
        shutil.copy2(package, ART/package.name)
        shutil.copy2(work/'u-boot.fex', ART/'u-boot.fex')
    inputs = {}
    for name, p in [('sys_config', config), ('spare_header_template', header),
                    ('update_uboot', tools/'update_uboot'), ('dragonsecboot', tools/'dragonsecboot')]:
        inputs[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    (ART/'pack-inputs.json').write_text(json.dumps(inputs, indent=2)+'\n')
    print('boot_package.fex created with vendor packer; not flashed or hardware validated.')


if __name__ == '__main__':
    main()
