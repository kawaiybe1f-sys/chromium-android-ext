"""オブジェクトの節ごとの大きさを足す。 obj_size.py save <一覧> <保存先> / obj_size.py cmp <前> <後>"""
import collections, json, random, struct, sys
def sec(p):
    b = open(p, "rb").read()
    if b[:4] != b"\x7fELF": return None
    off, = struct.unpack("<Q", b[40:48]); es, n, sx = struct.unpack("<HHH", b[58:64])
    first = struct.unpack("<IIQQQQIIQQ", b[off:off + 64])
    if n == 0: n = first[5]
    if sx == 0xffff: sx = first[6]
    S = [struct.unpack("<IIQQQQIIQQ", b[off + i * es:off + i * es + 64]) for i in range(n)]; st = S[sx][4]; g = collections.Counter()
    for s in S:
        if not s[2] & 2 or s[1] == 8: continue             # 実行時に読み込む節だけ。bssは除く
        nm = b[st + s[0]:b.index(b"\0", st + s[0])].decode()
        g["text" if s[2] & 4 else "eh_frame" if "eh_frame" in nm else "data"] += s[5]
    return g
if sys.argv[1] == "save":
    out = {}
    for p in open(sys.argv[2]).read().split():
        try: g = sec(p)
        except OSError: g = None
        if g: out[p] = g
    json.dump(out, open(sys.argv[3], "w")); print(len(out), "個", dict(sum((collections.Counter(v) for v in out.values()), collections.Counter())))
else:
    a, b = (json.load(open(x)) for x in sys.argv[2:4]); k = sorted(a.keys() & b.keys()); random.seed(1)
    print(f"比べた数 {len(k)}")
    for n in ("text", "eh_frame", "data"):
        f = lambda ks: sum(b[x].get(n, 0) for x in ks) / max(1, sum(a[x].get(n, 0) for x in ks))
        r = sorted(f(random.choices(k, k=len(k))) for _ in range(500))
        print(f"{n}: {sum(a[x].get(n,0) for x in k)/1e6:.2f} -> {sum(b[x].get(n,0) for x in k)/1e6:.2f}MB  比 {f(k):.3f}（95%の幅 {r[12]:.3f}〜{r[487]:.3f}）")
