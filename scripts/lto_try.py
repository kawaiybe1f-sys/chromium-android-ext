"""PGOとThinLTOの試し。libchrome.so に入る物だけを作ってリンクする。APKは作らない。
  lto_try.py plan <gnの出力> <割合%> <計画.json> [<名前>=<別のgnの出力>...]   作る .o と、リンクの命令を決める
  lto_try.py list <計画.json> <番号|rest> <総数>                自分の台が作る物の一覧
  lto_try.py missing <計画.json>                               リンクの前に、足りない入力を挙げる
  lto_try.py compile <計画.json> <置き場> <番号> <総数> <秒> [<名前>]   同じファイルを別の設定で作る（大きさと時間を比べるため）
  lto_try.py match <計画.json> <個数> [<パッチのファイル一覧>]   プロファイルが今のソースとどれだけ合うかを数える
  lto_try.py link <計画.json> <作業場所> <並列> <秒> [index]     リンクし、メモリーと時間を測る（index は全体の解析だけ）
  lto_try.py size <前の.so> <新しい.so>                         区画ごとの大きさと、圧縮した大きさを比べる
"""
import collections, concurrent.futures as cf, glob, hashlib, json, os, re, shlex, shutil, signal, struct, subprocess, sys, time, zlib

NAME = "libchrome.so"
h = lambda s: int(hashlib.sha256(s.encode()).hexdigest()[:12], 16)
def run(c, **k): return subprocess.run(c, capture_output=True, text=True, errors="replace", **k)

def compdb(gen, rule): return json.loads(run([os.environ["NINJA"], "-C", gen, "-t", "compdb", "-x", rule]).stdout)

def plan(gen, pct, dst, *others):
    """リンクの命令から入力を並べ、C/C++とそれ以外に分ける。何も作っていないoutでも使える"""
    ar, main, var = {}, None, {}                 # .aの中身とリンクの入力は、gnが書いた .ninja から読む（compdb -x は @"…" を展開しない）
    for f in glob.glob(os.path.join(gen, "obj/**/*.ninja"), recursive=True) + [os.path.join(gen, "build.ninja")]:
        cur = False
        for l in open(f):
            if l.startswith("build "):
                m = re.match(r"build (.*?)(?<!\$): (\S+)(.*)", l); t = lambda z: [os.path.normpath(re.sub(r"\$(.)", r"\1", y)) for y in re.findall(r"(?:\$.|[^\s$])+", z)]; cur = False
                if m[2].endswith(("alink", "solink")):
                    o = t(m[1])[0]; i = t(re.split(r" \|\|? ", m[3].rstrip("\n") + " ")[0])
                    if m[2] == "alink": ar[o] = [y for y in i if y.endswith(".o")]
                    elif o == NAME: main = i; cur = True
            elif cur and (m := re.match(r"  (libs|solibs) = (.*)", l)): var[m[1]] = shlex.split(m[2])
    e = [x for x in compdb(gen, "solink") if os.path.normpath(x["output"]) == NAME]
    assert len(e) == 1 and main, [x["output"] for x in e]
    cmd = shlex.split(e[0]["command"]); cmd = cmd[cmd.index("--") + 1:] if "--" in cmd else cmd
    r = [i for i, x in enumerate(cmd) if x.startswith("@") and x.endswith(".rsp")]; assert len(r) == 1, r
    cmd[r[0]:r[0] + 1] = main + var.get("solibs", []) + var.get("libs", [])
    link, objs, rest, seen = [], [], set(), set()
    for x in cmd:
        p = os.path.normpath(x)
        if p in ar: link += ["-Wl,--start-lib"] + ar[p] + ["-Wl,--end-lib"]; objs += ar[p]; continue
        if x.endswith(".o"): objs.append(p); x = p
        elif m := re.search(r"(?:^|[=,@])((?:\./)?(?:obj|gen|clang_\w+|lib)[\w.]*/[^,\"]+)$", x):
            if NAME not in x: rest.add(os.path.normpath(m[1]))
        link.append(x)
    objs = [o for o in objs if not (o in seen or seen.add(o))]
    want = lambda o: h(o) % 10000 < float(pct) * 100
    def cmds(g):                                # shlexは遅いので、作る分だけに使う
        r = {}
        for c in json.load(open(os.path.join(g, "compile_commands.json"))):
            m = re.search(r" -o (\S+)", c["command"]); o = m and os.path.normpath(m[1])
            if o in seen: r[o] = (os.path.normpath(c["file"]), shlex.split(c["command"]) if want(o) else None)
        return r
    cc = cmds(gen); rest |= {o for o in objs if o not in cc}; pick = sorted(o for o in cc if want(o))
    d = {"out": os.path.abspath(gen), "link": link, "all": len(objs), "ncc": len(cc), "rest": sorted(rest), "cc": {o: cc[o] for o in pick}, "alt": {}}
    for x in others:
        n, g = x.split("="); c = cmds(g); d["alt"][n] = {o: c[o] for o in pick if o in c}
    json.dump(d, open(dst, "w"))
    print(f"リンクに入る .o {len(objs)}個（うちC/C++ {len(cc)}個）、作るC/C++ {len(pick)}個、C/C++以外の入力 {len(rest)}個"); print(sorted(rest)[:12])
    print("リンクの設定:", " ".join(x for x in link if re.search(r"lto|order|inline|call-graph|icf|gc-|O[0-3]$", x)))
    for n, c in [("今回", d["cc"])] + list(d["alt"].items()):
        o = pick[0] if pick else ""; o and print(f"コンパイルの設定の例（{n}）:", " ".join(x for x in c[o][1] if re.search(r"lto|prof|ext-tsp|pgo|inline|vtables|^-O", x)))

