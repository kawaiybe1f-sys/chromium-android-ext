"""Ninjaの依存関係だけを読み、ビルドを複数の機械に分けたときの重複を数える。コンパイルはしない。

使い方: overlap.py <出力フォルダー> <対象> [<対象>...]
"""
import collections, os, re, sys, time, zlib

os.chdir(sys.argv[1])
targets = sys.argv[2:]
T0 = time.time()

ids, names = {}, []                 # ファイル名 -> 番号
def nid(s):
    i = ids.get(s)
    if i is None:
        i = ids[s] = len(names)
        names.append(s)
    return i

maker = {}                          # ファイル番号 -> それを作る工程の番号
rule, deps, first = [], [], []      # 工程ごとの規則名、必要なファイル、最初の出力
TOK = re.compile(r"(?:[^\s$:|]|\$.)+|:|\|\||\|@|\|")
UNESC = re.compile(r"\$(.)")

def read(path):
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        it = iter(f)
        for line in it:
            if line[0] in " \n#":
                continue
            while line.endswith("$\n"):
                line = line[:-2] + next(it).lstrip()
            if line.startswith("build "):
                toks = TOK.findall(line[6:])
                e = len(rule)
                k = toks.index(":")
                outs = [UNESC.sub(r"\1", t) for t in toks[:k] if t != "|"]
                rule.append(sys.intern(toks[k + 1]))
                deps.append([nid(UNESC.sub(r"\1", t)) for t in toks[k + 2:] if t not in ("|", "||", "|@")])
                first.append(outs[0])
                for o in outs:
                    maker[nid(o)] = e
            elif line.startswith(("subninja ", "include ")):
                read(UNESC.sub(r"\1", line.split(None, 1)[1].strip()))

read("build.ninja")
print(f"工程 {len(rule):,}、ファイル {len(names):,}（読み込み {time.time() - T0:.0f}秒）")

def closure(files):
    """filesを作るのに必要な工程の集まり"""
    seen, stack = set(), []
    for f in files:
        e = maker.get(f)
        if e is not None and e not in seen:
            seen.add(e); stack.append(e)
    while stack:
        for f in deps[stack.pop()]:
            e = maker.get(f)
            if e is not None and e not in seen:
                seen.add(e); stack.append(e)
    return seen

IS_C = re.compile(r"(^|_)(cc|cxx)$")
c_step = [bool(IS_C.search(r)) for r in rule]
real = [r != "phony" for r in rule]
def side(e):                        # 規則名に付く接頭辞で、道具用（ホスト）か端末用かを分ける
    return "ホスト" if re.match(r"clang_|v8_|.*_x64_|.*_x86_", rule[e]) else "arm64"

def pct(a, b):
    return f"{a:,}（{100 * a / b:.0f}%）" if b else str(a)

