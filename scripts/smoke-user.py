#!/usr/bin/env python3
"""Read-only qemu-user checks: versions and shell builtins, no host services."""
from pathlib import Path
import subprocess
import sys
import os
import tempfile

r = Path(__file__).resolve().parents[1]
fs = r / 'out/rootfs'
cases = [
    ('bin/bash', ['-c', 'printf "%s\\n" "bakaOS 中文"'], 'bakaOS 中文'),
    ('sbin/openrc', ['--version'], '0.63.3'),
    ('usr/sbin/dhcpcd', ['--version'], '10.5.2'),
    ('usr/sbin/dhcpcd', ['--printpidfile'], '/run/dhcpcd/pid'),
    ('usr/sbin/dropbear', ['-V'], '2026.94'),
]
if (fs/'usr/bin/ssh').exists():
    cases += [('usr/bin/ssh', ['-V'], '10.3p1'),
              ('usr/bin/openssl', ['version'], '3.5.7'),
              ('usr/libexec/sftp-server', ['-Q', 'requests'], 'realpath')]
with tempfile.TemporaryDirectory(prefix='qemu-user-', dir=r/'out') as td:
    prefix = Path(td)
    for name in ['bin', 'sbin', 'lib', 'usr']:
        (prefix/name).symlink_to(fs/name, target_is_directory=True)
    (prefix/'etc').mkdir()
    # qemu-user retains the build user's UID. Give version-only SSH checks a
    # passwd entry in a temporary prefix, never in the release rootfs.
    passwd = (fs/'etc/passwd').read_text()
    if not any(line.split(':')[2] == str(os.getuid()) for line in passwd.splitlines()):
        passwd += f'builder:x:{os.getuid()}:{os.getgid()}:build test:/tmp:/bin/bash\n'
    (prefix/'etc/passwd').write_text(passwd)
    (prefix/'etc/group').write_bytes((fs/'etc/group').read_bytes())
    for relative, args, expected in cases:
        p = subprocess.run(['qemu-riscv64-static', '-L', str(prefix), str(fs/relative), *args],
                           capture_output=True, text=True, timeout=30)
        output = p.stdout + p.stderr
        if p.returncode != 0 or expected not in output:
            sys.exit(f'{relative}: failed (rc={p.returncode})\n{output}')
        print(f'{relative}: OK ({expected})')
