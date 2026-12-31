#!/usr/bin/env python3
"""起動済みの仮想スマホ（Android 7.1）で、SurfaceTexture経由の動画を確かめる。
  video_emu.py <APK> <ABI> <Chromiumのソース> <結果の置き場>
仮想スマホの動画回路はソフトウェア（OMX.google.*）なので、AllowMediaCodecSoftwareDecoder で使わせる。
同じ場面を、MediaCodec（on、low）とChromium自身のデコーダー（off）で出し、色の違いを比べる。
"""
import http.server, json, os, re, subprocess, sys, threading, time, urllib.parse
apk, abi, src, out = sys.argv[1:5]; os.makedirs(out, exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__)); PKG = 'org.chromium.chrome'; PORT = 8123
FILES = ['bear-1280x720.webm', 'bear-1280x720.mp4', 'buck-1280x720-vp9.webm', 'butterfly-853x480.webm', 'bear_rotate_90.mp4']
MC = 'AllowMediaCodecSoftwareDecoder'
MODES = {'on': f'--enable-features={MC}', 'low': f'--enable-features={MC} --in-process-gpu --enable-low-end-device-mode', 'off': '--disable-features=MediaCodecVideoOnSurfaceTexture'}
state = {}; done = threading.Event()

def adb(*a, timeout=90, raw=False):
    try: r = subprocess.run(['adb', *a], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired: return b'' if raw else 'timeout'
    return r.stdout if raw else (r.stdout + r.stderr).decode(errors='replace').strip()

class H(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def send(self, code, body=b'', ctype='text/plain', extra=()):
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
        for k, v in extra: self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        p = urllib.parse.urlparse(self.path).path
        if p == '/': return self.send(200, open(os.path.join(HERE, '../tests/video-surfacetexture.html'), 'rb').read(), 'text/html')
        n = p.removeprefix('/media/')
        if n not in FILES: return self.send(404)
        d = open(os.path.join(src, 'media/test/data', n), 'rb').read(); t = 'video/webm' if n.endswith('webm') else 'video/mp4'
        m = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
        if not m: return self.send(200, d, t, [('Accept-Ranges', 'bytes')])
        a, b = int(m[1]), min(int(m[2] or len(d) - 1), len(d) - 1); self.send(206, d[a:b + 1], t, [('Accept-Ranges', 'bytes'), ('Content-Range', f'bytes {a}-{b}/{len(d)}')])
    def do_POST(self):
        u = urllib.parse.urlparse(self.path); b = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if u.path == '/shot':
            state['r'].append(b); open(os.path.join(out, f"{state['mode']}-{b['name']}.png"), 'wb').write(adb('exec-out', 'screencap', '-p', raw=True))
        self.send(200)
        if u.path == '/done': state['done'] = b; done.set()

srv = http.server.ThreadingHTTPServer(('127.0.0.1', PORT), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
print(adb('push', apk, '/data/local/tmp/chrome.apk', timeout=400).splitlines()[-1]); print(adb('shell', 'pm', 'install', '-r', '-d', '-g', '--abi', abi, '/data/local/tmp/chrome.apk', timeout=900))
adb('root'); adb('wait-for-device'); print(adb('reverse', f'tcp:{PORT}', f'tcp:{PORT}'))
res = {}
for mode, flags in MODES.items():
    adb('shell', 'am', 'force-stop', PKG); adb('shell', f"echo '_ --disable-fre --no-first-run --autoplay-policy=no-user-gesture-required {flags}' > /data/local/tmp/chrome-command-line"); adb('logcat', '-c')
    state.clear(); state.update(mode=mode, r=[]); done.clear()
    adb('shell', f"am start -W -n {PKG}/com.google.android.apps.chrome.Main -a android.intent.action.VIEW -d 'http://localhost:{PORT}/?files={','.join(FILES)}&mode={mode}'")
    ok = done.wait(420); log = adb('logcat', '-d', timeout=60); open(os.path.join(out, f'{mode}-logcat.txt'), 'w').write(log); res[mode] = state['r']
    open(os.path.join(out, f'{mode}.json'), 'w').write(json.dumps(state['r'])); open(os.path.join(out, f'{mode}-end.png'), 'wb').write(adb('exec-out', 'screencap', '-p', raw=True))
    print(f"\n== {mode}: {'最後まで' if ok else '時間切れ'} {state.get('done')}")
    for r in state['r']: print('  ', r['name'], r.get('size'), r.get('play'), 'エラー ' + r['error'] if 'error' in r else f"場面{len(r['frames'])}")
    pat = r'FATAL|Fatal signal|NoSuchMethod|NoClassDef|VerifyError|create MediaCodec|MediaCodecBridge|cr_SurfaceTexture|updateTexImage|Wrong matrix|SurfaceTexture\W.*(error|abandon)|OMX\.[a-z]+\.[a-z0-9.]+decoder'
    seen = {}
    for l in log.splitlines():
        if re.search(pat, l): k = re.sub(r'^\S+ \S+ +\d+ +\d+ ', '', l)[:220]; seen[k] = seen.get(k, 0) + 1
    for k, n in list(seen.items())[:40]: print(f'   log x{n}: {k}')

def diff(a, b):
    p = [abs(x - y) for i, (x, y) in enumerate(zip(a, b)) if i % 4 != 3]; return round(sum(p) / len(p), 2), max(p)
bad = 0; print('\n== 色の違い（平均、最大。0〜255）')
base = {r['name']: r for r in res.get('off', []) if 'error' not in r}
for mode in ('on', 'low'):
    for r in res.get(mode, []):
        if 'error' in r: bad += 1; continue
        b = base.get(r['name'])
        for i, f in enumerate(r['frames']):
            px = f['c2d']; line = f"{mode} {r['name']} t={f['t']} 出た時刻={f['shown']} 色の幅={max(px[::4]) - min(px[::4])}"
            if b and i < len(b['frames']): d = diff(px, b['frames'][i]['c2d']); line += f" 2D {d}"; bad += d[0] > 6
            if f['gl'] and f['gl']['err'] == 0: d = diff(f['gl']['d'], px); line += f" WebGLと2D {d}"; bad += d[0] > 6
            print('  ', line)
missing = [m for m in MODES if len(res.get(m, [])) != len(FILES)]; print('そろわなかったモード:', missing or 'なし', ' 外れた場面:', bad)
sys.exit(1 if bad or missing else 0)