def analyse(label, tg, ns):
    all_ = closure([ids[t] for t in tg])
    C = {e for e in all_ if c_step[e]}
    other = {e for e in all_ if real[e] and not c_step[e]}
    print(f"\n## {label}")
    print(f"工程 {len(C) + len(other):,} = C/C++ {len(C):,} + 1台に残る工程 {len(other):,}")
    host = {e for e in C if side(e) == "ホスト"}
    print(f"C/C++の内訳: ホスト {pct(len(host), len(C))}、arm64 {pct(len(C) - len(host), len(C))}")
    pre = collections.Counter(re.sub(r"_?(cc|cxx)$", "", rule[e]) or "(標準)" for e in C)
    print("  規則の接頭辞:", dict(pre.most_common(8)))
    kinds = collections.Counter(re.sub(r"^(clang_x64_(for_rust_host_build_tools_)?|clang_\w+?_)", "", rule[e]) if not rule[e].startswith("__") else "生成などの処理" for e in other)
    print("  1台に残る工程の種類:", dict(kinds.most_common(12)))
    # ほかのC/C++を待たないと始められない共通部分。全部の台が必ず作る
    out = {}
    for n in ns:
        shards = []
        for i in range(n):
            mine = [ids[first[e]] for e in C if zlib.crc32(first[e].encode()) % n == i]
            shards.append(closure(mine))
        cs = [s & C for s in shards]
        cnt = collections.Counter(e for s in cs for e in s)
        shared = {e for e, k in cnt.items() if k > 1}
        everywhere = {e for e, k in cnt.items() if k == n}
        most = max(len(s) for s in cs)
        uniq = max(len(s - shared) for s in cs)
        oth = max(sum(1 for e in s if real[e] and not c_step[e]) for s in shards)
        print(f"\n### {n}台")
        print("各台がコンパイルするC/C++:", "、".join(pct(len(s), len(C)) for s in cs))
        for name, grp in (("ホスト", host), ("arm64", C - host)):
            print(f"  {name}: 1台あたり最大 {pct(max(len(s & grp) for s in cs), len(grp))}、2台以上で重複 {pct(len(shared & grp), len(grp))}")
        print(f"2台以上で重複するC/C++: {pct(len(shared), len(C))}。全部の台に共通: {pct(len(everywhere), len(C))}")
        print(f"共通部分を先に1台で作る場合: 先に {pct(len(shared), len(C))}、そのあと各台は最大 {pct(uniq, len(C))}")
        print(f"各台で必要な、C/C++以外の工程: 最大 {pct(oth, len(other))}")
        out[n] = (most, len(shared), uniq, oth)
        last = shared
    # arm64のC/C++を先に必要とする工程（重複の原因）を探す
    arm = [e for e in C if side(e) == "arm64"]
    direct = collections.Counter()
    for e in other:
        need = [f for f in deps[e]]
        k = sum(1 for f in need if maker.get(f) is not None and (c_step[maker[f]] and side(maker[f]) == "arm64"))
        if k: direct[rule[e]] += 1
    print("\narm64のオブジェクトを直接使う工程:", dict(direct.most_common(8)))
    return len(C), len(other), out, C, other

def cause(C, other):
    """コンパイルの前に必要な生成処理のうち、arm64のコンパイルを抱えている物"""
    memo = {}
    gens = collections.Counter()
    sample = list(C)[:: max(1, len(C) // 400)]
    for e in sample:
        for f in deps[e]:
            g = maker.get(f)
            if g is not None and not c_step[g]:
                gens[g] += 1
    rows = []
    for g, k in gens.most_common(60):
        n = sum(1 for x in closure([ids[first[g]]]) if c_step[x] and side(x) == "arm64")
        rows.append((n, k, first[g]))
    rows.sort(reverse=True)
    print("\nコンパイルの前提になっていて、arm64のコンパイルを多く抱える項目（件数、標本400中の出現、名前）:")
    for r in rows[:10]:
        print("  ", *r)

if "--selftest" not in targets:
    analyse("検算: base と net（実測は 6,066、5,432、5,459）", ["base:base", "net:net"], [2])
    nC, nO, res, C, other = analyse(" ".join(targets), targets, [2, 4, 8])
    cause(C, other)
    # 時間の見積もり。1分あたりの数は base と net の実測（1070秒のうち、仕上げの183秒を除いた分がC/C++）
    PREP = 13.0
    base_rate = (1070 - 183) / 60 / 6066
    print("\n## 時間の見積もり（分）。1台に残る工程の時間Kはどの方法でも同じだけ足されるので、除いて比べる")
    print("C/C++ 1個の重さをbase/netの1倍、2倍、4倍と置く。機械の速さは平均に対し、遅い台を1.17倍かかるとする（実測の差1.4倍から）")
    for w in (1, 2, 4):
        r = base_rate * w
        single = PREP + nC * r
        print(f"\n重さ{w}倍: 1台で最初から {single:,.0f}（6時間制限の引き継ぎは含まない）")
        for n, (most, sh, uq, oth) in res.items():
            a = PREP + most * r * 1.17 + PREP
            b = PREP + sh * r + PREP + uq * r * 1.17 + PREP
            print(f"  {n}台: そのまま分ける {a:,.0f}、共通部分を先に作る {b:,.0f}")
print(f"\n所要 {time.time() - T0:.0f}秒")
