"""APKの中身を種類ごとに数える。 apk_size.py <APK> <取り出し先>"""
import collections, os, re, sys, zipfile, zlib
z = zipfile.ZipFile(sys.argv[1]); g = collections.defaultdict(lambda: [0, 0, 0, 0]); st = collections.Counter()
def kind(n):
    if n.startswith("lib/"): return "ネイティブ"
    if n.endswith(".dex"): return "dex"
    if n.startswith("assets/locales") or re.search(r"locales.*\.pak$", n): return "言語のpak"
    if n.startswith("assets/"): return "assets（言語以外）"
    if n == "resources.arsc": return "resources.arsc"
    if n.startswith("res/"): return "res"
    return "その他"
for i in z.infolist():
    d = z.read(i); t = g[kind(i.filename)]
    c = len(zlib.compress(d, 9)) if len(d) < 3e8 else 0
    t[0] += 1; t[1] += i.file_size; t[2] += i.compress_size; t[3] += min(c, len(d)); st["圧縮なし" if i.compress_type == 0 else "圧縮あり"] += i.compress_size
print("APK", os.path.getsize(sys.argv[1]), dict(st))
print("種類\t個数\t展開MB\tAPK内MB\t仮に圧縮したMB")
for k, v in sorted(g.items(), key=lambda x: -x[1][2]): print(f"{k}\t{v[0]}\t{v[1]/1e6:.1f}\t{v[2]/1e6:.1f}\t{v[3]/1e6:.1f}")
print("大きい物:")
for i in sorted(z.infolist(), key=lambda i: -i.compress_size)[:30]: print(f"  {i.compress_size/1e6:7.2f}MB  {'圧縮なし' if i.compress_type == 0 else '圧縮あり'}  {i.filename}")
os.makedirs(sys.argv[2], exist_ok=True)
for i in z.infolist():
    if i.filename.startswith("lib/") and i.file_size > 1e6: open(f"{sys.argv[2]}/{os.path.basename(i.filename)}", "wb").write(z.read(i))
