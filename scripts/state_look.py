"""2つの途中経過から取り出した libchrome.so と .o を比べる。  state_look.py <前の置き場> <今の置き場> <llvm-objdump> <関数名の部分,区切り>..."""
import glob, hashlib, mmap, os, re, struct, subprocess, sys
old, new, objdump = sys.argv[1:4]; want = [w.split(",") for w in sys.argv[4:]]
def op(p): f = open(p, "rb"); return mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
def secs(m):
    off, = struct.unpack_from("<Q", m, 0x28); n, ix = struct.unpack_from("<HH", m, 0x3c); s = [struct.unpack_from("<IIQQQQIIQQ", m, off + 64 * i) for i in range(n)]
    nm = lambda x: m[s[ix][4] + x:m.find(b"\0", s[ix][4] + x)].decode()
    return [(nm(x[0]), x[3], x[4], x[5]) for x in s]
def funcs(m):
    d = {x[0]: x for x in secs(m)}; _, _, o, n = d[".symtab"]; _, _, so, sn = d[".strtab"]; names = m[so:so + sn]; r = {}
    st = {x[0]: x for x in struct.iter_unpack("<IBBHQQ", m[o:o + n]) if x[1] & 15 == 2 and x[3]}
    for w in want:
        b = [y.encode() for y in w]; i = names.find(b[0])
        while i >= 0:
            s = names.rfind(b"\0", 0, i) + 1; e = names.find(b"\0", i)
            if s in st and all(y in names[s:e] for y in b): r[names[s:e].decode()] = (st[s][4], st[s][5])
            i = names.find(b[0], e)
    return r
def at(m, addr, n):
    for nm, a, o, s in secs(m):
        if a and a <= addr < a + s: return m[o + addr - a:o + addr - a + n]
F = {}
for t, d in (("前", old), ("今", new)):
    a, b = op(d + "/libchrome.so"), op(d + "/lib.unstripped/libchrome.so"); sa, sb = secs(a), secs(b)
    print("==", t, "libchrome.so", hashlib.sha256(a[:]).hexdigest()[:16]); print(" .textの見出し", [x for x in sa if x[0].startswith(".text")], [x for x in sb if x[0].startswith(".text")])
    x = next(x for x in sa if x[0] == ".text"); y = next(y for y in sb if y[0] == ".text"); p, q = a[x[2]:x[2] + x[3]], b[y[2]:y[2] + y[3]]
    diff = [i for k in range(0, len(p), 4096) if p[k:k + 4096] != q[k:k + 4096] for i in range(k, min(k + 4096, len(p)), 4) if p[i:i + 4] != q[i:i + 4]]
    print(" .textの違う命令の数", len(diff), "場所", [hex(x[1] + i) for i in diff[:6]], "中身", [(p[i:i + 4].hex(), q[i:i + 4].hex()) for i in diff[:6]])
    f = funcs(b); F[t] = f; print(" 目印の関数でAPK用と名前つきが違う物:", [n[:80] for n, (v, s) in f.items() if at(a, v, s) != at(b, v, s)] or "なし", "/", len(f), "個")
for n in sorted(set(F["前"]) | set(F["今"])): print("関数の大きさ", F["前"].get(n, (0, "なし"))[1], "→", F["今"].get(n, (0, "なし"))[1], n[:120])
for n, (v, s) in F["今"].items():
    if "OnInject" in n:
        t = subprocess.run([objdump, "-d", f"--start-address={v}", f"--stop-address={v + s}", new + "/lib.unstripped/libchrome.so"], capture_output=True, text=True).stdout
        reg, got = {}, set()
        for l in t.splitlines():
            m = re.search(r"\b(movz?|movk)\s+([wx]\d+), #(-?0x[0-9a-f]+|-?\d+)(?:, lsl #(\d+))?", l)
            if m:
                k = int(m[3], 0) & (2**64 - 1); h = int(m[4] or 0); r = "x" + m[2][1:]; reg[r] = (k << h) if m[1] != "movk" else (reg.get(r, 0) & ~(0xffff << h)) | (k << h); got.add((reg[r] & (2**64 - 1)).to_bytes(8, "little"))
        print("OnInjectの中の文字のかけら", sorted(g.decode("latin1") for g in got if sum(32 < c < 127 for c in g) >= 4))
ob = lambda d: {os.path.relpath(f, d): hashlib.sha256(open(f, "rb").read()).hexdigest()[:12] for f in glob.glob(d + "/obj/**/*.o", recursive=True)}
a, b = ob(old), ob(new)
for f in sorted(set(a) | set(b)): print(".o", "同じ" if a.get(f) == b.get(f) else "変わった", a.get(f), b.get(f), f)
