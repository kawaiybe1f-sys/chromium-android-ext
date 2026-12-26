"""パッチで変えたソースが、できたAPKまで届いているかを調べる。
  patch_in_apk.py keep  <out> <置き場>                 作る前に、前のAPKと .o を取っておく
  patch_in_apk.py check <out> <置き場> <dexdump> <パッチの置き場>   作った後に比べる
"""
import glob, hashlib, json, os, re, shutil, subprocess, sys, zipfile
mode, out, keep = sys.argv[1:4]; apk = out + "/apks/ChromePublic.apk"
OBJS = ["obj/components/omnibox/browser/**/autocomplete_input.o", "obj/components/omnibox/browser/**/verbatim_match.o"]
sha = lambda b: hashlib.sha256(b).hexdigest()[:16]
find = lambda pat: sorted(glob.glob(f"{out}/{pat}", recursive=True))
if mode == "keep":
    os.makedirs(keep, exist_ok=True); shutil.copy(apk, keep + "/old.apk")
    if os.path.exists(apk + ".mapping"): shutil.copy(apk + ".mapping", keep + "/old.mapping")
    for p in OBJS:
        for f in find(p): shutil.copy(f, keep + "/" + os.path.basename(f))
    sys.exit()
dexdump, patches = sys.argv[4:6]
def so(p):
    with zipfile.ZipFile(p) as z: return next(z.read(n) for n in z.namelist() if n.endswith("/libchrome.so"))
new, old = so(apk), so(keep + "/old.apk"); print("libchrome.so 前", sha(old), "今", sha(new), "違う" if old != new else "同じ")
same = [f for f in find("libchrome.so") if open(f, "rb").read() == new]; print("今回のoutの物と一致:", same or "なし")
for p in OBJS:
    for f in find(p):
        a, b = open(keep + "/" + os.path.basename(f), "rb").read(), open(f, "rb").read()
        print(os.path.basename(f), "変わった" if a != b else "同じ", len(a), len(b), "単語file:", len(re.findall(rb"(?<![\x20-\x7e])file\x00", a)), "→", len(re.findall(rb"(?<![\x20-\x7e])file\x00", b)), "ライブラリより先にできた:", os.path.getmtime(f) <= os.path.getmtime(out + "/lib.unstripped/libchrome.so") if os.path.exists(out + "/lib.unstripped/libchrome.so") else "?")
# 開発者ツールの項目の文字列を使うメソッドを、前と今のdexで比べる
rid = set()
for f in glob.glob(out + "/**/*R.txt", recursive=True):
    for m in re.finditer(r"int string menu_dev_tools (0x[0-9a-f]+)", open(f, errors="replace").read()): rid.add(m[1])
names = {}; cls = None
for l in open(apk + ".mapping", errors="replace") if os.path.exists(apk + ".mapping") else []:
    if l[0] not in " #":
        m = re.match(r"(\S+) -> (\S+):", l); cls = m and (m[1], m[2])
    elif cls and "(" in l and "TabbedAppMenu" in cls[0] or cls and "MoreToolsItemBuilder" in l:
        m = re.search(r"(\S+)\(.*\).* -> (\S+)$", l.strip()); m and names.setdefault((cls[1], m[2]), set()).add(m[1].split(".")[-1] if "." not in m[1] else ".".join(m[1].split(".")[-2:]))
print("対応表のメソッド", len(names), "文字列の番号", sorted(rid))
def uses(p):
    d = keep + "/dex"; shutil.rmtree(d, ignore_errors=True); os.makedirs(d); r = {}
    with zipfile.ZipFile(p) as z: [z.extract(n, d) for n in z.namelist() if re.fullmatch(r"classes\d*\.dex", n)]
    for f in sorted(os.listdir(d)):
        me = None
        for l in subprocess.Popen([dexdump, "-d", f"{d}/{f}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace").stdout:
            m = re.search(r"\|\[[0-9a-f]+\] (\S+?)\.([^.:]+):", l)
            if m: me = (m[1], m[2])
            if "DevTools" in l and "const-string" in l: pass
            if any(x[2:] in l for x in rid) and "const" in l: r[me] = r.get(me, 0) + 1
    return r
for t, p in (("前", keep + "/old.apk"), ("今", apk)):
    for k, n in uses(p).items(): print(t, "のdexで開発者ツールの項目を作る所:", k, n, "回", sorted(names.get(k, []))[:6])
j = [f for f in glob.glob(out + "/**/*.jar", recursive=True) if "chrome_java" in f and os.path.getsize(f) > 1e6]
for f in j[:40]:
    with zipfile.ZipFile(f) as z:
        c = [n for n in z.namelist() if n.endswith("tabbed_mode/TabbedAppMenuPropertiesDelegate.class")]
        if c:
            t = z.extract(c[0], keep + "/cls"); s = subprocess.run([next(iter(glob.glob("third_party/jdk/current/bin/javap")), "javap"), "-p", "-c", t], capture_output=True, text=True).stdout; me = ""; hit = []
            for l in s.splitlines():
                if re.match(r"  \S.*\(.*\);?$", l): me = re.search(r"(\w+)\(", l)[1]
                if "buildDevToolsItem" in l: hit.append(me)
            print("Javaの部品", f.replace(out, ""), "buildDevToolsItemを呼ぶ所:", hit); break