def list_(pl, i, n):
    """この番号の台が作る物。rest はC/C++以外"""
    d = json.load(open(pl)); print("\n".join(d["rest"] if i == "rest" else [o for o in d["cc"] if h("s" + o) % int(n) == int(i)]))

def missing(pl):
    """リンクの命令に出てくるのに、まだ無い物（Rustの標準ライブラリなど）"""
    d = json.load(open(pl)); os.chdir(d["out"]); r = {x for i, x in enumerate(d["link"]) if i and not x.startswith("-") and d["link"][i - 1] != "-o" and not os.path.exists(x)}
    print("\n".join(sorted(map(os.path.normpath, r))))

def one(o, a, dst, extra=()):
    a = list(a); i = a.index("-o"); a[i + 1] = os.path.join(dst, o)
    for f in ("-MF",):                                          # 依存の記録は作らない
        if f in a: j = a.index(f); a[j + 1] = os.path.join(dst, o + ".d")
    os.makedirs(os.path.dirname(a[i + 1]), exist_ok=True)
    p = subprocess.Popen(a + list(extra), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE); err = p.stderr.read(); _, st, ru = os.wait4(p.pid, 0); p.returncode = st
    return o, st, ru.ru_utime + ru.ru_stime, ru.ru_maxrss, err.decode(errors="replace")

def compile_(pl, dst, i, n, sec, alt=None):
    d = json.load(open(pl)); os.chdir(d["out"]); d["cc"] = d["alt"][alt] if alt else d["cc"]; t0 = time.time(); end = t0 + float(sec)
    todo = [o for o in d["cc"] if h("s" + o) % int(n) == int(i)]; cpu = rss = bad = done = 0; big = []
    with cf.ThreadPoolExecutor(os.cpu_count()) as ex:
        def job(o): return one(o, d["cc"][o][1], dst) if time.time() < end else None
        for r in ex.map(job, todo):
            if r is None: continue
            done += 1; cpu += r[2]; rss = max(rss, r[3]); big.append((r[2], r[0]))
            if r[1]:
                bad += 1
                if bad <= 5: print("失敗:", r[0], r[4][-600:])
            if done % 500 == 0: print(f"  {done}/{len(todo)} {time.time()-t0:.0f}秒", flush=True)
    s = sum(os.path.getsize(os.path.join(dst, o)) for o in todo if os.path.exists(os.path.join(dst, o))); b = sum(os.path.getsize(o) for o in todo if os.path.exists(o))
    print(f"作った {done}/{len(todo)}個、失敗 {bad}個、{time.time()-t0:.0f}秒、CPU {cpu:.0f}秒（1個 {cpu/max(done,1):.2f}秒）、1個の最大メモリー {rss/1e6:.2f}GB")
    print(f".o の合計 {s/1e6:.0f}MB（前のビルドの同じ物 {b/1e6:.0f}MB）。重い物:", [(f"{c:.0f}秒", os.path.basename(o)) for c, o in sorted(big)[-5:]])
    return 1 if bad or done < len(todo) else 0

