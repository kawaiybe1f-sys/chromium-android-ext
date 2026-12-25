"""内容のハッシュで名付けられたキャッシュを合わせる。同じハッシュの物が既にあれば足さない。"""
import os, re, shutil, sys

src, dst = sys.argv[1:]
key = lambda n: (re.match(r"[0-9a-f]{64}", n) or re.match(r".*", n)).group(0)
added = same = 0
for d, _, files in os.walk(src):
    to = os.path.join(dst, os.path.relpath(d, src))
    os.makedirs(to, exist_ok=True)
    have = {key(n) for n in os.listdir(to)}
    for n in files:
        if key(n) in have:
            same += 1
        else:
            shutil.copy2(os.path.join(d, n), os.path.join(to, n))
            added += 1
print(f"{src}: {added}個を追加、{same}個は重複")
