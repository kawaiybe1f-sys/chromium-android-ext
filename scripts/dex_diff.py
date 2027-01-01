"""2つのAPKのdexをクラスごとに比べ、違うクラスを元の名前で出す。 dex_diff.py <dexdump> <新> <旧> <新の対応表.gz> <旧の対応表.gz>"""
import collections, difflib, gzip, re, subprocess, sys, tempfile, zipfile
dd, new, old, mnew, mold = sys.argv[1:]
def names(p):
    d = {}
    for l in gzip.open(p, "rt", errors="replace"):
        m = re.match(r"(\S+) -> (\S+):$", l)
        if m: d[m[2]] = m[1]
    return d
def classes(apk):
    out = {}
    with zipfile.ZipFile(apk) as z, tempfile.TemporaryDirectory() as t:
        for n in sorted(x for x in z.namelist() if x.endswith(".dex")):
            p = z.extract(n, t); cur = None; buf = []
            for l in subprocess.Popen([dd, "-d", p], stdout=subprocess.PIPE, text=True, errors="replace").stdout:
                m = re.match(r"  Class descriptor  : 'L(.*);'", l)
                if re.match(r"Class #\d+ ", l): cur = None; continue
                if m: cur = m[1].replace("/", "."); out[cur] = buf = []; continue
                if cur is None: continue
                # 番地と、表の中の番号は、ほかのクラスの変化でずれるので除く
                l = re.sub(r"^[0-9a-f]{6}: [0-9a-f. ]+\|", "|", l); l = re.sub(r" // (method|field|string|type|class)@[0-9a-f]+", "", l)
                if re.match(r"\s*(source_file_idx|code|catches|positions|locals|insns size|0x[0-9a-f]+ line=|class_idx|superclass_idx|.*@ 0x)", l) or l.startswith("|["): continue
                buf.append(l.rstrip())
    return out
a, b, na, nb = classes(new), classes(old), names(mnew), names(mold)
print("クラスの数: 新", len(a), "旧", len(b))
print("新だけ:", [na.get(c, c) for c in a.keys() - b.keys()][:20]); print("旧だけ:", [nb.get(c, c) for c in b.keys() - a.keys()][:20])
diff = [c for c in a.keys() & b.keys() if a[c] != b[c]]
print("中身が違うクラス:", len(diff))
for c in sorted(diff)[:30]:
    d = [l for l in difflib.unified_diff(b[c], a[c], lineterm="", n=2)]
    print("==", c, na.get(c, c), "/", nb.get(c, c), "差の行", len(d)); print("\n".join(d[:60]))
