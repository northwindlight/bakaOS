#!/usr/bin/env python3
"""Replace Kconfig values, including disabled entries, without duplicate assignments."""
import re
import sys
from pathlib import Path

path = Path(sys.argv[1])
updates = dict(arg.split('=', 1) for arg in sys.argv[2:])
lines = []
for line in path.read_text().splitlines():
    m = re.match(r'(CONFIG_\w+)=|# (CONFIG_\w+) is not set$', line)
    if not m or (m[1] or m[2]) not in updates:
        lines.append(line)
for k, v in updates.items():
    lines.append(f'# {k} is not set' if v == 'n' else f'{k}={v}')
path.write_text('\n'.join(lines) + '\n')
