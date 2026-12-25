"""APKの言語ごとの大きさを足す。 apk_lang.py <APK> [残す言語,...]"""
import collections, re, sys, zipfile
z = zipfile.ZipFile(sys.argv[1]); g = collections.Counter(); keep = set((sys.argv[2] if len(sys.argv) > 2 else "en,ja").split(","))
for i in z.infolist():
    m = re.search(r"locales(?:#lang_(\w+))?/([\w-]+)\.pak", i.filename)
    if m: g[m[2]] += i.compress_size
print("pakの言語", len(g), "合計MB", round(sum(g.values()) / 1e6, 1)); print({k: round(v / 1e6, 2) for k, v in g.most_common()})
k = sum(v for n, v in g.items() if n.split("-")[0] in keep and n != "en-XA"); print("残す言語", keep, "のpak", round(k / 1e6, 2), "MB")
print("同じ言語のファイルの例", [i.filename for i in z.infolist() if i.filename.endswith("/ja.pak")], "arsc", z.getinfo("resources.arsc").file_size / 1e6)
