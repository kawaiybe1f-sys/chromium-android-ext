"""Sisoの記録（1行に1件のJSON）から、C/C++のコンパイルとキャッシュの数を数える。"""
import collections, json, re, sys

rows = []
for line in open(sys.argv[1], errors="replace"):
    line = line.strip().rstrip(",")
    if line.startswith("{"):
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
last = {}
for r in rows:
    outs = r.get("outputs") or ([r["output"]] if r.get("output") else [])
    if outs:
        last[outs[0]] = r
c = collections.Counter()
for r in last.values():
    kind = r.get("action") or r.get("rule") or "?"
    c[kind, bool(r.get("cached"))] += 1
is_c = lambda k: re.search(r"(^|[_/])(cc|cxx)$", k)
hit = sum(n for (k, h), n in c.items() if h and is_c(k))
tot = sum(n for (k, h), n in c.items() if is_c(k))
if "--hits" in sys.argv:
    print(hit)
elif "--rate" in sys.argv:
    print(f"{hit} / {tot}（{100 * hit / tot:.1f}%）" if tot else "C/C++の記録なし")
else:
    print(f"記録 {len(rows)}件、C/C++ {tot}件、うちキャッシュ {hit}件")
    for (k, h), n in c.most_common(14):
        print(f"  {n:6d}  {k}{'（キャッシュ）' if h else ''}")
    if rows:
        print("  例:", json.dumps(rows[len(rows) // 2])[:700])
