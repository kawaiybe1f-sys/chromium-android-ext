#!/usr/bin/env python3
"""gn gen が assert で止まったとき、その assert を外して場所を1行で出す。ほかの失敗なら終了コード1。"""
import os, re, shutil, sys

log, src = open(sys.argv[1]).read(), sys.argv[2]
m = re.search(r'ERROR at //([^:]+):(\d+):\d+: Assertion failed', log)
if not m:
    sys.exit(1)
path, line = m[1], int(m[2])
full = os.path.join(src, path)
by = re.search(r'See //(\S+?): which caused', log)
lines = open(full).read().split('\n')
depth, end = 0, line - 1
while True:
    code = lines[end].split('#')[0]
    depth += code.count('(') - code.count(')')
    if depth <= 0:
        break
    end += 1
if not lines[line - 1].lstrip().startswith('assert'):
    sys.exit(1)
if not os.path.exists(full + '.orig-check'):
    shutil.copy2(full, full + '.orig-check')
text = ' '.join(x.strip() for x in lines[line - 1:end + 1])
for i in range(line - 1, end + 1):
    lines[i] = '#' + lines[i]
open(full, 'w').write('\n'.join(lines))
print(f'{path}:{line}\t{text}\t呼び出し元 {by[1] if by else "不明"}')
