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
ART = OUT / 'artifacts'
PROFILES = ('stock', 'overclock-1152')
STAGES = {
    'userspace': ('linux', 'musl', 'busybox', 'bash', 'libcap', 'openrc', 'dropbear', 'dhcpcd'),
    'openssh': ('openssl', 'zlib', 'openssh'),
    'initramfs': (),
    'kernel': ('linux',),
    'firmware': ('uboot', 'opensbi'),
    'image': (),
}
PACK_FILES = ('u-boot.fex', 'boot_package.fex', 'pack-inputs.json')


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
            expected = spec['sha256']
        else:
            archive = cache / f"{name}-{spec['commit']}.tar"
            expected = spec['archive_sha256']
        if archive.exists():
            if digest(archive) != expected:
                raise RuntimeError(f'{archive}: cached archive SHA256 mismatch; remove it before retrying')
        else:
            partial = archive.with_name(archive.name + '.part')
            try:
                if spec['kind'] == 'tar':
                    print(f'Downloading {spec["url"]}', flush=True)
                    with urllib.request.urlopen(spec['url'], timeout=60) as src, partial.open('wb') as dst:
                        shutil.copyfileobj(src, dst)
                else:
                    with tempfile.TemporaryDirectory(dir=cache) as td:
                        run(['git', 'init', td])
                        run(['git', 'fetch', '--depth=1', spec['url'], spec['commit']], cwd=td)
                        actual = subprocess.check_output(['git', 'rev-parse', 'FETCH_HEAD'], cwd=td).decode().strip()
                        if actual != spec['commit']:
                            raise RuntimeError('Git commit mismatch')
                        with partial.open('wb') as f:
                            run(['git', 'archive', actual], cwd=td, stdout=f)
                if digest(partial) != expected:
                    raise RuntimeError(f'{name}: downloaded archive SHA256 mismatch')
                partial.replace(archive)
            finally:
                partial.unlink(missing_ok=True)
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
            (tree / marker.name).write_text(stamp)
            shutil.move(str(tree), str(dest))


def doctor():
    cross = os.environ.get('CROSS_COMPILE', 'riscv64-linux-gnu-')
    required = ['bash', 'python3', 'git', 'patch', 'make', 'gcc', 'readelf',
                *[cross + tool for tool in ('gcc', 'ar', 'ranlib', 'strip', 'nm', 'objcopy', 'objdump')],
                'meson', 'ninja', 'pkg-config', 'bison', 'flex', 'bc', 'perl',
                'clang', 'ld.lld', 'llvm-ar', 'llvm-nm', 'llvm-objcopy',
                'llvm-objdump', 'llvm-readelf', 'llvm-strip',
                'dtc', 'fdtget', 'fdtput', 'fdtoverlay', 'mkimage',
                'mkfs.ubifs', 'ubinize', 'openssl', 'cpio', 'gzip', 'xz',
                'bzip2', 'rsync', 'file', 'depmod']
    missing = [x for x in required if not shutil.which(x)]
    for x in required:
        print(f'{x}: {shutil.which(x) or "MISSING"}')
    if sys.version_info < (3, 12):
        missing.append('Python >= 3.12 (safe tar extraction)')
    if missing:
        raise RuntimeError('Missing: ' + ', '.join(missing))
    isa = ('rv64imafdc_xtheadba_xtheadbb_xtheadbs_xtheadcmo_xtheadcondmov'
           '_xtheadfmemidx_xtheadmac_xtheadmemidx_xtheadmempair_xtheadsync')
    run(['clang', '--target=riscv64-linux-gnu', f'-march={isa}',
         '-x', 'c', '-c', '-o', os.devnull, '-'], input=b'int probe;\n')


