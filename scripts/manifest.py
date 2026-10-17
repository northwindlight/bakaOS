#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path
import subprocess
import platform
import os

r = Path(__file__).resolve().parents[1]
out = r / 'out/artifacts'
files = {}
for name in ['rootfs.ubi', 'rootfs.ubifs', 'rootfs.tar.gz', 'kernel.uImage', 'dtb',
             'initramfs.cpio.gz', 'u-boot.bin', 'opensbi.bin', 'u-boot.fex',
             'boot_package.fex', 'pack-inputs.json']:
    p = out / name
    if p.exists():
        files[name] = {'bytes': p.stat().st_size, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
manifest = {'board': 'allwinner-d1-nezha-1gb-256mb-nand', 'status': 'development-unflashed',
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
for tool in ['riscv64-linux-gnu-gcc', 'clang', 'mkfs.ubifs', 'ubinize']:
    p = subprocess.run([tool, '--version'], capture_output=True, text=True, check=True)
    manifest['build_environment'][tool] = p.stdout.splitlines()[0]
(out/'sources.lock.json').write_bytes((r/'sources.lock.json').read_bytes())
(out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
(out / 'SHA256SUMS').write_text(''.join(f'{v["sha256"]}  {k}\n' for k, v in sorted(files.items())))
print('Artifact checksums and source manifest written; hardware validation remains separate.')
