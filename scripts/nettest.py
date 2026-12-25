"""NetBirdでランナー同士をつなぎ、つながり方と速さを測る。コンパイルはしない。

  nettest.py check     アカウントを読むだけ。つないで安全かを判断する
  nettest.py setup     このテスト専用のグループと通信規則を作る
  nettest.py join X    1回だけ使える鍵を作ってX（a, b, c）として参加し、鍵を消す
  nettest.py measure X 測る（APIの鍵は使わない）
  nettest.py cleanup   このテストで作った物だけを消す

ログは公開されるので、既存の機器の名前、番号、件数、アドレスは出さない。
"""
import http.client, http.server, json, os, re, subprocess, sys, threading, time, urllib.error, urllib.request

API = "https://api.netbird.io/api"
RUN = os.environ["GITHUB_RUN_ID"]
TAG = f"cr-nettest-{RUN}"
DEV = "wt0"

def say(*a):
    print(*a, flush=True)

def api(method, path, body=None):
    req = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode())
    req.add_header("Authorization", "Token " + os.environ["NETBIRD_API_KEY"].strip())
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", "nettest")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = r.read()
            return json.loads(d) if d.strip() else None
    except urllib.error.HTTPError as e:
        # 応答の本文は、英単語だけの短い文のときに限ってログに出す（番号やアドレスを出さないため）
        try:
            m = json.loads(e.read())["message"]
        except Exception:
            m = ""
        m = m if re.fullmatch(r"[A-Za-z ,.'-]{1,90}", m) else "本文は非表示"
        sys.exit(f"NetBird API: {method} {path.split('/')[1]} が HTTP {e.code} を返した（{m}）")

def check():
    if not os.environ.get("NETBIRD_API_KEY", "").strip():
        sys.exit("シークレットが空。このリポジトリのActions用の場所に登録されていない")
    say("シークレット: 空ではない")
    # サービスユーザーの鍵では /users/current が使えないので、一覧から自分の役割だけを見る
    me = [u for svc in ("false", "true") for u in api("GET", f"/users?service_user={svc}") if u.get("is_current")]
    role = me[0]["role"] if me else ""
    known = {"owner", "admin", "network_admin", "auditor", "user", "billing_admin"}
    say("鍵の持ち主:", "サービスユーザー" if me and me[0].get("is_service_user") else "本人" if me else "不明",
        "、役割:", role if role in known else "不明")
    if role not in ("owner", "admin"):   # network_adminは参加用の鍵を作れない
        sys.exit("中止: 登録された鍵の役割では、テストに必要な物を作れない")
    peers = [p for p in api("GET", "/peers") if not p["name"].startswith("cr-nettest-")]
    allg = {g["id"]: g for g in api("GET", "/groups") if g["name"] == "All"}
    # 一覧と「All」の台数が食い違うなら、見えていない機器がある
    if sum(g["peers_count"] for g in allg.values()) > len(api("GET", "/peers")):
        sys.exit("中止: この鍵では見えない機器がある")
    open_all = False
    for p in api("GET", "/policies"):
        for r in p.get("rules") or []:
            if p["enabled"] and r["enabled"] and r["action"] == "accept":
                if set(allg) & {g["id"] for g in (r.get("sources") or []) + (r.get("destinations") or [])}:
                    open_all = True
    routed = bool(api("GET", "/routes")) or bool(api("GET", "/networks"))
    acc = api("GET", "/accounts")[0]["settings"]
    approval = bool((acc.get("extra") or {}).get("peer_approval_enabled"))
    say("既存の機器:", "あり" if peers else "なし")
    say("全員に通信を許す規則:", "あり" if open_all else "なし")
    say("経路やネットワークの設定:", "あり" if routed else "なし")
    say("新しい機器の承認が必要:", "はい" if approval else "いいえ")
    if approval:
        sys.exit("中止: 新しい機器の承認が必要な設定になっている")
    if peers and (open_all or routed):
        sys.exit("中止: ランナーが既存の機器に届く可能性がある")
    say("判定: つないでも、届くのはこのテストのランナーだけ")

def find(path, name):
    return next((x for x in api("GET", path) if x["name"] == name), None)

def setup():
    g = api("POST", "/groups", {"name": TAG, "peers": []})["id"]
    api("POST", "/policies", {"name": TAG, "description": "temporary connection test", "enabled": True, "rules": [
        {"name": TAG, "enabled": True, "action": "accept", "bidirectional": True, "protocol": "all",
         "sources": [g], "destinations": [g]}]})
    say("専用のグループと通信規則を1つずつ作った")

