"""標本のオブジェクトの重さを、場所ごとに集計する。 apk_sample.py <出力フォルダー> <標本> <記録>..."""
import collections, json, re, sys
want = set(open(sys.argv[2]).read().split()); last = {}
for p in sys.argv[3:]:
    for line in open(p, errors="replace"):
        line = line.strip().rstrip(",")
        if line.startswith("{"):
            r = json.loads(line)
            for o in r.get("outputs") or []:
                if o in want and not r.get("err"): last[o] = r
g = collections.defaultdict(list); shown = False
for o, r in last.items():
    s = {x["name"]: x["duration_ns"] / 1e9 for x in r.get("spans") or []}
    if not shown: print("例:", json.dumps({k: v for k, v in r.items() if k not in ("spans", "inputs")})[:900], sorted(s)); shown = True
    m = re.match(r"obj/(third_party/blink/renderer/\w+|\w+)", o)
    ex = r.get("exec_nanos", 0) / 1e9; cpu = (r.get("utime_nanos", 0) + r.get("stime_nanos", 0)) / 1e9
    g[m[1]].append((ex, cpu, r.get("max_rss", 0), s.get("exec-remote-exec-attempt", 0), r.get("inputs") if isinstance(r.get("inputs"), int) else len(r.get("inputs") or [])))
print("場所\t個数\t実行の平均秒\t90%点\t最大\tCPU平均秒\tメモリー最大\t送受信込みの平均秒\t入力の数")
for k, v in sorted(g.items()):
    e = sorted(x[0] for x in v); a = lambda i: sum(x[i] for x in v) / len(v)
    print(f"{k}\t{len(v)}\t{a(0):.2f}\t{e[len(e)*9//10]:.2f}\t{e[-1]:.2f}\t{a(1):.2f}\t{max(x[2] for x in v)}\t{a(3):.2f}\t{a(4):.0f}")
