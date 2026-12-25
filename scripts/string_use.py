"""使われない文字列を言語のpakから外すと、どれだけ減るかを見積もる。 string_use.py <src> <out>
コンパイルしたC++と、その場所のヘッダーに名前が出てくる文字列だけを「使われる」と数える（公式の仕組みの近似で、少し多めに残る）。"""
import collections, glob, os, re, sys
src, out = sys.argv[1:3]; sys.path.insert(0, src + "/tools/grit")
from grit.format import data_pack
ids = {}
for root, _, fs in os.walk(out + "/gen"):
    for f in fs:
        if f.endswith(".h"):
            t = open(os.path.join(root, f), errors="replace").read()
            if "#define IDS_" in t or "#define IDR_" in t:
                for n, v in re.findall(r"#define (ID[SR]_\w+) (\d+)", t): ids[n] = int(v)
print("名前と番号の対応:", len(ids))
objs = set(); dirs = set()
for root, _, fs in os.walk(out + "/obj"):
    for f in fs:
        if f.endswith(".o"): objs.add(f[:-2])
used, files = set(), 0; tok = re.compile(r"\bID[SR]_\w+")
for base in (src, out + "/gen"):
    for root, ds, fs in os.walk(base):
        if base == src: ds[:] = [d for d in ds if d not in ("out", ".git", "node_modules", "llvm-build")]
        cc = [f for f in fs if f.endswith((".cc", ".c")) and os.path.splitext(f)[0] in objs and not re.search(r"(_unittest|_browsertest|_test|_mac|_win|_ios|_chromeos|_ash)\.cc$", f)]
        if re.search(r"/(ios|ash|chromeos|test|tests)(/|$)", root[len(base):]): cc = []
        hs = [f for f in fs if f.endswith((".h", ".inc")) and not (base != src and re.search(r"(resources|strings|resource).*\.h$", f))] if cc else []
        for f in cc + hs: used.update(tok.findall(open(os.path.join(root, f), errors="replace").read())); files += 1
num = {ids[n] for n in used if n in ids}; print("調べたファイル", files, "使われる番号", len(num))
def kept(p):
    r = data_pack.ReadDataPack(p); u = {k: v for k, v in r.resources.items() if k in num}
    return os.path.getsize(p), sum(len(v) + 6 for v in u.values()), len(r.resources), len(u)
tot = collections.Counter()
for p in sorted(glob.glob(out + "/gen/chrome/android/chrome_apk_paks/locales/*.pak")):
    a, b, c, d = kept(p); tot["前"] += a; tot["後"] += b; n = os.path.basename(p)
    if n in ("en-US.pak", "ja.pak", "ru.pak"): print(n, a, b, c, d)
print("言語のpak合計", {k: round(v / 1e6, 2) for k, v in tot.items()}); print("resources.pak", kept(out + "/gen/chrome/android/chrome_apk_paks/resources.pak"))
