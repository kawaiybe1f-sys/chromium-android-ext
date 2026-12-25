"""ランナーのクラウドと地域、NATの動き、NetBirdでの全組み合わせのつながり方を測る。

  nattest.py nat X    NetBirdに参加する前に、STUNでNATの動きを調べる
  nattest.py mesh X   参加したあと、ほかの全員とのつながり方を3回測る

ログは公開されるので、IPアドレスとポート番号は出さない。結果は「RESULT 」で始まる行にJSONで出す。
STUNで送るのは、標準のBinding Requestだけ。
"""
import json, os, re, secrets, socket, statistics, struct, subprocess, sys, time, urllib.request

ALL = "abcdef"
TAG = f"cr-nettest-{os.environ.get('GITHUB_RUN_ID', '0')}"
STUN = [("stun.l.google.com", 19302), ("stun.cloudflare.com", 3478), ("stun1.l.google.com", 19302)]
RFC5780 = ("stunserver2025.stunprotocol.org", 3478)     # 送信元を変えた返信に対応するサーバー

def result(kind, **kw):
    print("RESULT " + json.dumps({"kind": kind, **kw}, ensure_ascii=False), flush=True)

# --- クラウドと地域 ---
def get(url, headers, method="GET"):
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return op.open(urllib.request.Request(url, headers=headers, method=method), timeout=3).read().decode()

def cloud():
    try:
        vendor = open("/sys/class/dmi/id/sys_vendor").read().strip()
    except OSError:
        vendor = "不明"
    region = size = "不明"
    try:
        c = json.loads(get("http://169.254.169.254/metadata/instance?api-version=2021-02-01", {"Metadata": "true"}))["compute"]
        region, size = c["location"], c["vmSize"]
    except Exception:
        try:
            t = get("http://169.254.169.254/latest/api/token", {"X-aws-ec2-metadata-token-ttl-seconds": "60"}, "PUT")
            region = get("http://169.254.169.254/latest/meta-data/placement/region", {"X-aws-ec2-metadata-token": t})
        except Exception:
            pass
    cpu = re.search(r"model name\s*: (.*)", open("/proc/cpuinfo").read())
    return {"vendor": vendor, "region": region, "size": size, "cpu": cpu[1] if cpu else "不明"}

# --- STUN（RFC 8489 / RFC 5780） ---
MAGIC = 0x2112A442
def request(sock, dest, change=0, tries=3):
    """(見えたアドレス, もう1つのアドレス) を返す。返事がなければ None"""
    tx = secrets.token_bytes(12)
    attr = struct.pack("!HHI", 3, 4, change) if change else b""
    for _ in range(tries):
        sock.sendto(struct.pack("!HHI", 1, len(attr), MAGIC) + tx + attr, dest)
        end = time.time() + 1.0
        while (left := end - time.time()) > 0:
            sock.settimeout(left)
            try:
                d, _ = sock.recvfrom(2048)
            except OSError:
                break
            if len(d) < 20 or d[:2] != b"\x01\x01" or d[8:20] != tx:
                continue
            a, i = {}, 20
            while i + 4 <= len(d):
                t, n = struct.unpack("!HH", d[i:i + 4]); v = d[i + 4:i + 4 + n]; i += 4 + (n + 3) // 4 * 4
                if len(v) >= 8 and v[1] == 1:
                    port, ip = struct.unpack("!HI", v[2:8])
                    if t == 0x20:
                        port, ip = port ^ (MAGIC >> 16), ip ^ MAGIC
                    a[t] = (socket.inet_ntoa(struct.pack("!I", ip)), port)
            return a.get(0x20) or a.get(1), a.get(0x802C) or a.get(5)

def nat(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("0.0.0.0", port)); mine = s.getsockname()[1]
    seen, out = {}, {}
    def resolve(h):
        try:
            return socket.getaddrinfo(h[0], h[1], socket.AF_INET, socket.SOCK_DGRAM)[0][4]
        except OSError:
            return None
    main = resolve(RFC5780)
    r = request(s, main) if main else None
    out["filter"] = "判定できず"
    if r and r[0]:
        seen["stunprotocol"] = r[0]
        if r[1]:
            # まだ何も送っていない相手からの返事が届くか。フィルターの種類が分かる
            if request(s, main, 6): out["filter"] = "だれからでも届く"
            elif request(s, main, 2): out["filter"] = "送った相手のアドレスからだけ届く"
            else: out["filter"] = "送った相手のアドレスとポートからだけ届く"
            for name, d in (("alt-ip", (r[1][0], main[1])), ("alt-ip-port", r[1])):
                q = request(s, d)
                if q and q[0]: seen[name] = q[0]
    for h in STUN:
        d = resolve(h); q = request(s, d) if d else None
        if q and q[0]: seen[h[0]] = q[0]
    s.close()
    out["answered"] = list(seen)
    if seen:
        out["udp"] = True
        out["same_mapping"] = len({p for p in seen.values()}) == 1 if len(seen) > 1 else None
        out["same_public_ip"] = len({ip for ip, _ in seen.values()}) == 1
        out["port_kept"] = all(p == mine for _, p in seen.values())
    else:
        out["udp"] = False
    return out

