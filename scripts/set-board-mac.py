#!/usr/bin/env python3
"""Configure the bootloader's persistent default MAC, one address per board."""
import os
from pathlib import Path
import re
import sys

value = os.environ.get('BAKA_ETHADDR', '')
if not re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', value):
    sys.exit('Set BAKA_ETHADDR to a unique locally administered unicast MAC for this board')
first = int(value[:2], 16)
if first & 3 != 2:
    sys.exit('BAKA_ETHADDR must be locally administered and unicast (first octet low bits = 10)')
# With no header argument, preflight only validates the environment input.
if len(sys.argv) == 1:
    sys.exit(0)
p = Path(sys.argv[1])
text = p.read_text()
text, count = re.subn(r'"ethaddr=(?:@BAKA_ETHADDR@|[0-9a-fA-F:]{17})\\0"',
                       lambda m: '"ethaddr=' + value.lower() + '\\0"', text)
if count != 1:
    sys.exit('Expected exactly one bootloader ethaddr setting')
p.write_text(text)
