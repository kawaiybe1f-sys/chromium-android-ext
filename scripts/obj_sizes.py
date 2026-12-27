"""APKに入る区画（命令、定数、データ）の大きさを .o ごとに数える。  obj_sizes.py save <out> <json> / diff <out> <json>"""
import collections, glob, json, os, struct, sys
from concurrent.futures import ProcessPoolExecutor
def one(p):
    try:
        d = open(p, "rb").read()
        if d[:4] != b"\x7fELF" or d[4] != 2: return p, None
        off, = struct.unpack_from("<Q", d, 0x28); n, = struct.unpack_from("<H", d, 0x3c)
        if n == 0: n = struct.unpack_from("<Q", d, off + 32)[0]
        t = 0
        for i in range(n):
            _, ty, fl, _, _, sz = struct.unpack_from("<IIQQQQ", d, off + 64 * i)
            if fl & 2 and ty != 8: t += sz          # SHF_ALLOC で、中身のある物
        return p, t
    except Exception: return p, None
def scan(out):
    f = [p for d in ("media", "third_party/ffmpeg", "third_party/openh264", "third_party/webrtc", "third_party/webrtc_overrides", "third_party/blink/renderer/platform", "third_party/blink/renderer/modules", "content", "gpu", "components", "chrome/renderer") for p in glob.glob(f"{out}/obj/{d}/**/*.o", recursive=True)]
    with ProcessPoolExecutor() as ex: return {os.path.relpath(p, out): s for p, s in ex.map(one, f, chunksize=200) if s is not None}
if __name__ == "__main__":
    mode, out, js = sys.argv[1:4]; now = scan(out)
    if mode == "save": json.dump(now, open(js, "w")); print("数えた .o", len(now)); sys.exit()
    old = json.load(open(js)); g = collections.defaultdict(lambda: [0, 0, 0])
    for p in set(now) | set(old):
        a, b = old.get(p), now.get(p)
        if a == b: continue
        k = "/".join(p.split("/")[1:4] if p.startswith("obj/third_party") else p.split("/")[1:3]); g[k][0] += 1; g[k][1] += b - (a or 0) if b is not None else 0; g[k][2] += a is None
    for k, (n, d, new) in sorted(g.items(), key=lambda x: -abs(x[1][1])): print(f"大きさの差 {d/1e3:+9.1f}KB  変わった {n:4d} 新しい {new:4d}  {k}")
    print("合計", round(sum(v[1] for v in g.values()) / 1e6, 2), "MB（リンクで使われない分も含む）")
