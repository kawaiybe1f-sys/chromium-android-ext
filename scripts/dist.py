"""Siso（サーバー役）とNativeLink（リモート実行）で、複数のランナーにコンパイルを分ける試験の部品。

  dist.py cloud               クラウドと地域を出す。Azure以外なら go=false を残す
  dist.py config server IP    NativeLinkの設定（サーバーと、サーバー役の中の小さな作業役）を書き出す
  dist.py config worker IP    作業役の設定を書き出す。IPはサーバー役のもの
  dist.py control ME          サーバー役の連絡係。作業役を選び、状態を伝える
  dist.py find ME             作業役がサーバー役を探し、選ばれたかを聞く
  dist.py worker ME           NativeLinkの作業役を動かし、終わるまで使用率と転送量を測る
  dist.py stats FILE          Sisoの記録を集計する

ログは公開されるので、IPアドレスは出さない。
"""
import collections, http.client, http.server, json, os, re, signal, subprocess, sys, threading, time

TAG = f"cr-nettest-{os.environ.get('GITHUB_RUN_ID', '0')}"
ROOT = os.environ.get("CR_ROOT", "/cr")
D = os.environ.get("DIST_DIR", "/tmp/dist")               # 設定、状態、記録の置き場
CTRL, CAS, API = 8099, 50051, 50061
NEED = 2                                                   # 使う作業役の台数
SLOTS, SERVER_SLOTS = int(os.environ.get("SLOTS", 8)), int(os.environ.get("SERVER_SLOTS", 2))
NL = os.environ.get("NATIVELINK", "/usr/local/bin/nativelink")

def result(kind, **kw):
    print("RESULT " + json.dumps({"kind": kind, **kw}, ensure_ascii=False), flush=True)

def output(k, v):
    with open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a") as f:
        f.write(f"{k}={v}\n")

def cloud(who):
    import importlib.util
    s = importlib.util.spec_from_file_location("nattest", os.path.join(os.path.dirname(os.path.abspath(__file__)), "nattest.py"))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
    c = m.cloud()
    go = c["vendor"].startswith("Microsoft")
    result("runner", who=who, use=go, **c)
    output("go", str(go).lower())

# --- NativeLinkの設定 ---
def fs(path, size):
    return {"filesystem": {"content_path": f"{path}/content", "temp_path": f"{path}/tmp", "eviction_policy": {"max_bytes": size}}}

def config(kind, ip):
    names = ["", "main", "projects//instances/main", "projects/main", "projects/default/instances/main"]
    each = lambda **kw: [{"instance_name": n, **kw} for n in names]
    worker = lambda name, slots, base, ac: {"local": {
        "name": name, "worker_api_endpoint": {"uri": f"grpc://{ip}:{API}"}, "cas_fast_slow_store": "WORKER",
        "upload_action_result": {"ac_store": ac}, "work_directory": f"{base}/work", "max_inflight_tasks": slots,
        "platform_properties": {"OSFamily": {"values": ["Linux"]}}}}
    if kind == "server":
        base = f"{ROOT}/nl"
        c = {"stores": [{"name": "CAS", **fs(f"{base}/cas", 20_000_000_000)}, {"name": "AC", **fs(f"{base}/ac", 500_000_000)},
                        {"name": "WORKER", "fast_slow": {"fast": fs(f"{base}/wcas", 8_000_000_000), "slow": {"ref_store": {"name": "CAS"}}}}],
             "schedulers": [{"name": "S", "simple": {"supported_platform_properties": {"OSFamily": "priority", "InputRootAbsolutePath": "ignore"},
                                                     "client_action_timeout_s": 300, "worker_timeout_s": 60}}],
             "workers": [worker("server-", SERVER_SLOTS, base, "AC")] if SERVER_SLOTS else [],
             "servers": [{"name": "public", "listener": {"http": {"socket_address": f"{ip}:{CAS}"}}, "services": {
                              "cas": each(cas_store="CAS"), "ac": each(ac_store="AC"), "bytestream": each(cas_store="CAS"),
                              "execution": each(cas_store="CAS", scheduler="S"), "capabilities": each(remote_execution={"scheduler": "S"})}},
                         {"name": "workers", "listener": {"http": {"socket_address": f"{ip}:{API}"}}, "services": {"worker_api": {"scheduler": "S"}, "health": {}}}],
             "global": {"max_open_files": 60000}}
    else:
        base = f"{D}/fast"                                  # メモリー上に置く
        g = lambda t: {"grpc": {"instance_name": "main", "endpoints": [{"address": f"grpc://{ip}:{CAS}"}], "store_type": t, "connections_per_endpoint": 4}}
        c = {"stores": [{"name": "AC", **g("ac")}, {"name": "WORKER", "fast_slow": {"fast": fs(f"{base}/cas", 6_000_000_000), "slow": g("cas")}}],
             "workers": [worker("worker-", SLOTS, base, "AC")], "servers": [], "global": {"max_open_files": 60000}}
    os.makedirs(D, exist_ok=True)
    json.dump(c, open(f"{D}/{kind}.json5", "w"), indent=1)

