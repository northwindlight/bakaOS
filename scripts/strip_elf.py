#!/usr/bin/env python3
"""Strip target ELF files while preserving installed modes, including 0555."""
import os
from pathlib import Path
import subprocess
import sys


def strip_tree(root):
    for p in root.rglob('*'):
        if not p.is_file() or p.is_symlink():
            continue
        with p.open('rb') as f:
            header = f.read(20)
        if header[:4] != b'\x7fELF':
            continue
        if int.from_bytes(header[18:20], 'little') != 243:
            raise RuntimeError(f'Host ELF in target image: {p.relative_to(root)}')
        mode = p.stat().st_mode & 0o7777
        p.chmod(mode | 0o200)
        try:
            subprocess.run([os.environ.get('STRIP', 'riscv64-linux-gnu-strip'),
                            '--strip-unneeded', str(p)], check=True)
        finally:
            p.chmod(mode)


if __name__ == '__main__':
    strip_tree(Path(sys.argv[1]))
