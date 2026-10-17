#!/usr/bin/env python3
"""bakaOS build entry. All mutable files live below out/, never on a device."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'out'
LOCK = json.loads((ROOT / 'sources.lock.json').read_text())['sources']


def run(args, cwd=None, **kwargs):
    print('+', ' '.join(map(str, args)), flush=True)
    return subprocess.run(list(map(str, args)), cwd=cwd, check=True, **kwargs)


def digest(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def prepare(names):
    cache = OUT / 'cache'
    cache.mkdir(parents=True, exist_ok=True)
    for name in names:
        spec = LOCK[name]
        dest = OUT / 'src' / name
        fingerprint = hashlib.sha256(json.dumps(spec, sort_keys=True).encode())
        for patch in spec.get('patches', []):
            fingerprint.update((ROOT / patch).read_bytes())
        stamp = fingerprint.hexdigest()
        marker = dest / '.baka-source'
        if marker.exists():
            if marker.read_text() != stamp:
                raise RuntimeError(f'{dest}: source lock changed; move this build directory aside first')
            continue
        if dest.exists():
            raise RuntimeError(f'{dest}: unfinished source tree; move it aside before retrying')
        if spec['kind'] == 'tar':
            archive = cache / spec['file']
            if not archive.exists():
                partial = archive.with_suffix(archive.suffix + '.part')
                with urllib.request.urlopen(spec['url'], timeout=60) as src, partial.open('wb') as dst:
                    shutil.copyfileobj(src, dst)
                partial.rename(archive)
            if digest(archive) != spec['sha256']:
                raise RuntimeError(f'{archive}: SHA256 mismatch')
        else:
            archive = cache / f"{name}-{spec['commit']}.tar"
            if not archive.exists():
                with tempfile.TemporaryDirectory(dir=cache) as td:
                    run(['git', 'init', td])
                    run(['git', 'fetch', '--depth=1', spec['url'], spec['commit']], cwd=td)
                    actual = subprocess.check_output(['git', 'rev-parse', 'FETCH_HEAD'], cwd=td).decode().strip()
                    if actual != spec['commit']:
                        raise RuntimeError('Git commit mismatch')
                    with archive.with_suffix('.part').open('wb') as f:
                        run(['git', 'archive', actual], cwd=td, stdout=f)
                    archive.with_suffix('.part').rename(archive)
            if digest(archive) != spec['archive_sha256']:
                raise RuntimeError(f'{archive}: Git archive SHA256 mismatch')
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as td:
            tmp = Path(td)
            with tarfile.open(archive) as tf:
                # Python data filter rejects absolute paths, traversal and escaping links.
                tf.extractall(tmp, filter='data')
            if spec['kind'] == 'tar':
                children = list(tmp.iterdir())
                if len(children) != 1 or not children[0].is_dir():
                    raise RuntimeError(f'{archive}: expected a single source directory')
                tree = children[0]
            else:
                tree = tmp
            for patch in spec.get('patches', []):
                # GNU patch uses the source directory directly. git apply inside
                # a parent checkout can silently skip paths outside its prefix.
                args = ['patch', '--batch', '--forward', '--fuzz=0', '-p1', '-i', ROOT / patch]
                run([*args, '--dry-run'], cwd=tree)
                run(args, cwd=tree)
            shutil.move(str(tree), str(dest))
        marker.write_text(stamp)


def doctor():
    required = ['python3', 'git', 'patch', 'make', 'gcc', 'riscv64-linux-gnu-gcc',
                'riscv64-linux-gnu-ar', 'riscv64-linux-gnu-strip', 'readelf',
                'meson', 'ninja', 'pkg-config', 'bison', 'flex', 'bc',
                'clang', 'ld.lld', 'dtc', 'fdtput', 'mkimage', 'mkfs.ubifs', 'ubinize',
                'perl', 'rsync', 'file', 'depmod']
    missing = [x for x in required if not shutil.which(x)]
    for x in required:
        print(f'{x}: {shutil.which(x) or "MISSING"}')
    if sys.version_info < (3, 12):
        missing.append('Python >= 3.12 (safe tar extraction)')
    if missing:
        raise RuntimeError('Missing: ' + ', '.join(missing))


def build(stage):
    deps = {'userspace': ['linux', 'musl', 'busybox', 'bash', 'libcap', 'openrc', 'dropbear', 'dhcpcd'],
            'openssh': ['openssl', 'zlib', 'openssh'],
            'initramfs': [], 'kernel': ['linux'], 'firmware': ['uboot', 'opensbi'], 'image': []}
    prepare(deps[stage])
    script = 'build-openssh.sh' if stage == 'openssh' else 'build.sh'
    path = ROOT / 'scripts' / script
    # Bash otherwise reads a long-running file lazily. Snapshot its text so a
    # maintainer editing the checkout cannot shift a running shell's file offset.
    print(f'+ bash {path.name} {stage} (script snapshot)', flush=True)
    result = subprocess.run(['bash', '-c', path.read_text(), str(path), stage], cwd=ROOT)
    if result.returncode:
        raise RuntimeError(f'{script}: {stage} failed (exit {result.returncode}); inspect the stage log')


def main():
    p = argparse.ArgumentParser(description='bakaOS source → userspace → initramfs → kernel → firmware → UBI')
    p.add_argument('command', choices=['doctor', 'prepare', 'userspace', 'openssh', 'initramfs', 'kernel', 'firmware', 'pack-boot', 'image', 'qemu', 'check'])
    p.add_argument('sources', nargs='*', help='prepare only these source IDs (default: all)')
    a = p.parse_args()
    OUT.mkdir(exist_ok=True)
    # One writer per output tree, including source extraction and patching.
    lockfile = (OUT / '.build.lock').open('w')
    fcntl.flock(lockfile, fcntl.LOCK_EX)
    if a.command == 'doctor':
        doctor()
    elif a.command == 'prepare':
        prepare(a.sources or LOCK)
    elif a.command == 'check':
        args = [sys.executable, ROOT / 'scripts/check.py']
        if (OUT / 'rootfs/etc/shadow').is_file():
            args += ['--rootfs', OUT / 'rootfs']
        if (OUT / 'build/linux/.config').is_file():
            args += ['--kernel-config', OUT / 'build/linux/.config']
        if (OUT / 'build/linux/vmlinux').is_file():
            args += ['--kernel-build', OUT / 'build/linux']
        if (OUT / 'artifacts/u-boot.bin').is_file():
            args += ['--firmware']
        if (OUT / 'artifacts/rootfs.ubi').is_file():
            args += ['--image']
        run(args)
    elif a.command == 'pack-boot':
        run([sys.executable, ROOT / 'scripts/pack-boot.py'])
    elif a.command == 'qemu':
        run([sys.executable, ROOT / 'scripts/qemu.py'])
    else:
        build(a.command)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError, OSError, KeyError) as e:
        sys.exit(str(e))