# --- NetBird ---
def peers():
    p = subprocess.run(["sudo", "netbird", "status", "--json"], capture_output=True, text=True)
    try:
        st = json.loads(p.stdout)
    except ValueError:
        return "", {}
    out = {}
    for d in (st.get("peers") or {}).get("details") or []:
        m = re.match(re.escape(TAG) + r"-([sw]\d)\b", d["fqdn"])
        if m: out[m[1]] = d
    return (st.get("netbirdIp") or "").split("/")[0], out

addr = lambda d: d["netbirdIp"].split("/")[0]

def poke(d):
    o = subprocess.run(["ping", "-c", "5", "-i", "0.2", "-W", "2", "-q", addr(d)], capture_output=True, text=True).stdout
    m = re.search(r"= [\d.]+/([\d.]+)/", o)
    return float(m[1]) if m else None

# --- 使用率と転送量 ---
class Meter:
    def __init__(self):
        self.cpu, self.stop = [], False
        self.n0, self.t0 = self.net(), time.time()
        threading.Thread(target=self.run, daemon=True).start()
    def net(self):
        r = lambda x: int(open(f"/sys/class/net/wt0/statistics/{x}_bytes").read()) if os.path.exists("/sys/class/net/wt0") else 0
        return r("tx"), r("rx")
    def run(self):
        read = lambda: list(map(int, open("/proc/stat").readline().split()[1:9]))
        a = read()
        while not self.stop:
            time.sleep(5); b = read()
            tot, idle = sum(b) - sum(a), b[3] + b[4] - a[3] - a[4]
            self.cpu.append(100 * (1 - idle / max(1, tot))); a = b
    def done(self):
        self.stop = True; n = self.net(); c = self.cpu or [0]
        return {"seconds": round(time.time() - self.t0), "sent_mb": round((n[0] - self.n0[0]) / 1e6), "received_mb": round((n[1] - self.n0[1]) / 1e6),
                "cpu_avg": round(sum(c) / len(c)), "cpu_max": round(max(c)), "cpu_every_5s": [round(x) for x in c]}

# --- サーバー役の連絡係。状態はファイル D/state（wait, serve, done, abort）で伝える ---
def control(me):
    ip, _ = peers()
    if me != "s0":                                         # 予備。s0がいれば譲る
        end = time.time() + 60
        while time.time() < end:
            if "s0" in peers()[1]:
                print("s0がいるので、この台は使わない"); output("go", "false"); return
            time.sleep(3)
    output("go", "true"); output("ip", ip)
    print("::add-mask::" + ip)
    os.makedirs(D, exist_ok=True); open(f"{D}/state", "w").write("wait"); open(f"{D}/ip", "w").write(ip)
    subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), "control-daemon", me], stdout=open(f"{D}/control.log", "w"),
                     stderr=subprocess.STDOUT, start_new_session=True)

def control_daemon(me):
    ip, roles, up, t0 = open(f"{D}/ip").read(), {}, set(), time.time()
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            _, what, who = (self.path.split("/") + ["", ""])[:3]
            if what == "role": body = roles.get(who, "leave" if len(roles) and roles.get("fixed") else "wait")
            elif what == "up": up.add(who); open(f"{D}/up", "w").write(str(len(up))); body = "ok"
            else: body = open(f"{D}/state").read()
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body.encode())
        def log_message(self, *a): pass
    threading.Thread(target=http.server.ThreadingHTTPServer((ip, CTRL), H).serve_forever, daemon=True).start()
    while time.time() - t0 < 420:
        ps = {k: d for k, d in peers()[1].items() if k[0] == "w"}
        lat = {k: poke(d) for k, d in ps.items()}
        ps = {k: d for k, d in peers()[1].items() if k in ps}
        direct = sorted((lat[k], k) for k, d in ps.items() if d["status"] == "Connected" and d["connectionType"] == "P2P" and lat[k] is not None)
        if len(direct) >= NEED and time.time() - t0 > 75:
            for i, (ms, k) in enumerate(direct): roles[k] = "go" if i < NEED else "leave"
            roles["fixed"] = "yes"
            result("chosen", workers={k: ms for ms, k in direct[:NEED]}, unused=[k for _, k in direct[NEED:]], relayed=[k for k in ps if k not in roles])
            break
        time.sleep(3)
    else:
        result("chosen", workers={}, note="直接つながる作業役が足りない"); roles["fixed"] = "no"; open(f"{D}/state", "w").write("abort")
    # ビルドの間、中継に変わっていないかを見張る
    bad = 0
    while open(f"{D}/state").read() not in ("done", "abort"):
        ps = peers()[1]; use = [k for k, v in roles.items() if v == "go"]
        t = {k: ps[k]["connectionType"] if k in ps and ps[k]["status"] == "Connected" else "切断" for k in use}
        bad = bad + 1 if any(v != "P2P" for v in t.values()) else 0
        if bad: result("link", types=t)
        if bad >= 3 and open(f"{D}/state").read() == "serve":
            open(f"{D}/state", "w").write("abort"); subprocess.run(["pkill", "-INT", "-x", "siso"])
        time.sleep(10)
    time.sleep(120)                                        # 作業役が終わりに気づくまで待つ

