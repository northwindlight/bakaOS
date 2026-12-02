#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path
import subprocess
import platform
import os
import sys
import re

r = Path(__file__).resolve().parents[1]
out = r / 'out/artifacts'
files = {}
for name in ['rootfs.ubi', 'rootfs.ubifs', 'rootfs.tar.gz', 'kernel.uImage', 'dtb',
             'initramfs.cpio.gz', 'u-boot.bin', 'opensbi.bin', 'u-boot.fex',
             'boot_package.fex', 'pack-inputs.json']:
    p = out / name
    if p.exists():
        files[name] = {'bytes': p.stat().st_size, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
profile_file = r / 'out/build/linux/.baka-profile'
profile = profile_file.read_text().strip() if profile_file.is_file() else 'stock'
manifest = {'board': 'allwinner-d1-nezha-1gb-256mb-nand', 'status': 'development-unflashed',
            'profile': profile,
            'sources': json.loads((r / 'sources.lock.json').read_text()), 'artifacts': files}
manifest['build_environment'] = {'host_arch': platform.machine(),
    'source_date_epoch': os.environ.get('SOURCE_DATE_EPOCH', '1791676800')}
paths = []
for base, dirs, names in os.walk(r):
    dirs[:] = [d for d in dirs if d not in {'.git', '__pycache__'} and not (Path(base) == r and d == 'out')]
    for name in names:
        if name == 'local.env' or name.endswith('.pyc'):
            continue
        paths.append((Path(base)/name).relative_to(r))
recipe = hashlib.sha256()
for rel in sorted(paths):
    raw = os.fsencode(str(rel))
    p = r / rel
    recipe.update(raw + b'\0' + hashlib.sha256(p.read_bytes()).digest())
manifest['repository_source_sha256'] = recipe.hexdigest()
if (r/'.git').exists():
    p = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=r, capture_output=True, text=True)
    if p.returncode == 0:
        manifest['repository_commit'] = p.stdout.strip()
        manifest['repository_modified'] = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=r))
for tool in ['riscv64-linux-gnu-gcc', 'clang', 'mkfs.ubifs', 'ubinize']:
    p = subprocess.run([tool, '--version'], capture_output=True, text=True, check=True)
    manifest['build_environment'][tool] = p.stdout.splitlines()[0]
if '--prepare-rootfs' in sys.argv:
    info = {k: v for k, v in manifest.items() if k not in {'artifacts', 'status'}}
    path = r/'out/rootfs/etc/bakaos/build.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(info, indent=2)+'\n')
    release = r/'out/rootfs/etc/os-release'
    release.write_text(re.sub(r'^BUILD_ID=.*$', 'BUILD_ID="d1-'+recipe.hexdigest()[:12]+'"', (r/'rootfs/etc/os-release').read_text(), flags=re.M))
    print('Runtime source/version record written to /etc/bakaos/build.json')
    sys.exit(0)
(out/'sources.lock.json').write_bytes((r/'sources.lock.json').read_bytes())
(out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
(out / 'SHA256SUMS').write_text(''.join(f'{v["sha256"]}  {k}\n' for k, v in sorted(files.items())))
print('Artifact checksums and source manifest written; hardware validation remains separate.')
