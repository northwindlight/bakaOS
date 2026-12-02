#!/usr/bin/env python3
"""Fail-closed build and release checks, independent of build success."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import struct
import zlib

R = Path(__file__).resolve().parents[1]


def rooted(root, relative):
    """Resolve image symlinks within the image, never through host /bin or /lib."""
    pending = list(Path(relative).parts)
    resolved = []
    hops = 0
    while pending:
        part = pending.pop(0)
        if part in ('/', '.'):
            continue
        if part == '..':
            assert resolved, f'Escaping image symlink: {relative}'
            resolved.pop()
            continue
        p = root.joinpath(*resolved, part)
        if p.is_symlink():
            hops += 1
            assert hops <= 40, f'Symlink loop: {relative}'
            target = p.readlink()
            if target.is_absolute():
                resolved = []
            pending = list(target.parts) + pending
        else:
            resolved.append(part)
    return root.joinpath(*resolved)


def kernel_config(path):
    text = path.read_text()
    required = ['DMA_SUN6I', 'SPI_SUN6I', 'MTD_SPI_NAND', 'MTD_UBI', 'UBIFS_FS',
                'DEVTMPFS', 'BLK_DEV_INITRD', 'PHY_SUN4I_USB']
    for name in required:
        assert f'CONFIG_{name}=y\n' in text, f'{name} must be built in'
    m = re.search(r'^CONFIG_INITRAMFS_SOURCE="(.+)"$', text, re.M)
    assert m and Path(m[1]).is_file(), 'Embedded initramfs is missing'
    assert 'CONFIG_LOCALVERSION_AUTO=y' not in text, 'Uncontrolled module version suffix'


def kernel_build(path):
    command = (path / 'arch/riscv/lib/.strlen.o.cmd').read_text()
    march = re.search(r'-march=([^\s]+)', command)
    assert march, 'No recorded kernel -march'
    for ext in ['xtheadba', 'xtheadbb', 'xtheadbs', 'xtheadcmo', 'xtheadcondmov',
                'xtheadmac', 'xtheadsync', 'xtheadmemidx', 'xtheadmempair', 'xtheadfmemidx']:
        assert ext in march[1].split('_'), f'Compiler command lost {ext}'
    assert (path/'include/config/kernel.release').read_text().strip() == '6.18.44-bakaos', 'Unexpected module release'
    assert (path/'usr/initramfs_inc_data').read_bytes() == (R/'out/artifacts/initramfs.cpio.gz').read_bytes(), 'Embedded initramfs differs from the built archive'
    modules = R/'out/rootfs/lib/modules/6.18.44-bakaos/modules.dep'
    assert modules.is_file() and 'dwmac-sun8i.ko' in modules.read_text(), 'Missing board Ethernet module dependency index'
    print('kernel: recorded compiler extensions, module release and embedded initramfs passed')


def firmware():
    artifacts = R/'out/artifacts'
    sbi = (artifacts/'opensbi.bin').read_bytes()
    assert len(sbi) > 0x1000 and sbi[4:12] == b'opensbi\0', 'Missing D1 OpenSBI head'
    assert struct.unpack_from('<I', sbi, 0)[0] == 0x0000106f, 'Wrong OpenSBI head jump'
    assert struct.unpack_from('<I', sbi, 0x2c)[0] == 0x40000000, 'Wrong OpenSBI load address'
    assert (artifacts/'dtb').read_bytes() in sbi, 'OpenSBI embeds a different DTB'
    elf = (R/'out/build/uboot/u-boot').read_bytes()
    assert elf[:5] == b'\x7fELF\x02' and struct.unpack_from('<H', elf, 18)[0] == 243, 'Wrong U-Boot ELF architecture'
    assert struct.unpack_from('<Q', elf, 24)[0] == 0x42000640, 'Wrong U-Boot entry address'
    cfg = (R/'out/build/uboot/.config').read_text()
    for item in ['CONFIG_TEXT_BASE=0x42000640', 'CONFIG_RISCV_SMODE=y',
                 'CONFIG_OF_SEPARATE=y', 'CONFIG_CMD_UBI=y', 'CONFIG_CMD_UBIFS=y']:
        assert item+'\n' in cfg, f'Missing U-Boot setting: {item}'
    assert 'CONFIG_OF_HAS_PRIOR_STAGE=y' not in cfg, 'U-Boot must use its own DTB'
    raw = (artifacts/'u-boot.bin').read_bytes()
    assert (R/'out/build/uboot/dts/dt.dtb').read_bytes() in raw, 'U-Boot lacks its embedded DTB'
    header = (R/'out/src/uboot/include/configs/sunxi-common.h').read_text()
    mac = re.search(r'ethaddr=([0-9a-f:]{17})', header)
    assert mac and ('ethaddr='+mac[1]).encode()+b'\0' in raw, 'U-Boot default MAC differs from its build input'
    print('firmware: D1 head, handoff addresses, embedded DTBs and per-board MAC passed')


def ubi_volume(data):
    """Decode the fixed Nezha UBI geometry for independent packer readback."""
    peb, leb = 131072, 126976
    assert data and len(data) % peb == 0, 'Truncated UBI physical block'
    blocks, sequences, tables = {}, set(), []
    def header(buf, magic):
        assert len(buf) == 64 and buf[:4] == magic, 'Invalid UBI header magic'
        crc = zlib.crc32(buf[:60]) ^ 0xffffffff
        assert crc == struct.unpack_from('>I', buf, 60)[0], 'UBI header CRC mismatch'
    for offset in range(0, len(data), peb):
        block = data[offset:offset+peb]
        header(block[:64], b'UBI#')
        vid, start, sequence = struct.unpack_from('>III', block, 16)
        assert (vid, start) == (2048, 4096), 'UBI geometry mismatch'
        sequences.add(sequence)
        v = block[vid:vid+64]
        header(v, b'UBI!')
        volume, number = struct.unpack_from('>II', v, 8)
        assert v[5] == 1, 'Expected a dynamic UBI volume'
        payload = block[start:]
        if volume == 0:
            assert number not in blocks, 'Duplicate UBI logical block'
            blocks[number] = payload
        elif volume == 0x7fffefff:
            assert number in (0, 1), 'Unexpected UBI layout copy'
            record = payload[:172]
            assert zlib.crc32(record[:168]) ^ 0xffffffff == struct.unpack_from('>I', record, 168)[0], 'UBI volume table CRC mismatch'
            length = struct.unpack_from('>H', record, 14)[0]
            assert record[16:16+length] == b'rootfs' and record[144] & 1, 'Missing rootfs autoresize table entry'
            tables.append(record)
        else:
            raise AssertionError(f'Unexpected UBI volume ID: {volume}')
    assert len(sequences) == 1, 'Mixed UBI image sequences'
    assert len(tables) == 2 and tables[0] == tables[1], 'UBI layout copies differ'
    assert sorted(blocks) == list(range(len(blocks))) and blocks, 'Missing UBI logical blocks'
    assert all(len(b) == leb for b in blocks.values()), 'Wrong UBI data size'
    return b''.join(blocks[i] for i in range(len(blocks)))


def image():
    artifacts = R/'out/artifacts'
    expected = (artifacts/'rootfs.ubifs').read_bytes()
    recovered = ubi_volume((artifacts/'rootfs.ubi').read_bytes())
    assert recovered[:len(expected)] == expected, 'UBI contains a different UBIFS input'
    assert all(x == 0xff for x in recovered[len(expected):]), 'Unexpected UBI payload padding'
    print(f'image: UBI header/table CRCs, geometry and {len(expected)} UBIFS bytes read back exactly')


def rootfs(path):
    for rel in ['bin/busybox', 'bin/bash', 'sbin/init', 'sbin/openrc',
                'usr/sbin/dropbear', 'usr/sbin/dhcpcd', 'lib/libc.so',
                'etc/shadow', 'usr/sbin/bakaos-firstboot']:
        p = rooted(path, rel)
        assert p.is_file(), f'Missing or dangling program: {rel}'
    for number, line in enumerate((path / 'etc/inittab').read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        fields = line.split(':', 3)
        command = fields[3].split() if len(fields) == 4 else []
        assert command, f'Missing command in /etc/inittab line {number}'
        executable = command[0].removeprefix('-')
        assert rooted(path, executable).is_file(), f'Missing /etc/inittab program: {executable}'
    assert (path / 'bin/sh').readlink() == Path('bash'), '/bin/sh must select bash'
    groups = {line.split(':')[0] for line in (path/'etc/group').read_text().splitlines()}
    assert {'root', 'uucp', 'utmp', 'sshd', 'dhcpcd'} <= groups, 'Missing service groups'
    assert not (path / 'etc/bakaos/provisioned').exists(), 'Already provisioned image'
    assert not (path / 'etc/runlevels/shutdown/savecache').is_symlink(), 'Persistent OpenRC dependency cache'
    for p in path.rglob('*'):
        if p.is_symlink():
            target = str(p.readlink())
            assert '/home/' not in target and '/out/' not in target, f'Build symlink: {p}'
            continue
        rel = str(p.relative_to(path))
        assert not re.search(r'(^|/)(id_rsa|id_ed25519|authorized_keys|known_hosts|.*_host_key|machine-id|.*\.bak.*)$', rel), f'Private machine state: {rel}'
        if not p.is_file():
            continue
        data = p.read_bytes()
        if data.startswith(b'#!'):
            interpreter = data.splitlines()[0][2:].strip().split()[0].decode()
            assert rooted(path, interpreter).is_file(), f'Missing script interpreter {interpreter}: {rel}'
        assert not re.search(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----\r?\n[A-Za-z0-9+/=\r\n]{32,}-----END ', data), f'Private key: {rel}'
        if rel == 'etc/shadow':
            for line in data.decode().splitlines():
                assert line.split(':')[1] in ('!', '*', '!!'), f'Password hash: {rel}'
        if data[:4] == b'\x7fELF':
            assert int.from_bytes(data[18:20], 'little') == 243, f'Host ELF in image: {rel}'
            ph = subprocess.check_output(['readelf', '-l', str(p)], text=True)
            interp = re.search(r'Requesting program interpreter: (.+?)\]', ph)
            assert not interp or interp[1] == '/lib/ld-musl-riscv64.so.1', f'Wrong libc: {rel}'
            dynamic = subprocess.check_output(['readelf', '-d', str(p)], text=True)
            assert not re.search(r'\((?:RPATH|RUNPATH)\)', dynamic), f'Build RPATH in {rel}'
            for lib in re.findall(r'\(NEEDED\).*\[(.+?)\]', dynamic):
                assert any(rooted(path, d+'/'+lib).is_file() for d in ['lib', 'usr/lib']), f'Missing {lib} needed by {rel}'
    print('rootfs: required programs, architecture, libc and private state checks passed')


def repository():
    import json
    spec = json.loads((R / 'sources.lock.json').read_text())
    for name, src in spec['sources'].items():
        assert (re.fullmatch('[0-9a-f]{40}', src['commit']) if src['kind'] == 'git'
                else re.fullmatch('[0-9a-f]{64}', src['sha256'])), name
        for patch in src.get('patches', []):
            assert (R / patch).is_file(), patch
    for p in (R / 'rootfs').rglob('*'):
        if p.is_file():
            data = p.read_bytes()
            assert b'/home/' not in data, p
            assert b'PRIVATE KEY-----' not in data, p
    print('repository: pinned sources and generic runtime configuration passed')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--kernel-config', type=Path)
    p.add_argument('--rootfs', type=Path)
    p.add_argument('--kernel-build', type=Path)
    p.add_argument('--firmware', action='store_true')
    p.add_argument('--image', action='store_true')
    a = p.parse_args()
    try:
        repository()
        if a.kernel_config:
            kernel_config(a.kernel_config)
        if a.rootfs:
            rootfs(a.rootfs)
        if a.kernel_build:
            kernel_build(a.kernel_build)
        if a.firmware:
            firmware()
        if a.image:
            image()
    except AssertionError as e:
        sys.exit(str(e))