def status():
    p = subprocess.run(["sudo", "netbird", "status", "--json"], capture_output=True, text=True)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {}

def peers_now():
    out = {}
    for d in (status().get("peers") or {}).get("details") or []:
        m = re.match(re.escape(TAG) + r"-([abc])\b", d["fqdn"])
        if m:
            out[m[1]] = d
    return out

def join(who):
    g = find("/groups", TAG)["id"]
    k = api("POST", "/setup-keys", {"name": f"{TAG}-{who}", "type": "one-off", "expires_in": 86400, "auto_groups": [g],
                                    "usage_limit": 1, "ephemeral": True, "allow_extra_dns_labels": False})
    say(f"::add-mask::{k['key']}")
    env = {x: v for x, v in os.environ.items() if x != "NETBIRD_API_KEY"}
    env["NB_SETUP_KEY"] = k["key"]
    t = time.time()
    try:
        p = subprocess.run(["sudo", "--preserve-env=NB_SETUP_KEY", "netbird", "up", "--hostname", f"{TAG}-{who}",
                            "--disable-dns", "--disable-client-routes", "--disable-server-routes", "--block-lan-access"],
                           env=env, capture_output=True, text=True, timeout=180)
    finally:
        api("DELETE", f"/setup-keys/{k['id']}")
        say("使った鍵を消した")
    if p.returncode:
        txt = (p.stdout + p.stderr).replace(k["key"], "***")
        sys.exit("参加に失敗: " + (re.findall(r"code = \w+", txt) or ["理由は不明"])[0])
    say(f"参加にかかった時間: {time.time() - t:.1f}秒")

# --- 測定 ---
class Barrier:
    def __init__(self):
        self.c, self.seen = threading.Condition(), {}
    def wait(self, phase, who):
        with self.c:
            self.seen.setdefault(phase, set()).add(who)
            self.c.notify_all()
            return self.c.wait_for(lambda: len(self.seen[phase]) >= 2, timeout=600)