# --- NetBird ---
def status():
    p = subprocess.run(["sudo", "netbird", "status", "--json"], capture_output=True, text=True)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {}

def peers():
    out = {}
    for d in (status().get("peers") or {}).get("details") or []:
        m = re.match(re.escape(TAG) + r"-([a-f])\b", d["fqdn"])
        if m: out[m[1]] = d
    return out

def watch(who, label, until):
    """untilの時刻まで見て、相手ごとの状態をまとめる"""
    seen, conn, p2p, pings, last = {}, {}, {}, [], {}
    while time.time() < until:
        now = time.time()
        for x, d in peers().items():
            last[x] = d
            if x not in seen:
                seen[x] = now
                pings.append(subprocess.Popen(["ping", "-i", "1", d["netbirdIp"].split("/")[0]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            if d["status"] == "Connected":
                conn.setdefault(x, now)
                if d["connectionType"] == "P2P": p2p.setdefault(x, now)
        time.sleep(0.5)
    for p in pings: p.kill(); p.wait()
    r = {}
    for x, d in sorted(last.items()):
        ice = d.get("iceCandidateType") or {}
        r[x] = {"type": d["connectionType"] if d["status"] == "Connected" else d["status"], "ice": f"{ice.get('local')}/{ice.get('remote')}",
                "conn_s": round(conn[x] - seen[x], 1) if x in conn else None, "p2p_s": round(p2p[x] - seen[x], 1) if x in p2p else None}
    result("round", who=who, label=label, peers=r)
    return last

def mesh(who):
    # 全員が見えた時刻を合図にして、そのあとは時計で足並みをそろえる
    t = time.time()
    while len(peers()) < len(ALL) - 1:
        if time.time() - t > 420:
            result("missing", who=who, seen=sorted(peers())); break
        time.sleep(0.5)
    t0 = time.time()
    last = watch(who, "1: 既定のポート", t0 + 75)
    lat = {}
    for x, d in sorted(last.items()):
        o = subprocess.run(["ping", "-c", "10", "-i", "0.2", "-q", d["netbirdIp"].split("/")[0]], capture_output=True, text=True).stdout
        m = re.search(r"= [\d.]+/([\d.]+)/", o)
        lat[x] = float(m[1]) if m else None
    result("latency", who=who, ms=lat)
    # 速さは3組だけ、短く測る（中継に負荷をかけないため）
    pair = {"a": "b", "c": "d", "e": "f"}
    srv = subprocess.Popen(["iperf3", "-s", "-p", "5201"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(max(0, t0 + 110 - time.time()))
    if pair.get(who) in last:
        ip, mbps = last[pair[who]]["netbirdIp"].split("/")[0], {}
        for name, opt in (("send", []), ("receive", ["-R"])):
            try:
                p = subprocess.run(["iperf3", "-c", ip, "-p", "5201", "-t", "4", "-P", "4", "-J", *opt], capture_output=True, text=True, timeout=30)
                mbps[name] = round(json.loads(p.stdout)["end"]["sum_received"]["bits_per_second"] / 1e6)
            except Exception:
                mbps[name] = None
        result("speed", who=who, peer=pair[who], mbps=mbps)
    time.sleep(max(0, t0 + 135 - time.time())); srv.kill()
    for start, label, opt in ((140, "2: 同じポートでつなぎ直し", []), (240, "3: 別のポートでつなぎ直し", ["--wireguard-port", str(41000 + ALL.index(who) * 37)])):
        time.sleep(max(0, t0 + start - time.time()))
        subprocess.run(["sudo", "netbird", "down"], capture_output=True, timeout=60)
        time.sleep(max(0, t0 + start + 15 - time.time()))
        p = subprocess.run(["sudo", "netbird", "up", *opt], capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        if p.returncode: result("reconnect_failed", who=who, label=label)
        watch(who, label, t0 + start + 90)

if __name__ == "__main__":
    who = sys.argv[2]
    if sys.argv[1] == "nat":
        result("runner", who=who, **cloud())
        result("nat", who=who, port="NetBirdと同じポート", **nat(51820))
        result("nat", who=who, port="任意のポート", **nat(0))
    else:
        mesh(who)
