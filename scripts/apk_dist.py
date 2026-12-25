"""APK全体を、サーバー役1台と作業役の数台で作るための部品。小さな試験の dist.py を土台にしている。

  apk_dist.py control ME        サーバー役を決め、作業役を選び、ビルドの間ずっと見張る
  apk_dist.py find ME           作業役がサーバー役を探し、選ばれたかを聞く
  apk_dist.py worker ME         NativeLinkの作業役を動かす。外されたか、終わったら抜ける
  apk_dist.py config KIND IP    NativeLinkの設定を書き出す（server か worker）
  apk_dist.py serverload        サーバー役の使用率と転送量を、終わるまで測る

小さな試験との違い: 作業役の数を決め打ちにせず、途中で減っても続ける。中継に変わった台は外す。
ログは公開されるので、IPアドレスは出さない。
"""
import http.server, importlib.util, json, os, signal, subprocess, sys, threading, time

_s = importlib.util.spec_from_file_location("dist", os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist.py"))
d = importlib.util.module_from_spec(_s); _s.loader.exec_module(d)
D, CTRL = d.D, d.CTRL
MIN, MAX = int(os.environ.get("MIN_WORKERS", 3)), int(os.environ.get("MAX_WORKERS", 9))   # 始めるのに要る台数、使う上限
KEEP = int(os.environ.get("KEEP_WORKERS", 2))              # これを下回ったら、保存して次の回へ
MAX_MS = 100                                               # 往復の遅れがこれより大きい台は使わない
FAST = os.environ.get("FAST_DIR", "/opt/nl")               # 作業役の置き場。メモリーはコンパイルに残すのでディスクに置く

def get(name, default=""):
    try: return open(f"{D}/{name}").read().strip()
    except OSError: return default

def put(name, v):
    open(f"{D}/{name}.tmp", "w").write(v); os.replace(f"{D}/{name}.tmp", f"{D}/{name}")

def config(kind, ip):
    d.config(kind, ip)
    p = f"{D}/{kind}.json5"; c = json.load(open(p))
    if kind == "server":
        for s in c["stores"]:
            if s["name"] == "CAS": s["filesystem"]["eviction_policy"]["max_bytes"] = 25_000_000_000
        s = c["schedulers"][0]["simple"]
        s["max_worker_loss_retries"] = 10; s["max_job_retries"] = 3
    else:
        fast = c["stores"][1]["fast_slow"]["fast"]["filesystem"]
        fast["content_path"], fast["temp_path"], fast["eviction_policy"]["max_bytes"] = f"{FAST}/cas/content", f"{FAST}/cas/tmp", 15_000_000_000
        c["workers"][0]["local"]["work_directory"] = f"{FAST}/work"
    json.dump(c, open(p, "w"), indent=1)

def control(me):
    ip, _ = d.peers(); end = time.time() + 90; mine = int(me[1:])
    while mine and time.time() < end:                      # 番号の小さい候補がいれば譲る
        if any(k[0] == "s" and int(k[1:]) < mine for k in d.peers()[1]):
            print("ほかの台がサーバー役になるので、この台は使わない"); d.output("go", "false"); return
        time.sleep(3)
    d.output("go", "true"); print("::add-mask::" + ip)
    os.makedirs(D, exist_ok=True); put("state", "wait"); put("ip", ip)
    subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), "control-daemon"], stdout=open(f"{D}/control.log", "w"),
                     stderr=subprocess.STDOUT, start_new_session=True)

