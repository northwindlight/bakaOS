#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""merge-config.py —— 把配置片段合并进 `make allnoconfig` 生成的 .config

为什么不能直接 `cat 片段 >> .config`：
  kconfig(scripts/kconfig/confdata.c) 遇到同一个符号被赋值两次时，只打
  "trying to reassign symbol X" 警告并**丢掉第二次的值**。而 allnoconfig 生成的
  .config 里每个没打开的符号都有一行 `# CONFIG_X is not set` —— 那也是一次赋值。
  所以追加等于白写（实测 193 个 applet 一个都没开）。

做法：先删掉基线里同名的行，再追加片段；choice 成员如果基线已选中同一个就正好，
      不同则由随后的 `make oldconfig` 收敛。
"""
import re
import sys

LINE_RE = re.compile(r'^(?:CONFIG_([A-Za-z0-9_]+)=|# (CONFIG_([A-Za-z0-9_]+)) is not set$)')


def sym_of(line):
    m = LINE_RE.match(line)
    if not m:
        return None
    return m.group(1) or m.group(3)


def main():
    if len(sys.argv) != 3:
        raise SystemExit('用法: merge-config.py <.config> <片段>')
    base, frag = sys.argv[1], sys.argv[2]

    want = {}
    for line in open(frag, encoding='utf-8'):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        s = sym_of(line)
        if s:
            want[s] = line

    out, seen, replaced = [], set(), 0
    for line in open(base, encoding='utf-8'):
        line = line.rstrip('\n')
        s = sym_of(line)
        if s and s in want:
            if s not in seen:
                out.append(want[s])
                seen.add(s)
            replaced += 1
            continue                      # 丢弃基线里的旧值
        out.append(line)
    for s, line in want.items():
        if s not in seen:
            out.append(line)
    with open(base, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')
    print('   合并: 片段 %d 个符号；替换基线旧行 %d 行（去重后 %d 个），基线没有的 %d 个'
          % (len(want), replaced, len(seen), len(want) - len(seen)))


if __name__ == '__main__':
    main()
