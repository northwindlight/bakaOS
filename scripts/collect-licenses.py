#!/usr/bin/env python3
"""Preserve the actual notices from every prepared runtime source."""
from pathlib import Path
import shutil

r = Path(__file__).resolve().parents[1]
src = r / 'out/src'
target = r / 'out/rootfs/usr/share/licenses'
notices = {
    'linux': ['COPYING', 'LICENSES/preferred/GPL-2.0'],
    'musl': ['COPYRIGHT'], 'busybox': ['LICENSE'], 'bash': ['COPYING'],
    'libcap': ['License'], 'openrc': ['LICENSE', 'AUTHORS'],
    'dropbear': ['LICENSE'], 'dhcpcd': ['LICENSE'],
    'openssh': ['LICENCE'], 'openssl': ['LICENSE.txt'], 'zlib': ['README'],
}
for name, files in notices.items():
    if not (src / name).exists():
        continue
    for rel in files:
        p = src / name / rel
        if not p.is_file():
            raise RuntimeError(f'Missing upstream notice: {name}/{rel}')
        dest = target / name / p.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
(target / 'bakaos').mkdir(parents=True, exist_ok=True)
shutil.copy2(r / 'LICENSE', target / 'bakaos/LICENSE')
