#!/usr/bin/env python3
"""TOC1 (sunxi-package / boot_package) 解析器 —— 权威正确版（2026-08-19 基于 boot0 源码 private_toc.h 修正）

⚠️ 结构直接取自 `tina-d1-h/lichee/brandy-2.0/spl/include/private_toc.h` 的结构体，别再改：

sbrom_toc1_head_info_t  (head, 0x40 字节):
  magic[16] @0x00 = b"sunxi-package\\0\\0\\0"
  @0x10 = TOC_MAIN_INFO_MAGIC (0x89119800)   @0x14 = valid_len
  @0x20 = item_count                            @0x24 = total_len

sbrom_toc1_item_info_t  (每条 0x170 字节, 从 head 后 0x40 起连续排):
  name[64]  @0x00
  u32 data_offset @0x40
  u32 data_len    @0x44
  u32 encrypt     @0x48 (0=no aes 1=aes)
  u32 type        @0x4c
  u32 run_addr    @0x50 (bin 文件才有效)
  u32 index       @0x54
  u32 reserved[69]@0x58
  u32 end         @0x40+0x130? (0x170-4)

条目数据自带 sunxi_image_head:
  jal +0x1000 @数据+0x00, magic(8B)@+0x04, run_addr@+0x2c (boot0 读这里决定拷贝目标)
"""
import struct, sys

def parsepkg(path, extract=None):
    d = open(path, 'rb').read()
    assert d[:16] == b'sunxi-package\x00\x00\x00', \
        f"[pkg] head magic 错误: {d[:16]!r}（期望 sunxi-package\\0\\0\\0）"
    n = struct.unpack_from('<I', d, 0x20)[0]
    total = struct.unpack_from('<I', d, 0x24)[0]
    print(f"[pkg] {path} items={n} total=0x{total:x} ({len(d)})")

    descs = []
    off = 0x40  # head 之后第一条 descriptor
    for i in range(n):
        if off + 0x40 > len(d):
            print(f"  [warn] descriptor[{i}] 越界 @{off:#x}")
            break
        name = d[off:off+64].rstrip(b'\0').decode('latin1')
        data_offset = struct.unpack_from('<I', d, off + 0x40)[0]
        data_len    = struct.unpack_from('<I', d, off + 0x44)[0]
        encrypt     = struct.unpack_from('<I', d, off + 0x48)[0]
        itype       = struct.unpack_from('<I', d, off + 0x4c)[0]
        run_addr    = struct.unpack_from('<I', d, off + 0x50)[0]
        idx         = struct.unpack_from('<I', d, off + 0x54)[0]
        descs.append((name, off, data_offset, data_len, run_addr))
        print(f"  [{i}] {name:<12} desc@{off:#x} data_off={data_offset:#x} len={data_len:#x}({data_len}) "
              f"enc={encrypt} type={itype} run={run_addr:#010x} idx={idx}")
        # 条目数据头 sunxi_image_head (run_addr@0x2c)
        if data_offset and data_offset + 0x30 <= len(d):
            h = d[data_offset:data_offset+0x30]
            r = struct.unpack_from('<I', h, 0x2c)[0]
            print(f"            data_head@0x{data_offset:x}: jal={h[0:4].hex()} magic={h[4:12]!r} run@0x2c={r:#010x}")
        if extract == name:
            out = f"{extract}.bin"
            open(out, 'wb').write(d[data_offset:data_offset+data_len])
            print(f"            -> 提取 {data_len} bytes 到 {out}")
        off += 0x170
    return descs

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("用法: parsetoc1.py <boot_package.fex> [提取条目名]")
        sys.exit(1)
    parsepkg(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
