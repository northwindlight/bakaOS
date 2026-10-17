#!/usr/bin/env python3
"""Parse Allwinner IMAGEWTY image: list items, extract named item data."""
import struct, sys

def parse(path, extract=None, outdir=None):
    data = open(path, 'rb').read()
    assert data[:8] == b'IMAGEWTY', f"not IMAGEWTY: {data[:8]!r}"
    items_count = struct.unpack_from('<I', data, 0x3C)[0]
    print(f"[header] magic=IMAGEWTY items_count={items_count} total={len(data)}")
    off = 0x400
    found = []
    for i in range(items_count):
        hdr = data[off:off+1024]
        magic = struct.unpack_from('<I', hdr, 0)[0]
        hdr_size = struct.unpack_from('<I', hdr, 4)[0]
        itype = hdr[8:16].rstrip(b'\0').decode('latin1')
        subtype = hdr[16:32].rstrip(b'\0').decode('latin1')
        name = hdr[36:36+32].rstrip(b'\0').decode('latin1')
        dlen = struct.unpack_from('<I', hdr, 292)[0]
        dlen2 = struct.unpack_from('<I', hdr, 300)[0]
        doff = struct.unpack_from('<I', hdr, 308)[0]
        if magic != 0x100:
            print(f"  [{i:2d}] @{off:#x} BAD magic 0x{magic:x} name={name!r}")
        else:
            print(f"  [{i:2d}] @{off:#x} type={itype:<12} subtype={subtype:<16} name={name:<20} dlen={dlen:#x}({dlen}) real={dlen2:#x} doff={doff:#x}")
            if extract and name == extract and outdir:
                blk = data[doff:doff+dlen2]
                out = f"{outdir}/{extract}.fex"
                open(out, 'wb').write(blk)
                print(f"    -> extracted {len(blk)} bytes to {out}")
        off += hdr_size
    return data

if __name__ == '__main__':
    img = sys.argv[1]
    extract = sys.argv[2] if len(sys.argv) > 2 else None
    outdir = sys.argv[3] if len(sys.argv) > 3 else '.'
    parse(img, extract, outdir)
