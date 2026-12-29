"""2つのAPKの .pak に入っている資源の番号を比べる（使わない文字列を外した結果が同じかを見る）。 pak_ids.py <今のAPK> <前のAPK>"""
import struct, sys, zipfile
def ids(b):
    v, = struct.unpack_from("<I", b)
    assert v == 5, f"知らない版 {v}"
    n, a = struct.unpack_from("<HH", b, 8); e = [struct.unpack_from("<HI", b, 12 + 6 * i) for i in range(n + 1)]
    r = {e[i][0]: b[e[i][1]:e[i + 1][1]] for i in range(n)}
    for i in range(a):
        x, j = struct.unpack_from("<HH", b, 12 + 6 * (n + 1) + 4 * i); r[x] = r[e[j][0]]
    return r
def load(p): z = zipfile.ZipFile(p); return {i.filename: z.read(i) for i in z.infolist() if i.filename.endswith(".pak")}
a, b = load(sys.argv[1]), load(sys.argv[2]); print("pakの数", len(a), len(b), "片方だけ", sorted(a.keys() ^ b.keys())[:5]); same = 0
for n in sorted(a.keys() & b.keys()):
    x, y = ids(a[n]), ids(b[n]); new, gone, diff = x.keys() - y.keys(), y.keys() - x.keys(), [k for k in x.keys() & y.keys() if x[k] != y[k]]
    if not (new or gone or diff): same += 1; continue
    if new or gone or same < 3 or "locales" not in n: print(f"{n}: {len(x)}個と{len(y)}個、増えた {len(new)} {sorted(new)[:8]}、消えた {len(gone)} {sorted(gone)[:8]}、中身が違う {len(diff)} {diff[:5]}")
print("番号も中身も同じpak", same, "/", len(a.keys() & b.keys()))
