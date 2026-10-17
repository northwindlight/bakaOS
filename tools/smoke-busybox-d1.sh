#!/bin/bash
# SPDX-License-Identifier: MIT
# Run on the build host. Only --help and pure data transforms are executed.
set -euo pipefail
NEW=$(realpath "${1:?busybox binary required}")
WANT=$(realpath "${2:?expected applet list required}")
QEMU=${QEMU:-qemu-riscv64-static}
python3 - "$NEW" "$WANT" "$QEMU" <<'PY'
from pathlib import Path
import subprocess,sys,tempfile,shutil
binary,want,qemu=sys.argv[1:]
with tempfile.TemporaryDirectory(prefix='baka-busybox-') as td:
    bb=Path(td)/'busybox'
    shutil.copy2(binary,bb)
    expected=Path(want).read_text().splitlines()
    failures=[]
    for applet in expected:
        p=subprocess.run([qemu,str(bb),applet,'--help'],input=b'',stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=10,cwd=td)
        if p.returncode<0 or b'applet not found' in p.stdout:
            failures.append(applet)
    if failures:sys.exit('Missing or crashed applets: '+', '.join(failures))
    cases=[(['cat'],b'hello\n',b'hello\n'),
           (['base64'],b'bakaOS',b'YmFrYU9T\n'),
           (['sort'],b'b\na\n',b'a\nb\n'),
           (['tr','a-z','A-Z'],b'bakaos',b'BAKAOS'),
           (['sed','s/world/bakaOS/'],b'hello world\n',b'hello bakaOS\n'),
           (['awk','{print $2}'],b'hello bakaOS\n',b'bakaOS\n'),
           (['sha256sum'],b'',b'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  -\n')]
    for args,data,expected_output in cases:
        p=subprocess.run([qemu,str(bb),*args],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10,cwd=td)
        if p.returncode or p.stdout!=expected_output:sys.exit(f'Functional failure: {args}')
    print(f'{len(expected)}/{len(expected)} applets available; {len(cases)} data transformation checks passed')
PY