ON = ["-Wprofile-instr-out-of-date", "-Wbackend-plugin", "-Wno-error", "-mllvm", "-pgo-warn-missing-function", "-mllvm", "-no-pgo-warn-mismatch=false", "-mllvm", "-no-pgo-warn-mismatch-comdat-weak=false"]
def match(pl, n, lst=None):
    d = json.load(open(pl)); os.chdir(d["out"]); src = d["cc"]
    groups = {"無作為": sorted(src, key=h)[:int(n)]}
    if lst:
        want = set(open(lst).read().split()); groups["パッチで変えたファイル"] = [o for o in src if os.path.relpath(src[o][0], "../..") in want]
    def job(o):
        a = list(src[o][1]); a[a.index("-o") + 1] = "-"; a = [x for x in a if x not in ("-c", "-flto=thin", "-fsplit-lto-unit", "-fwhole-program-vtables", "-Wno-backend-plugin", "-Wno-profile-instr-out-of-date")]
        if "-MF" in a: a[a.index("-MF") + 1] = "/dev/null"
        r = run(a + ["-S", "-emit-llvm"] + ON)
        if r.returncode: return o, None, r.stderr[-500:]
        cnt = {m[1]: int(m[2]) for m in re.finditer(r'^!(\d+) = !\{!"(?:synthetic_)?function_entry_count", i64 (-?\d+)', r.stdout, re.M)}
        have = hot = none = 0
        for l in r.stdout.split("\n"):
            if l.startswith("define "):
                m = re.search(r"!prof !(\d+)", l)
                if m and m[1] in cnt: have += 1; hot += cnt[m[1]] > 0
                else: none += 1
        return o, (have, hot, none, len(set(re.findall(r"hash mismatch\)\s*(\S+)", r.stderr))), len(set(re.findall(r"[Nn]o profile data available for function (\S+)", r.stderr)))), ""
    with cf.ThreadPoolExecutor(os.cpu_count()) as ex:
        for g, os_ in groups.items():
            t = [0] * 5; ok = 0
            for o, v, err in ex.map(job, os_):
                if v is None: print("失敗:", o, err); continue
                ok += 1; t = [x + y for x, y in zip(t, v)]
            print(f"{g}: {ok}/{len(os_)}ファイル。残った関数のうち記録あり {t[0]}（うち動いた記録 {t[1]}）、記録なし {t[2]}。形が変わって使えない {t[3]}、記録に名前がない {t[4]}")

def mem():
    return {l.split(":")[0]: int(l.split()[1]) / 1e6 for l in open("/proc/meminfo")}
def tree(pid):
    r, todo = [], [pid]
    while todo:
        p = todo.pop(); r.append(p)
        try: todo += [int(x) for t in os.listdir(f"/proc/{p}/task") for x in open(f"/proc/{p}/task/{t}/children").read().split()]
        except OSError: pass
    return r

