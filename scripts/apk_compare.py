"""2つのAPKの中身を比べる（署名は除く）。 apk_compare.py <A> <B>"""
import re, sys, zipfile
def load(p):
    z = zipfile.ZipFile(p); return z, {i.filename: i for i in z.infolist() if not re.match(r"META-INF/", i.filename)}
(za, a), (zb, b) = load(sys.argv[1]), load(sys.argv[2])
n_res = 0; print("個数", len(a), len(b), "片方だけ", sorted(set(a) ^ set(b))[:10]); same = 0
for n in sorted(set(a) & set(b)):
    if a[n].CRC == b[n].CRC and a[n].file_size == b[n].file_size: same += 1; continue
    if n.startswith("res/"): n_res += 1; continue
    x, y = za.read(n), zb.read(n); d = sum(p != q for p, q in zip(x, y)) if len(x) < 5e6 else "?"
    print(f"違う {n} {len(x)} {len(y)} 違うバイト {d}")
print("res/の違い", n_res); print("同じ", same, "/", len(set(a) | set(b)))
