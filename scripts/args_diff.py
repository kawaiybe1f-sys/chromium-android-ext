"""設定を変える前と後の `gn args --list --json` を比べ、値が変わった物を全部書く。 args_diff.py <前> <後>"""
import json, sys
def load(p): return {x["name"]: (x.get("current") or x["default"])["value"] for x in json.load(open(p))}
a, b = load(sys.argv[1]), load(sys.argv[2])
for n in sorted(set(a) | set(b)):
    if a.get(n) != b.get(n): print("設定", n, ":", a.get(n, "なし"), "→", b.get(n, "なし"))
print("比べた設定の数", len(b))
