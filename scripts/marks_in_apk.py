"""パッチの目印（patch-marks.txt）と、パッチが変えたソースの .o を、作る前と後で比べる。
  marks_in_apk.py keep  <out> <置き場> <パッチの置き場>
  marks_in_apk.py check <out> <置き場> <パッチの置き場>
"""
import collections, glob, hashlib, json, mmap, os, re, struct, sys, zipfile
mode, out, keep, patches = sys.argv[1:5]; apk = out + "/apks/ChromePublic.apk"; lib = out + "/lib.unstripped/libchrome.so"
marks = [l.rstrip("\n").split(" ", 2) for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "patch-marks.txt")) if l[0] != "#"]
def sections(m):
    off, = struct.unpack_from("<Q", m, 0x28); n, ix = struct.unpack_from("<HH", m, 0x3c)
    s = [struct.unpack_from("<IIQQQQIIQQ", m, off + 64 * i) for i in range(n)]
    name = lambda x: m[s[ix][4] + x:m.find(b"\0", s[ix][4] + x)].decode()
    return {name(x[0]): (x[4], x[5]) for x in s}
def look():
    r = {"o": {}, "sym": {}, "str": {}, "str16": {}, "map": {}}
    src = [(os.path.basename(p)[:4], f) for p in sorted(glob.glob(patches + "/*.patch")) for f in re.findall(r"^\+\+\+ b/(\S+)\.cc$", open(p, errors="replace").read(), re.M)]
    src += [(p, t) for p, k, t in marks if k == "obj"]
    for p, f in src:
        if f:
            d, b, hit = os.path.dirname(f), os.path.basename(f), []
            while d and not hit: hit = glob.glob(f"{out}/obj/{d}/*/{b}.o") + glob.glob(f"{out}/obj/{d}/{b}.o"); d = os.path.dirname(d)     # 親のBUILD.gnに書かれた物もある
            if not hit: r.setdefault("missing", []).append(f)
            for o in hit:
                r["o"].setdefault(os.path.relpath(o, out), [[], hashlib.sha256(open(o, "rb").read()).hexdigest()[:12], os.path.getmtime(o)])[0].append(p)
    with zipfile.ZipFile(apk) as z: so = next(z.read(n) for n in z.namelist() if n.endswith("/libchrome.so"))
    bid = lambda m: [m[a:a + n].hex()[-40:] for x, (a, n) in sections(m).items() if x == ".note.gnu.build-id"] + [sections(m)[".text"][1]]
    r["text"] = bid(so)     # 名前つきの部品は命令の中身を持たないので、番号と大きさで照合する
    if os.path.exists(lib):
        with open(lib, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            s = sections(m); r["text_unstripped"] = bid(m); r["lib_time"] = os.path.getmtime(lib)
            if ".symtab" in s:
                st, sn = s[".strtab"]; names = m[st:st + sn]; size = {}
                a, n = s[".symtab"]
                for x in struct.iter_unpack("<IBBHQQ", m[a:a + n]):
                    if x[1] & 15 == 2 and x[3]: size[x[0]] = x[5]      # 定義のある関数だけ
                r["funcs"] = len(size)
                for p, k, t in marks:
                    if k != "sym": continue
                    w = [y.encode() for y in t.split()]; i, hit = names.find(w[0]), {}
                    while i >= 0:
                        b = names.rfind(b"\0", 0, i) + 1; e = names.find(b"\0", i); nm = names[b:e]
                        if b in size and all(y in nm for y in w): hit[nm.decode()[:110]] = size[b]
                        i = names.find(w[0], e)
                    r["sym"][t] = hit
    for p, k, t in marks:
        if k == "str": r["str"][t] = so.count(t.encode())
        if k == "str16": r["str16"][t] = so.count(t.encode("utf-16-le"))
    mp = apk + ".mapping"; t = open(mp, errors="replace").read() if os.path.exists(mp) else ""
    for p, k, w in marks:
        if k == "map": r["map"][w] = len(re.findall(r"\b" + re.escape(w) + r"\(", t))
    return r
now = look()
if mode == "keep":
    os.makedirs(keep, exist_ok=True); json.dump(now, open(keep + "/marks.json", "w")); sys.exit()
old = json.load(open(keep + "/marks.json"))
print("本体の部品の番号と.textの大きさ: APK", now["text"], "名前つき", now.get("text_unstripped"), "→", "同じ物" if now["text"] == now.get("text_unstripped") else "照合できない", "/ 前", old["text"][0]); print("関数の数", now.get("funcs"))
c = collections.Counter()
for o, (p, h, t) in now["o"].items():
    s = "新しい" if o not in old["o"] else "変わった" if old["o"][o][1] != h else "同じ"; c[s] += 1
    if s != "同じ": print("  .o", s, ",".join(p), o, "" if t <= now.get("lib_time", 9e18) else "（ライブラリより後）")
print(".oの集計", dict(c), ".oがないソース:", now.get("missing", []))
for p, k, t in marks:
    if k != "obj": print("目印", p, k, t, "| 前", old[k].get(t), "| 今", now[k].get(t))
