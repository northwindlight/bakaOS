import sys, struct

def unpack(path):
    d = open(path,'rb').read()
    n = len(d)
    # spare_head
    jal = d[0:4].hex()
    magic = d[4:12]
    cksum = struct.unpack('<I', d[0x0c:0x10])[0]
    align_size = struct.unpack('<I', d[0x10:0x14])[0]
    file_len   = struct.unpack('<I', d[0x14:0x18])[0]
    ub_len     = struct.unpack('<I', d[0x18:0x1c])[0]
    ver      = d[0x1c:0x24]
    plat     = d[0x24:0x2c]
    run_addr = struct.unpack('<I', d[0x2c:0x30])[0]
    boot_data_len = 0x640 - 0x30
    print(f"=== {path} ({n} = 0x{n:x}) ===")
    print(f"  jal={jal} magic={magic} cksum=0x{cksum:08x}")
    print(f"  align_size=0x{align_size:x} file_len=0x{file_len:x} uboot_len=0x{ub_len:x} run_addr=0x{run_addr:08x}")
    print(f"  ver={ver} plat={plat}")
    print(f"  boot_data 0x30..0x640: {d[0x30:0x640].hex()[:160]}...")
    # find dtb magic in tail
    MAGIC = b'\xd0\x0d\xfe\xed'
    i = d.rfind(MAGIC)
    if i < 0:
        print(f"  NO embedded dtb found (no FDT magic)")
    else:
        totalsize = struct.unpack('>I', d[i+4:i+8])[0]
        print(f"  embedded FDT at 0x{i:x} ({i} = 0x{i:x}), totalsize=0x{totalsize:x} ({totalsize}), ends at 0x{i+totalsize:x}")
        print(f"  code region: 0x640 .. 0x{i:x} = {i-0x640} bytes")
        print(f"  dtb region : 0x{i:x} .. 0x{i+totalsize:x}")
        print(f"  file tail after dtb: {n-(i+totalsize)} bytes")
    return n

for p in sys.argv[1:]:
    unpack(p)
