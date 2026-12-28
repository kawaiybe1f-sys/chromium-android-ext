"""gclientに渡すDEPSから、使わない部品の項目を抜く。 deps_trim.py <元のDEPS> <書く先> <抜く名前...>
DEPSが読む版の番号のファイル（version_file）の名前を1行ずつ出す。知らない名前があれば止める。"""
import ast, re, sys
src, dst, drop = sys.argv[1], sys.argv[2], set(sys.argv[3:]); text = open(src).read(); lines = text.splitlines(True)
for n in ast.parse(text).body:
    if isinstance(n, ast.Assign) and n.targets[0].id == "deps":
        d = n.value; ends = [k.lineno for k in d.keys[1:]] + [d.end_lineno]
        for k, v in zip(d.keys, d.values):
            if k.value in drop:
                drop.discard(k.value)
                for i in range(k.lineno - 1, v.end_lineno): lines[i] = "\n"
    if isinstance(n, ast.Assign) and n.targets[0].id == "recursedeps":
        for e in n.value.elts:
            if isinstance(e, ast.Constant) and e.value in sys.argv[3:]: lines[e.lineno - 1] = "\n"
if drop: sys.exit("DEPSにない名前: " + " ".join(sorted(drop)))
new = "".join(lines); ast.parse(new); open(dst, "w").write(new)
print(*sorted(set(re.findall(r"""['"]version_file['"]\s*:\s*['"]([^'"]+)""", new))), sep="\n")