def build(stage, log_stages=False):
    profile_stamp = OUT / 'build/linux/.baka-profile'
    if stage in ('firmware', 'image'):
        if not profile_stamp.is_file():
            raise RuntimeError('Run make kernel successfully first')
        built = profile_stamp.read_text().strip()
        requested = os.environ.get('BAKA_PROFILE', built)
        if built != requested:
            raise RuntimeError(f'Kernel profile is {built}, requested {requested}; run make kernel first')
    prepare(STAGES[stage])
    stale = ('manifest.json', 'SHA256SUMS')
    if stage in ('kernel', 'firmware'):
        # The boot package contains both firmware binaries and the kernel DTB.
        stale += PACK_FILES + ('opensbi.bin', 'u-boot.bin')
    if stage == 'kernel':
        stale += ('dtb', 'kernel.uImage')
        profile_stamp.unlink(missing_ok=True)
        for name in ('dtb', 'kernel.uImage'):
            (OUT / 'rootfs/boot' / name).unlink(missing_ok=True)
    for name in stale:
        (ART / name).unlink(missing_ok=True)
    script = 'build-openssh.sh' if stage == 'openssh' else 'build.sh'
    path = ROOT / 'scripts' / script
    # Bash otherwise reads a long-running file lazily. Snapshot its text so a
    # maintainer editing the checkout cannot shift a running shell's file offset.
    args = ['bash', '-c', path.read_text(), str(path), stage]
    if log_stages:
        log_path = OUT / 'logs' / f'{stage}.log'
        log_path.parent.mkdir(exist_ok=True)
        print(f'Building {stage} (log: {log_path})', flush=True)
        with log_path.open('w') as log:
            result = subprocess.run(args, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f'{stage} failed (exit {result.returncode}); see {log_path}')
    else:
        print(f'+ bash {path.name} {stage} (script snapshot)', flush=True)
        run(args, cwd=ROOT)


def check():
    args = [sys.executable, ROOT / 'scripts/check.py']
    if (OUT / 'rootfs/etc/shadow').is_file():
        args += ['--rootfs', OUT / 'rootfs']
    if (OUT / 'build/linux/.config').is_file():
        args += ['--kernel-config', OUT / 'build/linux/.config']
    if (OUT / 'build/linux/vmlinux').is_file():
        args += ['--kernel-build', OUT / 'build/linux']
    if (ART / 'u-boot.bin').is_file():
        args += ['--firmware']
    if (ART / 'rootfs.ubi').is_file():
        args += ['--image']
    run(args)


def build_all():
    doctor()
    run([sys.executable, ROOT / 'scripts/set-board-mac.py'])
    pack = os.environ.get('PACK_BOOT', '0')
    if pack not in ('0', '1'):
        raise RuntimeError('PACK_BOOT must be 0 or 1')
    pack_command = [sys.executable, ROOT / 'scripts/pack-boot.py']
    if pack == '1':
        run([*pack_command, '--check-inputs'])
    for stage in STAGES:
        if stage == 'image' and pack == '1':
            run(pack_command)
        build(stage, log_stages=True)
    check()
    print(f'Build complete: {ART}', flush=True)


def main():
    p = argparse.ArgumentParser(description='bakaOS source to Nezha UBI image (all builds and checks the complete system)')
    commands = ['all', 'doctor', 'prepare', *STAGES, 'pack-boot', 'qemu', 'check']
    p.add_argument('command', choices=commands)
    p.add_argument('sources', nargs='*', help='prepare only these source IDs (default: all)')
    a = p.parse_args()
    if a.sources and a.command != 'prepare':
        p.error('source IDs can only be specified with prepare')
    unknown_sources = set(a.sources) - LOCK.keys()
    if unknown_sources:
        p.error('unknown source IDs: ' + ', '.join(sorted(unknown_sources)))
    if a.command in STAGES or a.command == 'all':
        profile = os.environ.get('BAKA_PROFILE', 'stock')
        if profile not in PROFILES:
            p.error('BAKA_PROFILE choices: ' + ', '.join(PROFILES))
        jobs = os.environ.get('JOBS', '4')
        if not jobs.isascii() or not jobs.isdecimal() or int(jobs) < 1:
            p.error('JOBS must be a positive integer')
    # Debian places depmod and the MTD utilities outside many user PATHs.
    os.environ['PATH'] = os.pathsep.join([*os.get_exec_path(), '/usr/sbin', '/sbin'])
    OUT.mkdir(exist_ok=True)
    # One writer per output tree, including source extraction and patching.
    with (OUT / '.build.lock').open('a') as lockfile:
        fcntl.flock(lockfile, fcntl.LOCK_EX)
        if a.command == 'all':
            build_all()
        elif a.command == 'doctor':
            doctor()
        elif a.command == 'prepare':
            prepare(a.sources or LOCK)
        elif a.command == 'check':
            check()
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
