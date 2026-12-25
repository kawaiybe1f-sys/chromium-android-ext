"""Sisoの空運転の記録から、予定の工程を C/C++ とその他に分けて数える"""
import collections, json, re, sys
c, k = collections.Counter({"C/C++": 0}), collections.Counter()
for l in open(sys.argv[1], errors="replace"):
    if not l.startswith("{"): continue
    r = json.loads(l.strip().rstrip(",")); o = (r.get("outputs") or [""])[0]
    if not o: continue
    a = "C/C++" if re.search(r"(^|_)(cc|cxx)$", r.get("action") or "") else "その他"; c[a] += 1; k[(r.get("rule") or r.get("action") or "?")[:60]] += 1
for a, n in c.items(): print(a, n)
for a, n in k.most_common(8): print("  ", n, a)