BLOB = os.urandom(90_000)           # base/netの試験でのオブジェクト1個の平均の大きさ
def serve(ip):
    b = Barrier()
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True
        def do_GET(self):
            if self.path == "/blob":
                body = BLOB
            else:
                _, phase, who = self.path.split("/")
                body = b"ok" if b.wait(phase, who) else b"timeout"
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body)
        def log_message(self, *a): pass
    class S(http.server.ThreadingHTTPServer):
        request_queue_size = 64
        daemon_threads = True
    threading.Thread(target=S((ip, 8099), H).serve_forever, daemon=True).start()
    for port in ("5201", "5202"):
        subprocess.Popen(["iperf3", "-s", "-B", ip, "-p", port], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    def cpu():
        v = list(map(int, open("/proc/stat").readline().split()[1:9]))
        return sum(v), v[3] + v[4]
    top, t0, last = 0, time.time(), cpu()
    while len(b.seen.get("end", ())) < 2 and time.time() - t0 < 1200:
        time.sleep(3)
        now = cpu()
        top = max(top, 100 * (1 - (now[1] - last[1]) / max(1, now[0] - last[0]))); last = now
    say(f"サーバー役のCPU使用率の最大（3秒平均）: {top:.0f}%")
    time.sleep(3)
    if len(b.seen.get("end", ())) < 2:
        sys.exit("作業役が最後まで終わらなかった")

def iperf(ip, port, *opt):
    p = subprocess.run(["iperf3", "-c", ip, "-p", port, "-t", "8", "-O", "1", "-J", *opt], capture_output=True, text=True, timeout=60)
    e = json.loads(p.stdout).get("end") or {}
    if "sum_received" not in e:
        return "失敗"
    return f"{e['sum_received']['bits_per_second'] / 1e6:,.0f} Mbps"

def blobs(ip, threads=8, each=200):
    lat, lock = [], threading.Lock()
    def w():
        c = http.client.HTTPConnection(ip, 8099, timeout=60)
        for _ in range(each):
            t = time.time(); c.request("GET", "/blob"); c.getresponse().read()
            with lock: lat.append(time.time() - t)
    t = time.time(); ts = [threading.Thread(target=w) for _ in range(threads)]
    [x.start() for x in ts]; [x.join() for x in ts]
    d = time.time() - t; lat.sort()
    return f"{len(lat) / d:,.0f}個/秒、1個の中央値 {1000 * lat[len(lat) // 2]:.1f}ミリ秒（{len(lat)}/{threads * each}個成功）"

def measure(who):
    other = [x for x in "abc" if x != who]
    seen, conn, p2p = {}, {}, {}
    t0 = time.time()
    while time.time() - t0 < 600:
        now, ps = time.time(), peers_now()
        for x, d in ps.items():
            seen.setdefault(x, now)
            if d["status"] == "Connected":
                conn.setdefault(x, (now, d["connectionType"]))
                if d["connectionType"] == "P2P":
                    p2p.setdefault(x, now)
        if len(p2p) == 2 or (len(conn) == 2 and now - max(c[0] for c in conn.values()) > 60):
            break
        time.sleep(0.5)
    if len(conn) < 2:
        sys.exit(f"10分待っても全員とはつながらなかった: 見えた {sorted(seen)}、つながった {sorted(conn)}")
    st = status(); ps = peers_now()
    say("WireGuardをカーネルで動かしている:", st.get("usesKernelInterface"))
    for x in other:
        d, up = ps[x], f"、直接の接続まで {p2p[x] - seen[x]:.1f}秒" if x in p2p else "、直接はつながらず"
        ice = d.get("iceCandidateType") or {}
        say(f"{who}-{x}: 最初の接続 {conn[x][0] - seen[x]:.1f}秒（{conn[x][1]}）{up}、いま {d['connectionType']}（{ice.get('local')}/{ice.get('remote')}）")
    my = st["netbirdIp"].split("/")[0]
    if who == "a":
        return serve(my)
    ip, port = ps["a"]["netbirdIp"].split("/")[0], {"b": "5201", "c": "5202"}[who]
    def sync(phase):
        for _ in range(60):
            try:
                c = http.client.HTTPConnection(ip, 8099, timeout=620)
                c.request("GET", f"/{phase}/{who}")
                if c.getresponse().read() == b"ok": return
                sys.exit("もう1台の作業役を待ちきれなかった")
            except OSError:
                time.sleep(5)
        sys.exit("サーバー役に届かない")
    sync("start")
    def ping(label):
        r = subprocess.run(["ping", "-c", "40", "-i", "0.2", ip], capture_output=True, text=True).stdout
        m = re.search(r"([\d.]+)% packet loss", r); v = re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)", r)
        say(f"往復の遅れ（{label}）: 最小/平均/最大 {'/'.join(v.groups()) if v else '不明'} ミリ秒、損失 {m[1] if m else '不明'}%")
    ping("他の通信なし")
    for turn in "bc":
        sync("alone-" + turn)
        if turn == who:
            say("1台だけ 作業役→サーバー 1本:", iperf(ip, port), " 8本:", iperf(ip, port, "-P", "8"))
            say("1台だけ サーバー→作業役 1本:", iperf(ip, port, "-R"), " 8本:", iperf(ip, port, "-R", "-P", "8"))
            say("1台だけ 90KBの取得、8並列:", blobs(ip))
    sync("up");   say("2台同時 作業役→サーバー 8本:", iperf(ip, port, "-P", "8"))
    sync("down"); say("2台同時 サーバー→作業役 8本:", iperf(ip, port, "-R", "-P", "8"))
    sync("both")
    if who == "b": say("逆向き同時 bが送る 8本:", iperf(ip, port, "-P", "8"))
    else:          say("逆向き同時 cが受ける 8本:", iperf(ip, port, "-R", "-P", "8"))
    sync("blob"); say("2台同時 90KBの取得、8並列:", blobs(ip))
    d = peers_now().get("a", {})
    say("終わったときのつながり方:", d.get("connectionType"))
    sync("end")

def cleanup():
    mine = lambda x: x["name"] == TAG or x["name"].startswith(TAG + "-")
    n = {}
    for path in ("/peers", "/setup-keys", "/policies", "/groups"):
        for x in [x for x in api("GET", path) if mine(x)]:
            api("DELETE", f"{path}/{x['id']}")
            n[path] = n.get(path, 0) + 1
    left = sum(1 for path in ("/peers", "/setup-keys", "/policies", "/groups") for x in api("GET", path) if mine(x))
    say(f"消した数: 機器 {n.get('/peers', 0)}、鍵 {n.get('/setup-keys', 0)}、通信規則 {n.get('/policies', 0)}、グループ {n.get('/groups', 0)}")
    say(f"残っている数: {left}")
    if left: sys.exit(1)

{"check": check, "setup": setup, "cleanup": cleanup, "join": lambda: join(sys.argv[2]), "measure": lambda: measure(sys.argv[2])}[sys.argv[1]]()