def ask(ip, path):
    try:
        c = http.client.HTTPConnection(ip, CTRL, timeout=10); c.request("GET", path)
        return c.getresponse().read().decode()
    except OSError:
        return None

def find(me):
    end = time.time() + 600
    while time.time() < end:
        for k, d in peers()[1].items():
            if k[0] == "s" and (r := ask(addr(d), f"/role/{me}")) and r != "wait":
                print(f"{k}からの返事: {r}"); output("go", str(r == "go").lower())
                os.makedirs(D, exist_ok=True); open(f"{D}/server", "w").write(addr(d)); return
        time.sleep(3)
    print("サーバー役が見つからなかった"); output("go", "false")

def worker(me):
    ip = open(f"{D}/server").read()
    config("worker", ip)
    t = time.time()
    while (s := ask(ip, "/state")) != "serve":
        if s == "abort" or time.time() - t > 3000: sys.exit("サーバー役が始まらなかった")
        time.sleep(3)
    log = open(f"{D}/worker.log", "w")
    p = subprocess.Popen([NL, f"{D}/worker.json5"], stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "RUST_LOG": "info", "NL_LOG": "compact", "NO_COLOR": "1"})
    while "Worker registered with scheduler" not in open(f"{D}/worker.log", errors="replace").read():
        if p.poll() is not None or time.time() - t > 3200:
            print(open(f"{D}/worker.log", errors="replace").read()[-3000:].replace(ip, "SERVER")); sys.exit("作業役を始められなかった")
        time.sleep(1)
    m = Meter(); ask(ip, f"/up/{me}"); miss = 0
    while miss < 6:
        s = ask(ip, "/state"); miss = miss + 1 if s is None else 0
        if s in ("done", "abort"): break
        time.sleep(3)
    r = m.done(); p.send_signal(signal.SIGTERM)
    result("worker", who=me, end=s, **log_counts(f"{D}/worker.log"), **r)

def serverload():
    m = Meter()
    while open(f"{D}/state").read() == "serve": time.sleep(1)
    result("server", **m.done())

def log_counts(path):
    t = open(path, errors="replace").read()
    e = collections.Counter(re.findall(r"Command complete.*?exit_code[=:] ?(-?\d+)()", t))
    return {"actions": t.count("Command complete"), "nonzero": sum(n for k, n in e.items() if (k[0] or k[1]) != "0"),
            "warnings": len(re.findall(r"\bWARN\b", t)), "errors": len(re.findall(r"\bERROR\b", t))}

# --- Sisoの記録 ---
def stats(path):
    last, rows = {}, 0
    for line in open(path, errors="replace"):
        line = line.strip().rstrip(",")
        if line.startswith("{"):
            r = json.loads(line); rows += 1
            if r.get("outputs"): last[r["outputs"][0]] = r
    c = collections.Counter(); spans = collections.defaultdict(list)
    for r in last.values():
        isc = bool(re.search(r"(^|_)(cc|cxx)$", r.get("action") or ""))
        flags = "+".join(sorted(k for k, v in r.items() if v is True)) or "なし"
        c["C/C++" if isc else "その他", flags] += 1
        if isc:
            for s in r.get("spans") or []: spans[s["name"]].append(s["duration_ns"] / 1e9)
    print(f"記録 {rows}件、工程 {len(last)}件")
    for (k, f), n in c.most_common(): print(f"  {n:6d}  {k}  {f}")
    print("C/C++の内訳（秒、件数/中央値/90%点/合計）:")
    for k, v in sorted(spans.items(), key=lambda x: -sum(x[1]))[:16]:
        v.sort(); print(f"  {k:40s} {len(v):6d} {v[len(v)//2]:8.2f} {v[len(v)*9//10]:8.2f} {sum(v):10.0f}")

if __name__ == "__main__":
    f = {"cloud": cloud, "config": config, "control": control, "control-daemon": control_daemon, "find": find, "worker": worker, "stats": stats, "serverload": serverload,
         "counts": lambda p: result("server-worker", **log_counts(p))}
    f[sys.argv[1]](*sys.argv[2:])
