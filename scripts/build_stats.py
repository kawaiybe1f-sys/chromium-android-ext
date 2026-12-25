"""途中まで進んだビルドの記録から、工程の重さと残りを調べる。コンパイルはしない。

使い方: build_stats.py <出力フォルダー> <対象>

表のほかに、工程の依存関係と実測の時間を小さく固めて標準出力に出す（あとで台数ごとの時間を試算するため）。
"""
import base64, collections, glob, json, os, re, sys, time, zlib

os.chdir(sys.argv[1]); target = sys.argv[2]
sys.setrecursionlimit(10000)
ids, names, maker, rule, deps, outs_ = {}, [], {}, [], [], []
def nid(s):
    i = ids.get(s)
    if i is None:
        i = ids[s] = len(names); names.append(s)
    return i
TOK, UN = re.compile(r"(?:[^\s$:|]|\$.)+|:|\|\||\|@|\|"), re.compile(r"\$(.)")
def read(path):
    it = iter(open(path, encoding="utf-8", errors="surrogateescape"))
    for line in it:
        if line[0] in " \n#": continue
        while line.endswith("$\n"): line = line[:-2] + next(it).lstrip()
        if line.startswith("build "):
            t = TOK.findall(line[6:]); k = t.index(":")
            o = [UN.sub(r"\1", x) for x in t[:k] if x != "|"]
            for x in o: maker[nid(x)] = len(rule)
            rule.append(sys.intern(t[k + 1])); outs_.append(o)
            deps.append([nid(UN.sub(r"\1", x)) for x in t[k + 2:] if x not in ("|", "||", "|@")])
        elif line.startswith(("subninja ", "include ")):
            read(UN.sub(r"\1", line.split(None, 1)[1].strip()))
read("build.ninja")

order, state = [], {}               # 依存が先に来る並び
stack = [(maker[ids[target]], 0)]
while stack:
    e, done = stack.pop()
    if done: order.append(e); continue
    if e in state: continue
    state[e] = 1; stack.append((e, 1))
    for f in deps[e]:
        m = maker.get(f)
        if m is not None and m not in state: stack.append((m, 0))
pos = {e: i for i, e in enumerate(order)}
IS_C = re.compile(r"(^|_)(cc|cxx)$")
isc = lambda e: bool(IS_C.search(rule[e]))

last, keys = {}, collections.Counter()
files = sorted(glob.glob("siso_metrics*.json*")); print("記録:", [(f, os.path.getsize(f)) for f in files])
for p in files:
    for line in open(p, errors="replace"):
        line = line.strip().rstrip(",")
        if not line.startswith("{"): continue
        try: r = json.loads(line)
        except ValueError: continue
        keys.update(list(r))
        for o in r.get("outputs") or []: last[o] = r
print("項目:", dict(keys))
smp = [r for r in last.values() if r.get("is_local")][5000:5001]
print("例:", json.dumps(smp)[:1800])

def cost(r):
    run = sum(s["duration_ns"] for s in r.get("spans") or [] if s["name"] == "exec-local-run")
    return run / 1e9, r.get("weighted_duration_nanos", 0) / 1e9
def cat(o, n=4):
    p = o.split("/")
    if p[0] != "obj" and len(p) > 1: return p[0] + "/" + "/".join(p[1:3])
    return "/".join(p[:min(n, len(p) - 2) + 1])
C = collections.defaultdict(lambda: [0, 0, 0.0, 0.0, 0]); K = collections.defaultdict(lambda: [0, 0, 0.0, 0.0])
rows, big = [], []
for e in order:
    o = outs_[e][0]; run = -1
    if rule[e] != "phony":
        r = next((last[x] for x in outs_[e] if x in last), None)
        exists = os.path.exists(o)
        w = 0
        if r is not None and exists and not r.get("err"): run, w = cost(r)
        if isc(e):
            t = C[cat(o)]; t[0] += 1
            if run >= 0: t[1] += 1; t[2] += run; t[3] += w; t[4] += os.path.getsize(o)
        else:
            k = rule[e] if not rule[e].startswith("__") else re.sub(r"^__+|___build.*|__\w*_rule$", "", re.sub(r".*?(java|dex|R8|r8|turbine|javac|grit|mojo|proto|bundle|typescript|dts|jni|aapt|res|lint)\w*.*", r"\1", rule[e]))[:24]
            t = K[k]; t[0] += 1
            if run >= 0: t[1] += 1; t[2] += run; t[3] += w
        if run >= 0: big.append((run, rule[e][:60], o))
    rows.append((e, run))
tot = [sum(v[i] for v in C.values()) for i in range(5)]
print(f"C/C++ {tot[0]:,}、終わった分 {tot[1]:,}、実行の合計 {tot[2]/3600:.2f}時間、壁時計への割り当て {tot[3]/60:.0f}分、オブジェクト {tot[4]/1e9:.2f}GB")
print("分類\t全体\t済み\t平均秒\t割当分\tMB")
for k, v in sorted(C.items(), key=lambda x: -x[1][0])[:130]:
    print(f"{k}\t{v[0]}\t{v[1]}\t{v[2]/max(1,v[1]):.2f}\t{v[3]/60:.1f}\t{v[4]/1e6:.0f}")
tot = [sum(v[i] for v in K.values()) for i in range(4)]
print(f"C/C++以外 {tot[0]:,}、終わった分 {tot[1]:,}、実行の合計 {tot[2]/3600:.2f}時間、割り当て {tot[3]/60:.0f}分")
for k, v in sorted(K.items(), key=lambda x: -x[1][0])[:45]:
    print(f"{k}\t{v[0]}\t{v[1]}\t{v[2]/max(1,v[1]):.2f}\t{v[3]/60:.1f}")
big.sort(reverse=True); print("長い工程:"); [print(f"  {a:.0f}秒 {b} {c}") for a, b, c in big[:25]]

# 固めた表。1行が1工程: 種類 秒 名前 依存（自分との差）
out = []
for i, (e, run) in enumerate(rows):
    d = sorted({i - pos[maker[f]] for f in deps[e] if maker.get(f) in pos})
    kind = "p" if rule[e] == "phony" else "c" if isc(e) else "o"
    out.append(f"{kind}\t{'' if run < 0 else format(run, '.2f')}\t{'' if kind == 'p' else outs_[e][0]}\t{rule[e] if kind == 'o' else ''}\t{' '.join(map(str, d))}")
b = zlib.compress("\n".join(out).encode("utf-8", "replace"), 9); s = base64.b85encode(b).decode()
print(f"固めた表: {len(out)}行、{len(b)/1e6:.1f}MB")
if len(s) < 25_000_000 and "--dump" in sys.argv:
    for i in range(0, len(s), 8000): print("@@" + s[i:i + 8000])
