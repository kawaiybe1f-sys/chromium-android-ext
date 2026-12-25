"""NetBirdでランナー同士をつなぎ、つながり方と速さを測る。コンパイルはしない。

  nettest.py check     参加用の鍵が登録されているかだけを見る（つながない）
  nettest.py join X    X（a, b, c）として参加する。テスト以外の機器が見えたら、すぐに抜けて中止する
  nettest.py measure X 測る
  nettest.py leave     NetBirdから自分を登録ごと消す

使うのは、短い期限の参加用の鍵 NETBIRD_SETUP_KEY だけ。アカウントを操作できるAPIの鍵は使わない。
ログは公開されるので、機器の名前、番号、件数、アドレスは出さない。
"""
import http.client, http.server, json, os, re, subprocess, sys, threading, time

TAG = f"cr-nettest-{os.environ['GITHUB_RUN_ID']}"

def say(*a):
    print(*a, flush=True)

def check():
    if not os.environ.get("NB_SETUP_KEY", "").strip():
        sys.exit("参加用の鍵 NETBIRD_SETUP_KEY が空。このリポジトリのActions用の場所に登録されていない")
    say("参加用の鍵: 空ではない")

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

def outsiders():
    """このテストの物ではない機器が見えるか。名前や数は返さない"""
    det = (status().get("peers") or {}).get("details") or []
    return any(not d["fqdn"].startswith("cr-nettest-") for d in det)

def leave():
    if not status().get("netbirdIp"):
        return say("NetBirdには参加していない")
    p = subprocess.run(["sudo", "netbird", "deregister"], capture_output=True, timeout=60)
    subprocess.run(["sudo", "netbird", "service", "stop"], capture_output=True, timeout=60)
    say("NetBirdからの登録の削除:", "できた" if p.returncode == 0 else "できなかった（切断後10分ほどで自動で消える設定の鍵なら消える）")

def join(who):
    check()
    t = time.time()
    p = subprocess.run(["sudo", "--preserve-env=NB_SETUP_KEY", "netbird", "up", "--hostname", f"{TAG}-{who}",
                        "--disable-dns", "--disable-client-routes", "--disable-server-routes", "--block-lan-access"],
                       capture_output=True, text=True, timeout=180)
    if p.returncode:
        # 出力には番号やアドレスが混ざりうるので、エラーの種類だけを出す
        sys.exit("参加に失敗: " + (re.findall(r"code = \w+", p.stdout + p.stderr) or ["理由は不明"])[0])
    say(f"参加にかかった時間: {time.time() - t:.1f}秒")
    for _ in range(10):
        if outsiders():
            leave()
            sys.exit("中止: テスト以外の機器が見えたので、すぐに抜けた")
        time.sleep(1)
    say("テスト以外の機器: 見えない")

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
    seen, conn, p2p, pings = {}, {}, {}, []
    t0 = time.time()
    while time.time() - t0 < 240:
        now, ps = time.time(), peers_now()
        for x, d in ps.items():
            if x not in seen:
                seen[x] = now
                # 使うときまでつながない方式（lazy connection）でも始まるように、pingを送り続ける
                pings.append(subprocess.Popen(["ping", "-i", "1", d["netbirdIp"].split("/")[0]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            if d["status"] == "Connected":
                conn.setdefault(x, (now, d["connectionType"]))
                if d["connectionType"] == "P2P":
                    p2p.setdefault(x, now)
        if len(p2p) == 2 or (len(conn) == 2 and now - max(c[0] for c in conn.values()) > 60):
            break
        time.sleep(0.5)
    [x.kill() for x in pings]
    if len(conn) < 2:
        st, ps = status(), peers_now()
        say("相手の状態:", {x: d["status"] for x, d in ps.items()}, "管理サーバー:", (st.get("management") or {}).get("connected"),
            "仲介（signal）:", (st.get("signal") or {}).get("connected"),
            "中継（relay）:", f"{(st.get('relays') or {}).get('available')}/{(st.get('relays') or {}).get('total')}")
        sys.exit(f"4分待っても全員とはつながらなかった: 見えた {sorted(seen)}、つながった {sorted(conn)}")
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

{"check": check, "leave": leave, "join": lambda: join(sys.argv[2]), "measure": lambda: measure(sys.argv[2])}[sys.argv[1]]()