def control_daemon():
    ip, roles, up, fixed, t0 = get("ip"), {}, {}, False, time.time()
    lose = []                                              # 練習で急にいなくなる役の台
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            _, what, who = (self.path.split("/") + ["", ""])[:3]
            if what == "role": body = roles.get(who, "leave" if fixed else "wait")
            elif what == "up": up.setdefault(who, time.time()); put("up", str(len(up))); body = "ok"
            elif who in lose and time.time() - up.get(who, 1e12) > 120: body = "lose"
            else: body = "drop" if roles.get(who) == "drop" else get("state")
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body.encode())
        def log_message(self, *a): pass
    threading.Thread(target=http.server.ThreadingHTTPServer((ip, CTRL), H).serve_forever, daemon=True).start()
    while time.time() - t0 < 420:
        lat = {k: d.poke(x) for k, x in d.peers()[1].items() if k[0] == "w"}
        ps = d.peers()[1]
        ok = sorted((lat[k], k) for k in lat if k in ps and ps[k]["status"] == "Connected" and ps[k]["connectionType"] == "P2P" and lat[k] is not None and lat[k] <= MAX_MS)
        if time.time() - t0 > (120 if len(ok) >= MIN else 1e9):
            roles.update({k: "go" for _, k in ok[:MAX]}); fixed = True
            if os.environ.get("LOSE") and len(ok) > MIN: lose.append(ok[:MAX][-1][1]); d.result("practice", will_leave=lose)
            put("chosen", str(len(ok[:MAX])))
            d.result("chosen", workers={k: ms for ms, k in ok[:MAX]}, unused=[k for k in lat if k not in roles]); break
        time.sleep(3)
    else:
        fixed = True; put("state", "abort"); d.result("chosen", workers={}, note="直接つながる作業役が足りない")
    bad = {}
    while get("state") not in ("done", "abort"):
        ps = d.peers()[1]
        for k in [k for k, v in roles.items() if v == "go"]:
            link = ps[k]["connectionType"] if k in ps and ps[k]["status"] == "Connected" else "切断"
            bad[k] = bad.get(k, 0) + 1 if link != "P2P" else 0
            if bad[k] >= 6:                                # 約1分続いたら外す。残りの仕事はほかの台に回る
                roles[k] = "drop"; d.result("dropped", who=k, link=link, minutes=round((time.time() - t0) / 60))
        n = sum(v == "go" for v in roles.values()); put("alive", str(n))
        if n < KEEP and get("state") == "serve": put("few", "1")
        time.sleep(10)
    time.sleep(120)

def worker(me):
    ip = get("server"); config("worker", ip); t = time.time()
    os.makedirs(FAST, exist_ok=True)
    while (s := d.ask(ip, f"/state/{me}")) != "serve":
        if s in ("abort", "done", "drop") or time.time() - t > 4200: sys.exit("サーバー役が始まらなかった")
        time.sleep(3)
    p = subprocess.Popen([d.NL, f"{D}/worker.json5"], stdout=open(f"{D}/worker.log", "w"), stderr=subprocess.STDOUT,
                         env={**os.environ, "RUST_LOG": "info", "NL_LOG": "compact", "NO_COLOR": "1"})
    read = lambda: open(f"{D}/worker.log", errors="replace").read()
    while "Worker registered with scheduler" not in read():
        if p.poll() is not None or time.time() - t > 4400:
            print(read()[-3000:].replace(ip, "SERVER")); sys.exit("作業役を始められなかった")
        time.sleep(1)
    m = d.Meter(); d.ask(ip, f"/up/{me}"); miss = 0; low = 1e9
    while miss < 8:
        s = d.ask(ip, f"/state/{me}"); miss = miss + 1 if s is None else 0
        low = min(low, int(next(l for l in open("/proc/meminfo") if l.startswith("MemAvail")).split()[1]) / 1e6)
        if s == "lose": p.kill(); break                    # 練習: 予告なしにいなくなる
        if s in ("done", "abort", "drop") or p.poll() is not None: break
        time.sleep(5)
    r = m.done(); c = r.pop("cpu_every_5s"); r["cpu_every_5min"] = [round(sum(c[i:i + 60]) / len(c[i:i + 60])) for i in range(0, len(c), 60)]
    p.send_signal(signal.SIGTERM)
    d.result("worker", who=me, end=s, memory_left_min_gb=round(low, 1), disk=subprocess.run(["du", "-sh", FAST], capture_output=True, text=True).stdout.split("\t")[0],
             **d.log_counts(f"{D}/worker.log"), **r)

def serverload():
    m = d.Meter()
    while get("state") == "serve": time.sleep(2)
    r = m.done(); c = r.pop("cpu_every_5s"); r["cpu_every_5min"] = [round(sum(c[i:i + 60]) / len(c[i:i + 60])) for i in range(0, len(c), 60)]
    d.result("server", **r)

if __name__ == "__main__":
    f = {"control": control, "control-daemon": control_daemon, "find": d.find, "worker": worker, "config": config, "serverload": serverload}
    f[sys.argv[1]](*sys.argv[2:])
