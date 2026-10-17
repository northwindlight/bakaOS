#!/usr/bin/env python3
"""Fail-closed build and release checks, independent of build success."""
import argparse
from pathlib import Path
import re
import subprocess
import sys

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
    print('kernel: recorded compiler extensions, module release and embedded initramfs passed')


def rootfs(path):
    for rel in ['bin/busybox', 'bin/bash', 'sbin/init', 'sbin/openrc',
                'usr/sbin/dropbear', 'usr/sbin/dhcpcd', 'lib/libc.so',
                'etc/shadow', 'usr/sbin/bakaos-firstboot']:
        p = rooted(path, rel)
        assert p.is_file(), f'Missing or dangling program: {rel}'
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
    a = p.parse_args()
    try:
        repository()
        if a.kernel_config:
            kernel_config(a.kernel_config)
        if a.rootfs:
            rootfs(a.rootfs)
        if a.kernel_build:
            kernel_build(a.kernel_build)
    except AssertionError as e:
        sys.exit(str(e))
