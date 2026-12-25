"""args.gn を作り直す。 make_args.py <今のargs.gn> <足す設定のファイル>...
目印より後ろは前のビルドで足した分なので捨てる。もとの設定と同じ名前があれば、足すほうを使う。"""
import re, sys
MARK = "# 足す設定"
base, add = open(sys.argv[1]).read().split(MARK)[0], "use_remoteexec = true\n" + "".join(open(p).read().rstrip("\n") + "\n" for p in sys.argv[2:])
names = set(re.findall(r"^(\w+) *=", add, re.M))
print("\n".join([l for l in base.splitlines() if not ((m := re.match(r"(\w+) *=", l)) and m[1] in names)] + [MARK, add.rstrip("\n")]))