def link(pl, work, jobs, sec, index=""):
    d = json.load(open(pl)); os.chdir(d["out"]); os.makedirs(work, exist_ok=True); a = []; use = 0; skip = False; res = os.path.join(work, NAME)
    cache = os.path.join(work, "cache"); os.makedirs(cache, exist_ok=True)
    lost = {x for x in d["link"] if x.endswith(".o") and not os.path.exists(x)}; print(f"足りない .o {len(lost)}個", sorted(lost)[:5])
    for x in d["link"]:
        if skip: skip = False; a.append(res); continue
        if x == "-o": skip = True; a.append(x); continue
        if x in ("-Wl,--start-group", "-Wl,--end-group"): continue     # lldは順番を気にしないので要らない。--start-lib と重ねられない
        if x in lost: continue
        if re.search(r"--thinlto-(jobs|cache-dir|cache-policy)|lldltocache|,-Map|separate-debug-file", x): continue
        if x.endswith(".o") and os.path.exists(x): use += 1
        a.append(x)
    lto = any("lto" in x for x in d["link"])
    if lto: a += [f"-Wl,--thinlto-jobs={jobs}", f"-Wl,--thinlto-cache-dir={cache}", "-Wl,--thinlto-cache-policy=prune_after=0s:cache_size=0%"]
    a += shlex.split(os.environ.get("EXTRA_LD", ""))
    if index: a += ["-Wl,--thinlto-index-only", f"-Wl,--thinlto-prefix-replace=obj/;{work}/index/obj/"]
    rsp = os.path.join(work, "link.rsp"); open(rsp, "w").write("\n".join('"' + x.replace("\\", "\\\\").replace('"', '\\"') + '"' for x in a[1:]))
    print(f".o {use}個でリンクする。並列 {jobs}{'、全体の解析だけ' if index else ''}", flush=True)
    t0 = time.time(); log = open(os.path.join(work, "link.log"), "w"); p = subprocess.Popen([a[0], "@" + rsp], stdout=log, stderr=log, start_new_session=True)
    pk = collections.Counter(); at = {}; nxt = 300; low = 1e9; sw0 = mem(); why = ""
    while p.poll() is None:
        time.sleep(1); s = collections.Counter()
        for q in tree(p.pid):
            try:
                for l in open(f"/proc/{q}/status"):
                    k = l.split(":")[0]
                    if k in ("RssAnon", "RssFile", "VmSwap"): s[k] += int(l.split()[1]) / 1e6
            except OSError: pass
        s["本体（退避を含む）"] = s["RssAnon"] + s["VmSwap"]; m = mem(); low = min(low, m["MemAvailable"])
        for k, v in s.items():
            if v > pk[k]: pk[k] = v; at[k] = time.time() - t0
        el = time.time() - t0
        if el > nxt: print(f"  {el:.0f}秒: 本体 {s['本体（退避を含む）']:.1f}GB、退避 {s['VmSwap']:.1f}GB、使える残り {m['MemAvailable']:.1f}GB、変換済み {len(os.listdir(cache))}個", flush=True); nxt += 300
        if el > float(sec): why = "時間切れ"; os.killpg(p.pid, signal.SIGKILL); p.wait()
    n = len([x for x in os.listdir(cache) if x.startswith("llvmcache-")])
    print(f"終了コード {p.returncode} {why}、{time.time()-t0:.0f}秒、変換済み {n}個。最大（GB）:", {k: (round(v, 2), f"{at[k]:.0f}秒") for k, v in pk.items()}, f"使える残りの最小 {low:.1f}GB")
    t = open(log.name, errors="replace").read(); n = len(re.findall("symbol ordering file: (?:no such|unable)", t)); n and print(f"並び順のファイルにあるが、使えない名前 {n}個"); print(t[-3000:] if p.returncode else t[-600:])
    return 0 if p.returncode == 0 else 1

def secs(p):
    b = open(p, "rb").read(); off, = struct.unpack("<Q", b[40:48]); es, n, sx = struct.unpack("<HHH", b[58:64])
    S = [struct.unpack("<IIQQQQIIQQ", b[off + i * es:off + i * es + 64]) for i in range(n)]; st = S[sx][4]
    return {b[st + s[0]:b.index(b"\0", st + s[0])].decode(): s[5] for s in S if s[2] & 2 and s[1] != 8}, b
def size(x, y):
    (a, ba), (b, bb) = secs(x), secs(y)
    for k in sorted(a.keys() | b.keys(), key=lambda k: -a.get(k, 0)):
        if max(a.get(k, 0), b.get(k, 0)) > 2e5: print(f"  {k:24s} {a.get(k,0)/1e6:8.2f} → {b.get(k,0)/1e6:8.2f}MB")
    z = [len(zlib.compress(v, 9)) for v in (ba, bb)]
    print(f"ファイル {len(ba)/1e6:.1f} → {len(bb)/1e6:.1f}MB、圧縮（zlib 9）{z[0]/1e6:.1f} → {z[1]/1e6:.1f}MB（{(z[1]-z[0])/1e6:+.1f}MB）")

if __name__ == "__main__":
    c, *a = sys.argv[1:]; sys.exit({"plan": plan, "list": list_, "missing": missing, "compile": compile_, "match": match, "link": link, "size": size}[c](*a))
