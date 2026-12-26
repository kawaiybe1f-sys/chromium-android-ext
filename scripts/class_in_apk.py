"""差し替えたJavaのクラスが、APKのdexに1つだけ、差し替えた方で入っているかを調べる。
  class_in_apk.py <out> <前のAPKと対応表の置き場> <dexdump> <クラス名> <新しい方だけが呼ぶ物> [対応表で数えるメソッド名...]
"""
import glob, json, os, re, shutil, subprocess, sys, zipfile
out, keep, dexdump, cls, mark = sys.argv[1:6]; words = sys.argv[6:]
apk, path = out + "/apks/ChromePublic.apk", cls.replace(".", "/") + ".class"
def mapping(f):
    m, n = [], dict.fromkeys(words, 0)
    for l in open(f, errors="replace") if os.path.exists(f) else []:
        if l[0] not in " #" and l.startswith(cls): m.append(tuple(l.strip().rstrip(":").split(" -> ")))
        for w in words: n[w] += w + "(" in l
    return m, n
def dex(p, want):
    """クラスごとの定義の数、markを呼ぶクラス、フィールドの型"""
    d = keep + "/dex2"; shutil.rmtree(d, ignore_errors=True); os.makedirs(d); r = {}
    with zipfile.ZipFile(p) as z: [z.extract(n, d) for n in z.namelist() if re.fullmatch(r"classes\d*\.dex", n)]
    for f in sorted(os.listdir(d)):
        c = None
        for l in subprocess.Popen([dexdump, "-d", f"{d}/{f}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace").stdout:
            m = re.search(r"Class descriptor\s*: 'L(.*);'", l)
            if m:
                c = m[1].replace("/", "."); 
                if c in want: r.setdefault(c, {"定義": 0, "呼ぶ": 0, "型": []})["定義"] += 1
            elif mark in l and "invoke" in l: r.setdefault(c, {"定義": 0, "呼ぶ": 0, "型": []})["呼ぶ"] += 1
            elif c in want and re.match(r"\s+type\s*: '[^(]", l): r[c]["型"].append(l.split("'")[1])
    return r
for t, a, f in (("前", keep + "/old.apk", keep + "/old.mapping"), ("今", apk, apk + ".mapping")):
    m, n = mapping(f); print(t, "対応表:", m, "メソッドの行数:", n)
    print(t, "dex:", dex(a, {x[1] for x in m}))
# APKのdexの材料になったjarのうち、そのクラスを持つ物
has = {}
def holds(j):
    if j not in has:
        p = os.path.join(out, j)
        try:
            with zipfile.ZipFile(p) as z: has[j] = path in z.namelist()
        except (OSError, zipfile.BadZipFile): has[j] = False
    return has[j]
def walk(o, k=""):
    if isinstance(o, dict):
        for a, b in o.items(): walk(b, k + "/" + a)
    elif isinstance(o, list) and o and all(isinstance(x, str) for x in o):
        h = [x for x in o if x.endswith(".jar") and holds(x)]
        if h: print("  ", k, "全", len(o), "個のうち:", h)
    elif isinstance(o, list):
        for x in o: walk(x, k + "[]")
for f in sorted(glob.glob(out + "/gen/chrome/android/chrome_public_apk*.json")): print("材料の一覧", os.path.basename(f)); walk(json.load(open(f)))
