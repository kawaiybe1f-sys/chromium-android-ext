#!/usr/bin/env python3
# 仮想のスマホに入れたAPKを、adbと開発者ツールの口から操作し、拡張機能の動きを確かめる。
#   ext_emu.py <結果の置き場> [試す項目...]
# 確かめるページは、このスクリプトが出す。ページの結果と、サーバーに届いた通信の両方を見る。
import json, os, re, subprocess, sys, threading, time, traceback, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import websocket

P, MAIN = 'org.chromium.chrome', 'com.google.android.apps.chrome.Main'
UBO = 'fkgkibajhfbepljeaefdnfnegdcjomkh'
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
PORT, BASE = 8000, 'http://localhost:8000'
FILTERS = 'localhost##+js(set, __ubt, true)\n/ubtblocked.js\nlocalhost##.ubtad\n'
requests, reports, results, times = [], {}, [], {}

PAGE = '''<!DOCTYPE html><meta charset="utf-8"><title>%(name)s</title>
<script>window.early = window.__ubt === true;</script>
<script src="/ubtblocked.js?%(name)s"></script>
<meta name="viewport" content="width=device-width">
<h1>%(name)s</h1><div class="ubtad">AD</div><iframe srcdoc="<script>parent.inner = window.__ubt === true</script>"></iframe>
<script>setTimeout(() => fetch('/report?name=%(name)s&early=' + early + '&late=' + (window.__ubt === true) +
  '&inner=' + window.inner + '&net=' + (window.blockedRan !== true) +
  '&cosmetic=' + (getComputedStyle(document.querySelector('.ubtad')).display === 'none')), 2500)</script>'''

# 入れた直後の最初のページ。まだ自分のフィルターを入れられないので、uBlockが最初から持つEasyListの規則に合うURLを使う。
FIRST = '''<!DOCTYPE html><meta charset="utf-8"><title>%(name)s</title><script src="/pogoadkit.js?%(name)s"></script>
<script>setTimeout(() => fetch('/report?name=%(name)s&net=' + (window.blockedRan !== true)), 2500)</script>'''

# 動画の上に透明な要素を重ね、長押しが途中で切られないかを見る。
VIDEO = '''<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<style>body{margin:0}#a,#b{position:relative;height:250px}video{width:100%%;height:250px;background:#246}
#over{position:absolute;inset:0;user-select:none}</style>
<div id="a"><video id="v1" muted autoplay playsinline></video><div id="over"></div></div>
<div id="b"><video id="v2" muted autoplay playsinline></video></div>
<canvas id="c" width="64" height="64" hidden></canvas>
<script>const x = c.getContext('2d'); let n = 0; setInterval(() => { x.fillStyle = n++ %% 2 ? '#c33' : '#3c3'; x.fillRect(0, 0, 64, 64); }, 100);
v1.srcObject = c.captureStream(); v2.srcObject = c.captureStream(); window.seen = [];
for (const t of ['pointerdown', 'pointercancel', 'pointerup', 'contextmenu'])
  addEventListener(t, e => seen.push(t + ':' + (e.target.id || e.target.tagName)), true);</script>'''

# 画像、動画、音声、フォントを、いろいろな書き方で読み込む。届いた通信はサーバー側で数える。
HEAVY = '''<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>%(k)s</title>
<link rel="preload" as="image" href="/m/preload.png?%(k)s"><link rel="preload" as="font" href="/m/preload.woff2?%(k)s" crossorigin>
<style>@font-face{font-family:f;src:url(/m/font.woff2?%(k)s)}p{font-family:f,serif}#b{height:20px;background:url(/m/css.png?%(k)s)}</style>
<p id="text">文字 text</p><div id="b"></div><img src="/m/img.png?%(k)s"><picture><source srcset="/m/picture.webp?%(k)s"><img src="/m/fallback.png?%(k)s"></picture>
<svg width="20" height="20"><image href="/m/svg.png?%(k)s" width="20" height="20"/></svg><input type="image" src="/m/input.png?%(k)s">
<video src="/m/video.mp4?%(k)s" poster="/m/poster.png?%(k)s" preload="auto"></video><audio src="/m/audio.mp3?%(k)s" preload="auto"></audio>
<iframe srcdoc='<img src="/m/srcdoc.png?%(k)s">'></iframe><iframe sandbox="allow-scripts" srcdoc='<img src="/m/sandbox.png?%(k)s">'></iframe>
<script>new Image().src = '/m/script.png?%(k)s';
const v = document.createElement('video'), m = new MediaSource(); v.src = URL.createObjectURL(m); document.body.append(v);
m.addEventListener('sourceopen', () => fetch('/m/mse.webm?%(k)s'));
fetch('/m/other.json?%(k)s'); setTimeout(() => fetch('/report?name=heavy-%(k)s&width=' + document.getElementById('text').offsetHeight), 6000);</script>'''
# H.264とAACの動画を、判定と、実際の再生の両方で見る。絵が動いた回数と、音の復号で出た量も数える。
CODECS = '''<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><video id="v" src="/real.mp4" muted playsinline style="width:100%"></video>
<script>const T = {h264: 'video/mp4; codecs="avc1.42E01E"', h264high: 'video/mp4; codecs="avc1.640028"', aac: 'audio/mp4; codecs="mp4a.40.2"', both: 'video/mp4; codecs="avc1.64001F, mp4a.40.2"', vp9: 'video/webm; codecs="vp9"', opus: 'audio/webm; codecs="opus"'};
window.judge = () => Object.fromEntries(Object.entries(T).map(([k, t]) => [k, [v.canPlayType(t), MediaSource.isTypeSupported(t)]]));
window.run = async () => { let error; try { await v.play(); } catch (e) { error = String(e); } await new Promise(r => setTimeout(r, 5000));
  const c = new OffscreenCanvas(8, 8).getContext('2d'); let px = null; try { c.drawImage(v, 0, 0, 8, 8); px = Array.from(c.getImageData(4, 4, 1, 1).data); } catch (e) {}
  return {error, code: v.error && v.error.message, time: v.currentTime, size: [v.videoWidth, v.videoHeight], frames: v.getVideoPlaybackQuality().totalVideoFrames, video: v.webkitVideoDecodedByteCount, audio: v.webkitAudioDecodedByteCount, px}; };
window.mse = async () => { const m = new MediaSource(), w = document.createElement('video'); w.muted = true; w.src = URL.createObjectURL(m); document.body.append(w);
  await new Promise(r => m.addEventListener('sourceopen', r)); let error; try { const b = m.addSourceBuffer(T.both); b.appendBuffer(await (await fetch('/real.mp4')).arrayBuffer());
  await new Promise((r, x) => { b.addEventListener('updateend', r); b.addEventListener('error', () => x('error')); }); await w.play(); await new Promise(r => setTimeout(r, 3000)); } catch (e) { error = String(e); }
  return {error, time: w.currentTime, frames: w.getVideoPlaybackQuality().totalVideoFrames, video: w.webkitVideoDecodedByteCount, audio: w.webkitAudioDecodedByteCount}; };
</script>'''
PNG = bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010806000000'
                    '1f15c4890000000d49444154789c63606060f80f00010401005fe5c34b0000000049454e44ae426082')


class Server(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query))
        requests.append(self.path); times.setdefault(self.path, time.time()); kind, body = 'text/html; charset=utf-8', ''
        if u.path == '/t.html': body = PAGE % {'name': q.get('name', 'x')}
        elif u.path == '/first.html': body = FIRST % {'name': q.get('name', 'x')}
        elif u.path == '/video.html': body = VIDEO % ()
        elif u.path == '/heavy.html': body = HEAVY % {'k': q.get('k', 'x')}
        elif u.path.startswith('/m/'): kind = {'png': 'image/png', 'webp': 'image/webp', 'mp4': 'video/mp4', 'mp3': 'audio/mpeg', 'woff2': 'font/woff2',
                                               'json': 'application/json', 'webm': 'video/webm'}[u.path.rsplit('.', 1)[1]]; body = PNG
        elif u.path == '/codecs.html': body = CODECS
        elif u.path == '/codec-check.html': body = open(os.environ['CHECK'], 'rb').read()
        elif u.path == '/edit.html': body = '<!DOCTYPE html><meta name="viewport" content="width=device-width"><textarea id="t" style="width:90%;height:200px;font-size:20px">hello</textarea>'
        elif u.path == '/real.webm': kind, body = 'video/webm', open(os.environ['MP4'].replace('.mp4', '.webm'), 'rb').read()
        elif u.path == '/real.base.mp4': kind, body = 'video/mp4', open(os.environ['MP4'].replace('.mp4', '.base.mp4'), 'rb').read()
        elif u.path == '/real.mp4': kind, body = 'video/mp4', open(os.environ['MP4'], 'rb').read()
        elif u.path.startswith('/sample/') and os.environ.get('SAMPLES'): kind, body = 'video/mp4', open(os.path.join(os.environ['SAMPLES'], os.path.basename(u.path)), 'rb').read()
        elif u.path in ('/ubtblocked.js', '/pogoadkit.js'): kind, body = 'text/javascript', 'window.blockedRan = true;'
        elif u.path == '/report': reports.setdefault(q.pop('name'), []).append(q)
        self.send_response(200); self.send_header('Content-Type', kind); self.send_header('Cache-Control', 'no-store')
        self.end_headers(); self.wfile.write(body if isinstance(body, bytes) else body.encode())

    def log_message(self, *a): pass


def adb(*a, timeout=60):
    try: return subprocess.run(['adb', *a], capture_output=True, text=True, timeout=timeout).stdout.strip()
    except subprocess.TimeoutExpired: return ''


def sh(cmd, **k): return adb('shell', cmd, **k)
def pid(): return sh(f'pidof {P}').split(' ')[0]


def crashes():
    """このアプリが落ちた回数。"""
    return len(re.findall(rf'(?:Process: {re.escape(P)}\b|>>> {re.escape(P)}\S* <<<)', adb('logcat', '-d', '-b', 'crash')))


def shot(name):
    with open(f'{OUT}/{name}.png', 'wb') as f:
        subprocess.run(['adb', 'exec-out', 'screencap', '-p'], stdout=f, timeout=60)


def check(name, ok, detail=''):
    results.append((name, bool(ok), str(detail)))
    print(('合格' if ok else '不合格'), name, detail, flush=True)


def wait(f, sec, step=1):
    end = time.time() + sec
    while time.time() < end:
        try:
            r = f()
            if r: return r
        except Exception as e: last = e
        time.sleep(step)
    return None


class Dev:
    """ブラウザー全体の口。対象ごとにセッションを開いて使う。"""
    def __init__(self):
        v = json.load(urllib.request.urlopen('http://127.0.0.1:9222/json/version', timeout=10))
        self.ws = websocket.create_connection(v['webSocketDebuggerUrl'], timeout=60, suppress_origin=True); self.n = 0
        print('版:', v.get('Browser'), flush=True)

    def call(self, method, params=None, session=None):
        self.n += 1; m = {'id': self.n, 'method': method, 'params': params or {}}
        if session: m['sessionId'] = session
        self.ws.send(json.dumps(m))
        while True:
            r = json.loads(self.ws.recv())
            if r.get('id') == self.n:
                if 'error' in r: raise RuntimeError(f"{method}: {r['error']}")
                return r['result']

    def targets(self): return self.call('Target.getTargets', {'filter': [{}]})['targetInfos']

    def eval(self, target, js):
        s = self.call('Target.attachToTarget', {'targetId': target, 'flatten': True})['sessionId']
        try:
            r = self.call('Runtime.evaluate', {'expression': js, 'awaitPromise': True, 'returnByValue': True, 'userGesture': True}, s)
            if 'exceptionDetails' in r: raise RuntimeError(json.dumps(r['exceptionDetails'], ensure_ascii=False)[:600])
            return r['result'].get('value')
        finally:
            try: self.call('Target.detachFromTarget', {'sessionId': s})
            except Exception: pass

    def navigate(self, target, url):
        s = self.call('Target.attachToTarget', {'targetId': target, 'flatten': True})['sessionId']
        self.call('Page.navigate', {'url': url}, s); self.call('Target.detachFromTarget', {'sessionId': s})


def view(url): sh(f"am start -W -n {P}/{MAIN} -a android.intent.action.VIEW -d '{url}'")


def connect():
    adb('forward', 'tcp:9222', 'localabstract:chrome_devtools_remote')
    d = wait(Dev, 60)
    if not d: raise RuntimeError('開発者ツールの口につながらない')
    return d


def page(name, sec=45, n=1):
    return (wait(lambda: len(reports.get(name, [])) >= n and reports[name][-1], sec))


def good(r): return bool(r) and all(r[k] == 'true' for k in ('early', 'net', 'cosmetic'))


def dashboard(d):
    """uBlockのページを1つ開いて、その対象を返す。"""
    for i in range(6):      # 入れた直後は、同梱のuBlockの組み込みがまだ済んでいないことがある
        t = d.call('Target.createTarget', {'url': f'chrome-extension://{UBO}/dashboard.html#about.html'})['targetId']
        if wait(lambda: d.eval(t, "typeof vAPI === 'object' && !!vAPI.messaging"), 15): return t
        print(f'  uBlockのページがまだ開かない（{i + 1}回目）', [x['url'][:70] for x in d.targets() if x['type'] != 'tab'], flush=True)
        if any(x['targetId'] == t for x in d.targets()): d.call('Target.closeTarget', {'targetId': t})
        time.sleep(3)
    raise RuntimeError('uBlockのページが開かない')


def ready(d, t):
    return wait(lambda: d.eval(t, "vAPI.messaging.send('dashboard', {what: 'readyToFilter'})"), 180, 2)


def dump(d, label):
    ts = d.targets()
    print(f'--- 対象の一覧（{label}）', flush=True)
    for t in ts: print('  ', t['type'], t.get('browserContextId', '')[:6], t['url'][:90], flush=True)
    return ts


def test_setup(d):
    time.sleep(15)      # 入れた直後、uBlockは1回だけ自分を読み直し、開いていたページを閉じる
    t = dashboard(d); ok = ready(d, t)
    if not ok: t = dashboard(d); ok = ready(d, t)
    check('uBlockが同梱されて動く', ok)
    print('設定:', d.eval(t, "(async()=>{ await vAPI.messaging.send('dashboard', {what:'writeUserFilters', content:" + json.dumps(FILTERS) +
          ", enabled:true, trusted:true}); await vAPI.messaging.send('dashboard', {what:'reloadAllFilters'});"
          " return new Promise(r => chrome.extension.isAllowedIncognitoAccess(r)); })()"), '（シークレットの許可）', flush=True)
    time.sleep(5); d.call('Target.closeTarget', {'targetId': t})


def test_settle(d): time.sleep(240)      # 入れた後の数分は、uBlockがフィルターを取り直して読み直す。それが済むまで待つ


def test_ab(d):
    """入れた直後にフィルターを変え、最初に開くページを、前の版と新しい版で交互に比べる。同じ機械で比べないと、速さの差が混ざる。"""
    count = {}
    for i in range(4):
        for apk in ('FROM_APK', 'NEW_APK'):
            d = install(apk, True); test_setup(d); got = []
            for k in range(3):
                n = f'ab-{apk}-{i}-{k}'; t0 = time.time(); view(f'{BASE}/t.html?name={n}'); r = page(n) or {}; got.append(''.join('o' if r.get(x) == 'true' else 'x' for x in ('early', 'late', 'inner', 'net', 'cosmetic')))
            count.setdefault(apk, []).append(got); print(f'  比較 {apk} {i + 1}回目: {got}', flush=True)
    print('比較:', count, flush=True); [check(f'{a}: 最初のページ', all(g[0] == 'ooooo' for g in v), v) for a, v in count.items()]


def test_window2(d):
    """入れた直後の2分ほど、ページを続けて開き、抜けがいつ出るかを、前の版と新しい版で比べる。"""
    for i in range(3):
        for apk in ('FROM_APK', 'NEW_APK'):
            d = install(apk, True, 10); t0 = time.time(); test_setup(d); got = []
            for k in range(22):
                n = f'w2-{apk}-{i}-{k}'; at = time.time() - t0; view(f'{BASE}/t.html?name={n}'); r = page(n) or {}; got.append((round(at), ''.join('o' if r.get(x) == 'true' else 'x' for x in ('early', 'late', 'inner', 'net', 'cosmetic'))))
            print(f'  比較 {apk} {i + 1}回目: 抜け', [g for g in got if g[1] != 'ooooo'], f'全{len(got)}回、{got[0][0]}秒から{got[-1][0]}秒まで', flush=True)


def test_normal(d):
    k = len(reports)      # 何度も続けて試すとき、前の回の結果を読まないように、名前を変える
    for i in range(2):
        view(f'{BASE}/t.html?name=normal{k + i}'); r = page(f'normal{k + i}'); check(f'ふつうのタブ {i + 1}回目', good(r), r)


def incognito_tab(d, before):
    sh(f'am start -n {P}/org.chromium.chrome.browser.LauncherShortcutActivity -a chromium.shortcut.action.OPEN_NEW_INCOGNITO_TAB')
    known = {t['targetId'] for t in before}
    return wait(lambda: next((t for t in d.targets() if t['type'] == 'page' and t['targetId'] not in known), None), 40)


def test_incognito(d):
    before = dump(d, 'シークレットの前'); tab = incognito_tab(d, before)
    check('シークレットのタブが開く', tab, tab and tab['url'])
    if not tab: return
    # 最初の読み込みは、uBlockの起動を待てるかも見る。
    for i in range(4):
        n = f'incognito{i}'; d.navigate(tab['targetId'], f'{BASE}/t.html?name={n}'); r = page(n, 60); check(f'シークレットのタブ {i + 1}回目', good(r), r)
        if i == 0:
            shot('incognito'); ts = dump(d, 'シークレット')
            ctx = next((t.get('browserContextId') for t in ts if t['targetId'] == tab['targetId']), None)
            bg = next((t for t in ts if t['url'].startswith(f'chrome-extension://{UBO}/background') and t.get('browserContextId') == ctx), None)
            check('シークレットの裏のページがある', bg)
            if bg: print('裏のページから見たタブ:', wait(lambda: d.eval(bg['targetId'],
                         "new Promise(r => chrome.tabs.query({}, t => r(JSON.stringify(t.map(x => [x.id, x.incognito, x.url])))))"), 20), flush=True)
            time.sleep(8)
    x = ui()
    check('シークレットのツールバーに拡張機能のボタンがある', re.search(r'extensions_menu_button', x))
    m = re.search(r'extensions_menu_button"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x)
    if m:
        a, b, c, e = map(int, m.groups()); sh(f'input tap {(a + c) // 2} {(b + e) // 2}'); time.sleep(4); shot('incognito-menu')
        check('シークレットの拡張機能メニューにuBlockが出る', 'uBlock' in ui())
        sh('input keyevent BACK'); time.sleep(2)


def filters(d, text):
    """uBlockの設定画面で「変更を適用」を押したときと同じ順番で、マイフィルターを書き換える。"""
    ubo(d, f"await ask({{what: 'writeUserFilters', content: {json.dumps(text)}, enabled: true, trusted: true}}); await ask({{what: 'reloadAllFilters'}}); return 1;")


def marks(r): return ''.join('o' if (r or {}).get(k) == 'true' else 'x' for k in ('early', 'late', 'inner', 'net', 'cosmetic'))


def test_late(d):
    """シークレットのタブを開いたまま、ふつうのモードでマイフィルターを変えたとき、シークレットにも届くか。"""
    time.sleep(15); ubo(d, 'return 1;'); filters(d, ''); time.sleep(5)
    tab = incognito_tab(d, d.targets()); load = lambda n: (d.navigate(tab['targetId'], f'{BASE}/t.html?name={n}'), marks(page(n, 60)))[1]
    a = load('late-none'); check('フィルターを足す前は、どれも効かない（前提）', a == 'xxxxx', a); time.sleep(8)
    filters(d, FILTERS); t0 = time.time(); view(f'{BASE}/t.html?name=late-normal'); a = marks(page('late-normal')); check('足した直後の、ふつうのタブ', a == 'ooooo', a)
    got = []
    for i in range(5): got.append((round(time.time() - t0), load(f'late-inc{i}'))); time.sleep(4)
    print('  足した後のシークレット（秒、結果）:', got, flush=True); check('開いたままのシークレットにも、足したフィルターが届く', got[0][1] == 'ooooo' and all(g[1] == 'ooooo' for g in got), got)
    filters(d, ''); time.sleep(1); got = [load(f'late-gone{i}') for i in range(3)]; check('消したフィルターも、シークレットで消える', got[-1] == 'xxxxx', got)
    filters(d, FILTERS); time.sleep(2); ctx = next(t.get('browserContextId') for t in d.targets() if t['targetId'] == tab['targetId'])
    for t in d.targets():
        if t['type'] == 'page' and t.get('browserContextId') == ctx: d.call('Target.closeTarget', {'targetId': t['targetId']})
    wait(lambda: not [t for t in d.targets() if t.get('browserContextId') == ctx], 20)
    tab = incognito_tab(d, d.targets()); a = load('late-again'); check('シークレットを全部閉じて開き直すと届く', a == 'ooooo', a)
    sh(f'am force-stop {P}'); time.sleep(2); view('about:blank'); time.sleep(15); adb('forward', '--remove-all'); d2 = connect(); d.__dict__.update(d2.__dict__)
    tab = incognito_tab(d, d.targets()); a = load('late-restart'); check('アプリを終わらせて開き直すと届く', a == 'ooooo', a)


def test_reopen(d):
    """シークレットのタブを全部閉じ、開き直しても、落ちずに効くか。"""
    for i in range(3):
        before = crashes(); tab = incognito_tab(d, d.targets()); ts = d.targets()
        if not tab: return check('シークレットのタブを開き直せる', False)
        ctx = next(t.get('browserContextId') for t in ts if t['targetId'] == tab['targetId'])
        n = f'reopen{i}'; d.navigate(tab['targetId'], f'{BASE}/t.html?name={n}'); t0 = time.time(); r = page(n, 60)
        check(f'シークレットを開き直した最初の読み込み {i + 1}回目', good(r), f'{r} {time.time() - t0:.1f}秒')
        for t in d.targets():
            if t['type'] == 'page' and t.get('browserContextId') == ctx: d.call('Target.closeTarget', {'targetId': t['targetId']})
        gone = wait(lambda: not [t for t in d.targets() if t.get('browserContextId') == ctx], 20)
        check(f'シークレットを閉じると、裏のページも終わり、落ちない {i + 1}回目', gone and crashes() == before, [t['url'][:60] for t in d.targets() if t.get('browserContextId') == ctx])


def test_window(d):
    for inc in ('false', 'true'):
        before = crashes(); t = dashboard(d)
        r = None
        try: r = d.eval(t, "new Promise(r => { setTimeout(() => r('返事なし'), 20000); chrome.windows.create({incognito: " + inc + f", url: '{BASE}/t.html?name=window{inc}'"
                        "}, w => r(JSON.stringify([w && w.id, w && w.incognito, chrome.runtime.lastError && chrome.runtime.lastError.message]))); })")
        except Exception as e: r = f'例外 {e}'[:200]
        time.sleep(3); alive = crashes() == before
        check(f'windows.create(incognito:{inc})で落ちない', alive, r)
        if alive: check(f'windows.create(incognito:{inc})で、ページが開くかエラーが返る', 'not allowed' in str(r) or page(f'window{inc}', 20))
        if not alive: view('about:blank'); time.sleep(12); d = connect()
    return d


def cold(name, key, start, reps=3):
    """完全に終了してから、start(ページのURL)で開く。"""
    for i in range(reps):
        n = f'{key}{i}'; view('about:blank'); time.sleep(5); sh('input keyevent HOME'); time.sleep(3); sh(f'am force-stop {P}'); time.sleep(2); t0 = time.time(); start(f'{BASE}/t.html?name={n}')
        r = page(n, 90); check(f'完全終了の後の最初の読み込み（{name}） {i + 1}回目', good(r), f'{r} {time.time() - t0:.1f}秒')


def typed(url):
    """アプリを開き、アドレスバーへ打って移る。打つ前に入力できる状態になるのを待つ。"""
    sh(f'am start -W -n {P}/{MAIN} -a android.intent.action.MAIN -c android.intent.category.LAUNCHER')
    def bar(): return next((n for n in re.findall(r'<node [^>]*>', ui()) if re.search(r'id/(?:url_bar|search_box_text)"', n)), None)
    for _ in range(4):
        node = wait(bar, 30, 0)
        if not node: break
        x, y = bounds(node, '.'); sh(f'input tap {x} {y}')
        if not wait(lambda: 'id/url_bar"' in (bar() or '') and 'focused="true"' in bar(), 8, 0): continue
        sh('input keyevent MOVE_END' + ' DEL' * 90); sh("input text '" + url + "'"); node = bar() or ''
        got = re.search(r'text="([^"]*)"', node); print('  アドレスバーの文字:', got and got[1], flush=True)
        if got and got[1].startswith(url): time.sleep(1); sh('input keyevent ENTER'); return
        sh('input keyevent BACK')
    print('  アドレスバーに打てない', re.findall(r'(?:resource-id|text)="([^"]+)"', ui())[:12], flush=True); shot('typed-fail')


def restored(name, reps=3):
    n = f'restored-{name}'; view(f'{BASE}/t.html?name={n}'); page(n)
    for i in range(reps):
        time.sleep(6); have = len(reports.get(n, [])); sh('input keyevent HOME'); time.sleep(3); sh(f'am force-stop {P}'); time.sleep(2)
        sh(f'am start -W -n {P}/{MAIN} -a android.intent.action.MAIN -c android.intent.category.LAUNCHER')
        r = page(n, 90, have + 1); check(f'完全終了の後に戻ったタブ {i + 1}回目', good(r), r)


def manage(d):
    """拡張機能の管理画面を開き、uBlockを操作する関数を返す。"""
    t = d.call('Target.createTarget', {'url': 'chrome://extensions'})['targetId']
    if not wait(lambda: d.eval(t, "!!(chrome.management && chrome.developerPrivate)"), 20): raise RuntimeError('管理画面が開かない')
    return lambda what: d.eval(t, {
        'on': f"new Promise(r => chrome.management.setEnabled('{UBO}', true, () => r(chrome.runtime.lastError?.message || 'ok')))",
        'off': f"new Promise(r => chrome.management.setEnabled('{UBO}', false, () => r(chrome.runtime.lastError?.message || 'ok')))",
        'reload': f"new Promise(r => chrome.developerPrivate.reload('{UBO}', {{failQuietly: true}}, () => r(chrome.runtime.lastError?.message || 'ok')))",
        'remove': f"new Promise(r => chrome.management.uninstall('{UBO}', {{showConfirmDialog: false}}, () => r(chrome.runtime.lastError?.message || 'ok')))",
        'list': "new Promise(r => chrome.management.getAll(l => r(l.map(e => e.name + (e.enabled ? '' : '(オフ)')).join())))"}[what])


def stuck(n):
    """読み込みが始まらないページが、何を待っているかを見る。uBlockを止めると進むなら、uBlockの返事を待っていた。"""
    view(f'{BASE}/first.html?name={n}-again'); print('  もう一度リンクを開くと:', page(n + '-again', 30), 'はじめのページ:', reports.get(n), flush=True)
    try:
        act = manage(connect()); print('  uBlockをオフにする:', act('off'), flush=True)
        print('  その後の、はじめのページ:', page(n, 20), flush=True)
    except Exception as e: print('  ', repr(e)[:200], flush=True)


def test_trace(d):
    """入れた直後の最初のページが、どこで止まるかを、Chrome自身の記録で見る。"""
    f = f'/data/data/{P}/files/startup.json'; cl = '/data/local/tmp/chrome-command-line'; before = sh(f'cat {cl}')
    flags = f"--trace-startup=navigation,extensions,disabled-by-default-navigation --trace-startup-duration=25 --trace-startup-format=json --trace-startup-file={f}"
    sh(f"echo '{before} {flags}' > {cl}"); sh(f'pm clear {P}'); time.sleep(2); view(f'{BASE}/first.html?name=trace'); r = page('trace', 45)
    print('はじめのページ:', r, sh(f'ls -l {f}'), flush=True); sh(f"echo '{before}' > {cl}")
    adb('pull', f, f'{OUT}/startup.json', timeout=120); raw = open(f'{OUT}/startup.json', errors='replace').read()
    try: ev = json.loads(raw)
    except ValueError: ev = json.loads(raw.rstrip().rstrip(',') + ']}')
    ev = [e for e in (ev['traceEvents'] if isinstance(ev, dict) else ev) if e.get('ph') in 'XBbnIi']; ev.sort(key=lambda e: e['ts']); t0 = ev[0]['ts']; print(len(ev), '件')
    from collections import Counter; print(Counter(e['name'] for e in ev).most_common(60))
    skip = re.compile(r'ProcessInternal.loop|AddThrottle|ScriptInjection|ContentScriptInjection|InProgressRequest|ActiveProcesses|SendRequest|ExtensionFunctionDispatcher')
    rest = [e for e in ev if e['ts'] - t0 > 8e5 and not skip.search(e['name']) and not ('NavigationThrottle::Will' in e['name'] and e['args'].get('result') == 0 and 'Extension' not in str(e['args']))]
    for e in rest[:900]:
        a = json.dumps(e.get('args', {}), ensure_ascii=False); u = re.findall(r'"(?:url|navigation_id|throttle|result|frame_tree_node_id|extension_id)": [^,}]+', a); print(f"  {(e['ts'] - t0) / 1e6:8.3f} {e.get('pid')} {e['ph']} {e['name']} {' '.join(dict.fromkeys(u))[:230]}")
    print('終わらない通信:'); ids = {}
    for e in ev:
        if 'InProgressRequest' in e['name']: ids.setdefault(json.dumps(e['args'].get('request_id', e['args']), sort_keys=True)[:200], []).append((round((e['ts'] - t0) / 1e6, 3), e['name'].split('::')[-1]))
    for k, v in ids.items():
        if not any('~' in n for _, n in v): print('  ', k, v[:12])


def test_first(d):
    """アプリのデータを消し、入れた直後と同じ状態で、外からのリンクを最初に開く。"""
    for i in range(2):
        n = f'first{i}'; sh(f'pm clear {P}'); sh(f'pm grant {P} android.permission.POST_NOTIFICATIONS'); time.sleep(2); t0 = time.time(); view(f'{BASE}/first.html?name={n}')
        r = page(n, 40); at = times.get(f'/first.html?name={n}', 0) - t0
        check(f'入れた直後の最初のページ {i + 1}回目', r and r.get('net') == 'true', f'{r} 通信の始まり {at:.1f}秒')
        if not r: stuck(n)
    # 比べる物: 2回目の起動では、この規則が効いている。
    sh(f'pm clear {P}'); view('about:blank'); time.sleep(20); n = 'first-again'; sh(f'am force-stop {P}'); time.sleep(2); view(f'{BASE}/first.html?name={n}'); r = page(n, 90)
    check('比べる物: 入れた後の2回目の起動', r and r.get('net') == 'true', r)


def renderers(d): return {p['id'] for p in d.call('SystemInfo.getProcessInfo')['processInfo'] if p['type'] == 'renderer'}


def test_hold(d):
    """uBlockの準備を途中で止め、待っているページが、止める理由に合わせてすぐ進むか、待ち続けるかを見る。"""
    for name, what, blocked in (('何もしない', None, None), ('読み直す', 'reload', True), ('オフにする', 'off', False)):
        d = connect(); act = manage(d)      # 裏に回って長く経ったタブは止められ、返事が来ないので、毎回開き直す
        act('off'); time.sleep(3); old = renderers(d); act('on'); new = wait(lambda: renderers(d) - old, 5, 0) or ()
        for p in new: sh(f'kill -STOP {p}')
        n = f'hold-{what}'; path = f'/t.html?name={n}'; print(f'{name}: 止めたプロセス {new}', flush=True); t0 = time.time()
        sh(f"am start -n {P}/{MAIN} -a android.intent.action.VIEW -d '{BASE}{path}'"); time.sleep(4); held = path not in times; t1 = time.time()
        if what:      # 操作が届いてから、止めたプロセスを動かす。止めたままだと、終了もできない
            go = threading.Timer(.7, lambda: [sh(f'kill -CONT {p}') for p in new]); go.start(); print('  操作の結果:', act(what), flush=True); go.join()
        wait(lambda: path in times, 25, .2); at = times.get(path); r = page(n, 20) if at else None
        for p in new: sh(f'kill -CONT {p}')
        detail = f'待っていた={held} 操作から{at - t1:.1f}秒、開いてから{at - t0:.1f}秒 {r}' if at else f'待っていた={held} 読み込みが始まらない'
        if not what: check('準備が終わらないときは、約15秒で進む', held and at and 11 < at - t0 < 20, detail)
        elif blocked: check('待つ間に読み直しても、uBlockが効いてから進む', held and good(r), detail)
        else: check(f'待つ間に{name}と、すぐ進む', held and at and at - t1 < 5, detail)
        time.sleep(3)


# 管理画面の、部品の中に入った文字と、見えている削除のボタンまで全部集める。
DEEP = """(() => { let text = [], remove = []; const walk = n => { if (n.nodeType === 3 && n.textContent.trim()) text.push(n.textContent.trim());
  if (n.nodeType === 1 && (['STYLE', 'SCRIPT'].includes(n.tagName) || !n.checkVisibility() && getComputedStyle(n).display !== 'contents')) return; if (/^remove(-e|B)/.test(n.id || '')) { if (n.getBoundingClientRect().height) remove.push(n.id); }
  for (const c of n.childNodes) walk(c); if (n.shadowRoot) walk(n.shadowRoot); }; walk(document.body); return {text: text.join(' | '), remove}; })()"""


def test_keep(d):
    """同梱のuBlockに警告が出ず、どこからも削除できず、オンとオフは切り替えられるか。ほかの拡張機能には警告と削除が残るか。"""
    act = manage(d); t = next(x['targetId'] for x in d.targets() if x['type'] == 'page' and x['url'].startswith('chrome://extensions')); time.sleep(3)
    info = lambda i=UBO: d.eval(t, f"chrome.developerPrivate.getExtensionInfo('{i}').then(e => ({{why: e.safetyCheckWarningReason, text: e.safetyCheckText, keep: e.mustRemainInstalled, may: e.userMayModify,"
                                   " admin: e.controlledInfo, state: e.state, incognito: e.incognitoAccess.isActive, from: e.location + ' ' + (e.locationText || '')}))")
    x = info(); print('管理画面が受け取る情報:', x, flush=True); page_ = d.eval(t, DEEP); print('管理画面の文字:', page_, flush=True); shot('keep-list')
    check('uBlockに安全確認の警告がない', x.get('why') in (None, 'NONE') and 'may be unsafe' not in page_['text'], (x.get('why'), x.get('text')))
    check('一覧に削除のボタンがない', 'removeButton' not in page_['remove'], page_['remove'])
    check('オンとオフは変えられ、管理者の表示がない', x['may'] and not x.get('admin'), x)
    check('シークレットの許可が残っている', x['incognito'])
    d.navigate(t, f'chrome://extensions/?id={UBO}'); time.sleep(4); page_ = d.eval(t, DEEP); print('詳細の文字:', page_, flush=True); shot('keep-detail')
    check('詳細に削除と警告がない', not page_['remove'] and 'unsafe' not in page_['text'] and 'administrator' not in page_['text'], page_['remove'])
    installed = lambda: 'uBlock' in act('list')
    r = act('remove') if x.get('keep') else '警告の画面が出るので試さない'; check('管理画面からの削除の依頼が断られる', x.get('keep') and r != 'ok' and installed(), r)
    u = d.call('Target.createTarget', {'url': f'chrome-extension://{UBO}/dashboard.html#about.html'})['targetId']; time.sleep(4)
    if x.get('keep'): r = d.eval(u, "new Promise(r => chrome.management.uninstallSelf({}, () => r(chrome.runtime.lastError?.message || 'ok')))"); time.sleep(3); check('uBlock自身からの削除も断られる', r != 'ok' and installed(), r)
    if installed(): act('off'); time.sleep(2); a = info()['state']; act('on'); time.sleep(6); b = info()['state']; check('オフとオンを切り替えられる', a == 'DISABLED' and b == 'ENABLED', (a, b))
    # 右上の拡張機能メニューの、uBlockの行のメニュー
    view(f'{BASE}/t.html?name=keep'); page('keep'); at = bounds(ui(), r'extensions_menu_button"')
    if at:
        sh(f'input tap {at[0]} {at[1]}'); time.sleep(4); at = bounds(ui(), r'extensions_menu_item_context_menu"')
        if at: sh(f'input tap {at[0]} {at[1]}'); time.sleep(3)
    names = [n for n in re.findall(r'text="([^"]+)"', ui())]; print('右上のメニューの項目:', names, flush=True); shot('keep-menu')
    check('右上のメニューが開いた', any('Options' in n or 'Manage' in n for n in names)); check('右上のメニューに削除と管理者の項目がない', not any(re.search('Remove|administrator', n) for n in names), names)
    sh('input keyevent BACK'); sh('input keyevent BACK'); time.sleep(2)
    # 自分で入れた、ほかの拡張機能
    f = f'/data/data/{P}/files/other'; sh(f"mkdir -p {f}; echo '{{\"manifest_version\": 3, \"name\": \"Other one\", \"version\": \"1.0\"}}' > {f}/manifest.json; chown -R $(stat -c %u:%g /data/data/{P}/files) {f}; restorecon -R {f}")
    try: other = d.call('Extensions.loadUnpacked', {'path': f})['id']
    except Exception as e: return print('  ほかの拡張機能は入れられなかった:', repr(e)[:200], flush=True)
    time.sleep(3); act = manage(d); t = next(x['targetId'] for x in d.targets() if x['type'] == 'page' and x['url'] == 'chrome://extensions/'); time.sleep(3)
    d.eval(t, "chrome.developerPrivate.updateProfileConfiguration({inDeveloperMode: false})"); time.sleep(3); x = info(other); print('ほかの拡張機能:', x, flush=True); page_ = d.eval(t, DEEP); shot('keep-other')
    check('ほかの拡張機能には、警告が残る', x.get('why') == 'OFFSTORE' and 'may be unsafe' in page_['text'], x.get('why')); check('ほかの拡張機能は削除できる', not x.get('keep') and 'removeButton' in page_['remove'], page_['remove'])


def test_hosts(d):
    """何も設定していない状態で、ブラウザー自身がどこへ通信するかを、Chrome自身の通信の記録で見る。Javaの部品が直接出す通信は、ここには出ない。"""
    f = f'/data/data/{P}/files/net.json'; cl = '/data/local/tmp/chrome-command-line'; before = sh(f'cat {cl}'); marks = []
    sh(f"echo '{before} --log-net-log={f}' > {cl}"); sh(f'pm clear {P}'); sh(f'pm grant {P} android.permission.POST_NOTIFICATIONS'); time.sleep(2)
    now = lambda n: marks.append((time.time(), n)); now('起動（新しいタブの画面）'); sh(f'am start -W -n {P}/{MAIN} -a android.intent.action.MAIN'); time.sleep(45); shot('hosts-ntp')
    now('アドレスバーに文字を入れる'); at = bounds(ui(), r'(search_box_text|url_bar)"')
    if at: sh(f'input tap {at[0]} {at[1]}'); time.sleep(4); sh('input text weather'); time.sleep(8); shot('hosts-typed'); sh('input keyevent BACK'); sh('input keyevent BACK')
    now('手元のページを開く'); view(f'{BASE}/t.html?name=hosts'); page('hosts'); time.sleep(15); now('そのまま置く'); time.sleep(150)
    d = connect(); u = d.call('Target.createTarget', {'url': f'chrome-extension://{UBO}/dashboard.html#about.html'})['targetId']; time.sleep(4)
    print('chrome.privacyの値:', d.eval(u, """(async () => { const o = {}; if (!chrome.privacy) return 'なし'; for (const g of ['network', 'services', 'websites']) for (const k in chrome.privacy[g] || {}) {
      try { const v = await new Promise(r => chrome.privacy[g][k].get({}, v => r(chrome.runtime.lastError ? {value: chrome.runtime.lastError.message} : v))); o[k] = [v.value, v.levelOfControl]; } catch (e) { o[k] = String(e).slice(0, 80); } } return o; })()"""), flush=True)
    sh(f"echo '{before}' > {cl}"); sh(f'am force-stop {P}'); adb('pull', f, f'{OUT}/net.json', timeout=120); raw = open(f'{OUT}/net.json', errors='replace').read()
    offset = int(re.search(r'"timeTickOffset":\s*"?(\d+)', raw)[1]); seen = {}
    for line in raw.splitlines():
        if '"url":' not in line or 'traffic_annotation' not in line: continue
        url = re.search(r'"url":"([^"]+)', line)[1]; at = (int(re.search(r'"time":"?(\d+)', line)[1]) + offset) / 1000; ta = re.search(r'"traffic_annotation":(\d+)', line)[1]
        if '127.0.0.1' in url or not url.startswith('http'): continue
        stage = [n for t, n in marks if t <= at + 1] or ['?']; seen.setdefault((stage[-1], url.split('?')[0][:110], ta), []).append(re.search(r'"method":"(\w+)', line)[1] if '"method"' in line else '')
    for (stage, url, ta), m in seen.items(): print(f'  通信 | {stage} | {url} | 注釈{ta} | {len(m)}回 {m[0]}', flush=True)
    check('通信の記録を読めた', len(raw) > 1000, f'{len(raw)}文字')


def ubo(d, js):
    """uBlockのページで、設定を読み書きする。"""
    t = dashboard(d); ready(d, t); r = d.eval(t, f"(async () => {{ const ask = m => vAPI.messaging.send('dashboard', m); {js} }})()"); d.call('Target.closeTarget', {'targetId': t}); return r


def install(which, clean=False, rest=25):
    if clean: adb('uninstall', P)
    apk = os.environ[which]; out = adb('install', '-r', '--abi', os.environ['ABI'], apk, timeout=240); print('入れた:', os.path.basename(apk), out[-80:], flush=True)
    sh(f'pm grant {P} android.permission.POST_NOTIFICATIONS'); time.sleep(2); view('about:blank'); time.sleep(rest); adb('forward', '--remove-all'); d = connect(); dump(d, '入れた後'); return d


def test_restart(d):
    """比べる物: 同じ版のまま、強制停止と、同じAPKの入れ直しの後で、uBlockのページが答えるか。"""
    time.sleep(15); ubo(d, 'return 1;'); manage(d)
    for name, f in (('強制停止', lambda: sh(f'am force-stop {P}')), ('同じAPKの入れ直し', lambda: adb('install', '-r', '--abi', os.environ['ABI'], os.environ['NEW_APK'], timeout=240))):
        f(); time.sleep(2); view('about:blank'); time.sleep(25); adb('forward', '--remove-all'); d = connect(); dump(d, name)
        try: check(f'{name}の後も、uBlockのページが答える', ubo(d, 'return 1;') == 1)
        except Exception as e: check(f'{name}の後も、uBlockのページが答える', False, repr(e)[:200]); d = connect()


def ublock_state(d):
    """管理画面が受け取る、uBlockの今の状態。入っていなければNone。"""
    return d.eval(manage_tab(d), f"chrome.developerPrivate.getExtensionsInfo({{includeDisabled: true}}).then(l => {{ const e = l.find(e => e.id === '{UBO}'); return e ? {{why: e.safetyCheckWarningReason, keep: e.mustRemainInstalled, state: e.state, incognito: e.incognitoAccess.isActive}} : null; }})")


PREFS, FLAGS = f'/data/data/{P}/app_chrome/Default', '/data/local/tmp/chrome-command-line'


def relaunch(flags, edit=None):
    """設定を書き終えさせてから止め、起動オプションを書き、（あれば）止まっている間にeditを呼んで、起動し直す。"""
    sh('input keyevent HOME'); time.sleep(15); sh(f'am force-stop {P}'); time.sleep(2); sh(f"echo '{flags}' > {FLAGS}")
    if edit: edit()
    view('about:blank'); time.sleep(30); adb('forward', '--remove-all'); return connect()


def prefs(name='Preferences'):
    try: return json.loads(sh(f"cat '{PREFS}/{name}'"))
    except ValueError: return {}


def ublock_record():
    """プロフィールの記録から、uBlockが入っているか、一度入れた印、手で消した印を読む。"""
    p = prefs()['extensions']; s = prefs('Secure Preferences').get('extensions', {}); rec = s.get('settings', {}).get(UBO) or p.get('settings', {}).get(UBO) or {}
    return 'location' in rec, p.get('bundled_ublock_origin', {}).get('seen'), UBO in p.get('external_uninstalls', [])


def lose_ublock(removed):
    """アプリが止まっている間に、uBlockが消えた後の記録を作る。removedなら、前の版で手で消したときの印も付ける。"""
    for name in ('Preferences', 'Secure Preferences'):
        p = prefs(name)
        if not p: continue
        e = p.setdefault('extensions', {}); e.get('settings', {}).pop(UBO, None)
        if name == 'Preferences':
            e.setdefault('bundled_ublock_origin', {})['seen'] = True; e['external_uninstalls'] = [i for i in e.get('external_uninstalls', []) if i != UBO] + [UBO] * removed
        f = f'{OUT}/{name.replace(" ", "-")}-{"removed" if removed else "lost"}.json'; json.dump(p, open(f, 'w')); adb('push', f, '/data/local/tmp/prefs'); sh(f"cat /data/local/tmp/prefs > '{PREFS}/{name}'")      # 持ち主と権限を変えないよう、中身だけ入れ替える
    sh(f"rm -rf '{PREFS}/Extensions/{UBO}' '{PREFS}/Local Extension Settings/{UBO}'")


def test_noapps(d):
    """--disable-default-apps を付けて起動しても、uBlockと設定が残るか（パッチ0037）。"""
    before = sh(f'cat {FLAGS}'); ubo(d, "await ask({what: 'userSettings', name: 'colorBlindFriendly', value: true}); return 1;")
    d = relaunch(before); a = ublock_state(d)      # 一度入れた印は、入れた後の2回目の起動で付く
    check('比べる物: 付ける前は入っていて、一度入れた印がある', a and a['state'] == 'ENABLED' and ublock_record() == (True, True, False), (a, ublock_record()))
    try:
        d = relaunch(before + ' --disable-default-apps'); t = d.call('Target.createTarget', {'url': 'chrome://version'})['targetId']; time.sleep(4)
        check('起動オプションが付いている', '--disable-default-apps' in d.eval(t, DEEP)['text'])
        for i in (1, 2):
            if i == 2: d = relaunch(before + ' --disable-default-apps')
            b = ublock_state(d); check(f'--disable-default-apps を付けても、uBlockが残る {i}回目', b == a, b)
    finally: d = relaunch(before)
    c = ublock_state(d); check('外して起動し直しても、uBlockがある', c == a, (c, ublock_record()))
    check('uBlockの設定も残っている', bool(c) and ubo(d, "return (await ask({what: 'userSettings'})).colorBlindFriendly;") is True)


def test_lost(d):
    """uBlockが消えて「一度入れた印」だけが残った状態から、次の起動で入り直すか。前の版で手で消した人には戻らないか（パッチ0037）。"""
    before = sh(f'cat {FLAGS}'); made = []
    def lose(removed): lose_ublock(removed); made.append(ublock_record())
    d = relaunch(before, lambda: lose(True)); s = ublock_state(d)
    check('手で消した印があれば、戻らない', made[0] == (False, True, True) and s is None, (made[0], s))
    d = relaunch(before, lambda: lose(False)); s = ublock_state(d)
    check('消えて印だけが残った状態から、次の起動で入り直す', made[1] == (False, True, False) and s and s['state'] == 'ENABLED' and s['incognito'], (made[1], s))
    if not s: return
    d = relaunch(before); s = ublock_state(d); check('その次の起動でも残る', s and s['state'] == 'ENABLED', s); test_setup(d)
    view(f'{BASE}/t.html?name=lost'); r = marks(page('lost', 60)); check('入り直したuBlockが、ページで効く', r == 'ooooo', r)


def test_upgrade(d):
    """前の版から上書きで入れたとき、uBlockの設定、オフ、削除が、それぞれどうなるか。"""
    read = """const s = await ask({what: 'userSettings'}), f = await ask({what: 'readUserFilters'});
      return {color: s.colorBlindFriendly, mine: f.content.includes('upgrade-mark.test'), version: chrome.runtime.getManifest().version, incognito: await new Promise(r => chrome.extension.isAllowedIncognitoAccess(r))};"""
    # 1. 設定を変えて使っていた場合
    time.sleep(15); ubo(d, "await ask({what: 'userSettings', name: 'colorBlindFriendly', value: true}); await ask({what: 'writeUserFilters', content: '||upgrade-mark.test^', enabled: true, trusted: true}); return 1;"); time.sleep(5)
    a, sa = ubo(d, read), ublock_state(d); print('更新の前:', a, sa, flush=True); kept = bool(sa and sa.get('keep')); print('前の版:', '削除できない版' if kept else '削除できる版', flush=True)
    d = install('NEW_APK'); b, sb = ubo(d, read), ublock_state(d); print('更新の後:', b, sb, flush=True)
    check('更新しても、uBlockの設定と自分のフィルターとシークレットの許可が残る', a == b and b['color'] and b['mine'] and b['incognito'], b)
    check('更新の後は、警告がなく削除できない', sb and sb.get('why') in (None, 'NONE') and sb.get('keep') and sb['state'] == 'ENABLED', sb)
    # 2. オフにし、シークレットの許可も切っていた場合
    d = install('FROM_APK', True); t = manage_tab(d); d.eval(t, f"chrome.developerPrivate.updateExtensionConfiguration({{extensionId: '{UBO}', incognitoAccess: false}})"); time.sleep(6); act = manage(d); act('off'); time.sleep(4)
    sa = ublock_state(d); d = install('NEW_APK'); sb = ublock_state(d); print('オフの場合:', sa, sb, flush=True)
    check('オフとシークレットの拒否は、更新してもそのまま', sa and sb and sa['state'] == sb['state'] == 'DISABLED' and not sa['incognito'] and not sb['incognito'] and sb.get('keep'), (sa, sb))
    if kept: return      # 前の版で削除できないので、3はない
    # 3. 前の版で削除していた場合。今の作りでは戻らない。
    d = install('FROM_APK', True); d.call('Target.activateTarget', {'targetId': manage_tab(d)}); act = manage(d); time.sleep(3)
    job = threading.Thread(target=lambda: wait(lambda: act('remove'), 1), daemon=True); job.start(); r = wait(lambda: bounds(ui(), 'text="(?:Remove|REMOVE)"'), 15, 0)
    if r: sh(f'input tap {r[0]} {r[1]}')
    job.join(15); time.sleep(5); sa = ublock_state(d); d = install('NEW_APK'); sb = ublock_state(d); print('削除していた場合:', r, sa, sb, flush=True)
    check('前の版で削除していた場合は、更新しても戻らない（今の作り）', sa is None and sb is None, (r, sa, sb))


def manage_tab(d):
    """新しく開いた管理画面。前からあるタブは、裏で止まっていて返事をしないことがある。"""
    pages = lambda: {x['targetId'] for x in d.targets() if x['type'] == 'page' and x['url'].startswith('chrome://extensions')}
    old = pages(); manage(d); time.sleep(3); return (pages() - old).pop()


def test_sitemenu(d):
    """右上の拡張機能メニューで、サイトごとの切り替えが使えるか。組織の管理下のような表示が出ないか。"""
    view(f'{BASE}/t.html?name=sitemenu'); page('sitemenu'); at = bounds(ui(), r'extensions_menu_button"')
    if not at: return check('右上の拡張機能のボタンがある', False)
    sh(f'input tap {at[0]} {at[1]}'); time.sleep(4); x = ui(); shot('sitemenu')
    seen = {i: (t, d_) for t, i, d_ in re.findall(r'text="([^"]*)" resource-id="[^"]*:id/(extensions_menu[^"]*)"[^>]*content-desc="([^"]*)"', x)}; print('メニューの部品:', seen, flush=True)
    check('サイトの全部の切り替えがある', 'extensions_menu_site_settings_toggle' in seen and 'not allowed' not in x, seen.get('extensions_menu_site_settings_toggle_text'))
    check('uBlockのサイトごとの切り替えがある', 'extensions_menu_item_toggle' in seen); check('管理者の印がない', 'extensions_menu_item_site_permissions_enterprise_icon' not in seen and not re.search('administrator|organization', x))
    sh('input keyevent BACK')


def test_cold(d):
    cold('外からのリンク', 'link', view); restored('a')


def test_typed(d):
    cold('アドレスバー', 'typed', typed)      # input text は英数字しか打てない


def test_press3(d):
    for _ in range(3): test_press(connect())


def test_press(d):
    url = f'{BASE}/video.html?{len(results)}'; view(url); t = wait(lambda: next((t for t in d.targets() if t['url'] == url), None), 30)      # 前に開いたタブと取り違えない
    if not t: return check('動画のページが開く', False)
    time.sleep(3); info = d.eval(t['targetId'], "[outerWidth, innerWidth, devicePixelRatio, outerHeight - innerHeight].join()"); print('画面:', info)
    size = re.search(r'(\d+)x(\d+)', sh('wm size')); w = int(size[1]); ratio = float(info.split(',')[2])
    top = re.search(r'control_container"[^>]*bounds="\[\d+,\d+\]\[\d+,(\d+)\]"', ui()); top = int(top[1]) if top else 250
    for name, y, menu in (('重なった要素', 125, False), ('動画そのもの', 375, True)):
        d.eval(t['targetId'], 'seen.length = 0'); py = int(top + y * ratio)
        for _ in range(3):      # 指がページに届かなかった回は数えない
            sh(f'input swipe {w // 2} {py} {w // 2} {py} 2500'); time.sleep(1); seen = d.eval(t['targetId'], 'seen.join()')
            if 'pointerdown' in seen: break
            print('  指がページに届いていない', flush=True); time.sleep(2)
        shot('press-' + ('video' if menu else 'over'))
        check(f'{name}の長押しで{"メニューが出る" if menu else "指が切られない"}', 'pointerdown' in seen and ('pointercancel' in seen) == menu, seen)
        sh('input keyevent BACK') if 'pointercancel' in seen else None; time.sleep(2)


def test_codecs(d):
    """H.264とAACに対応すると答え、実際に再生できるか。"""
    view(f'{BASE}/codecs.html'); t = wait(lambda: next((t for t in d.targets() if t['url'].endswith('/codecs.html')), None), 30)['targetId']; time.sleep(3)
    j = d.eval(t, 'judge()'); print('対応の判定（canPlayType、isTypeSupported）:', j, flush=True)
    check('H.264とAACに対応すると答える', all(j[k][0] and j[k][1] for k in ('h264', 'h264high', 'aac', 'both')), j)
    r = d.eval(t, 'run()'); shot('codecs'); check('H.264とAACのmp4を再生できる', not r.get('error') and r['time'] > 2 and r['frames'] > 20 and r['video'] and r['audio'], r)
    r = d.eval(t, 'mse()'); check('少しずつ渡す方式（MSE）でも再生できる', not r.get('error') and r['time'] > 1 and r['frames'] > 10 and r['video'] and r['audio'], r)


def test_dolby(d):
    """端末にデコーダーがある形式だけに対応すると答え、今までの再生が悪くなっていないか。"""
    have = set(re.findall(r'(?:audio|video)/[\w.+-]+', sh('dumpsys media.player', timeout=90)))
    print('端末が復号できる形式:', sorted(have), flush=True)
    view(f'{BASE}/codec-check.html'); t = wait(lambda: next((t for t in d.targets() if t['url'].endswith('/codec-check.html')), None), 60)['targetId']
    wait(lambda: d.eval(t, "typeof run === 'function'"), 60); d.eval(t, "void document.getElementById('go').click()")
    r = wait(lambda: d.eval(t, 'window.result'), 300, 3); shot('dolby')
    for k, v in r['asks'].items(): print(f'  {k}: canPlayType={v["can"] or "空"} isTypeSupported={v["mse"]} file={v["file"]} mse={v["media-source"]}', flush=True)
    for k, v in r['items'].items(): print(f'  {k}: {json.dumps(v, ensure_ascii=False)}', flush=True)
    need = {'AC-3': 'audio/ac3', 'E-AC-3': 'audio/eac3', 'AC-4': 'audio/ac4', 'DTS': 'audio/vnd.dts', 'DTS:X': 'audio/vnd.dts.uhd', 'Dolby Vision 5': 'video/dolby-vision', 'Dolby Vision 8': 'video/dolby-vision', 'HEVC': 'video/hevc', 'AAC': 'audio/mp4a-latm'}
    for k, mime in need.items():
        v = r['asks'][k]; check(f'{k}: 端末と同じ答え（{"対応" if mime in have else "非対応"}）', {bool(v['can']), v['mse'], v['file'], v['media-source']} == {mime in have}, v)
    for k, v in r['items'].items(): check(f'{k}: 答えどおりに動く', v['ok'], v['text'])
    a, b = r['items']['hevc'], r['items']['hevc-dv']; check('Dolby Visionの印がある動画も、HEVCと同じに再生できる', a['ok'] == b['ok'] and (a['src']['frames'] > 15) == (b['src']['frames'] > 15), [a['src'], b['src']])
    for f in sorted(os.listdir(os.environ.get('SAMPLES', '/nonexistent'))) if os.environ.get('SAMPLES') else []:      # Chromiumのソースに付いている、本物のDolby Visionの見本
        d.eval(t, f"window.one = null; (async () => {{ const v = document.createElement('video'); v.muted = true; v.playsInline = true; v.src = '/sample/{f}'; document.body.prepend(v); let e; try {{ await Promise.race([v.play(), sleep(15000)]); await sleep(1500); }} catch (x) {{ e = String(x); }} window.one = {{e, media: v.error && v.error.message, time: v.currentTime, frames: v.getVideoPlaybackQuality().totalVideoFrames, size: [v.videoWidth, v.videoHeight], audio: v.webkitAudioDecodedByteCount}}; v.remove(); }})(), 0")
        x = wait(lambda: d.eval(t, 'window.one'), 40, 1); print('見本', f, x, flush=True); check(f'見本 {f} を開いても、開けないときは理由が返る', bool(x), x)
        if 'xhe' in f: check('端末のデコーダーに音を渡す道（xHE-AACで代用）が動く', bool(x) and x['time'] > 0.5 and x['audio'] > 0, x)


def test_checkfile(d):
    """実機で渡すのと同じに、確認ページを端末のファイルとして開いて動くか。"""
    adb('push', os.environ['CHECK'], '/sdcard/Download/codec-check.html', timeout=120); sh(f'appops set {P} MANAGE_EXTERNAL_STORAGE allow'); time.sleep(3)
    view(f'{BASE}/t.html?name=file'); t = wait(lambda: next((t for t in d.targets() if 'name=file' in t['url']), None), 60)['targetId']; d.navigate(t, 'file:///sdcard/Download/codec-check.html')
    wait(lambda: d.eval(t, "typeof run === 'function'"), 60); d.eval(t, "void document.getElementById('go').click()"); r = wait(lambda: d.eval(t, 'window.result'), 300, 3); shot('checkfile')
    check('ファイルとして開いても最後まで動く', bool(r) and len(r['items']) == 10, r and list(r['items']))
    for k, v in (r or {'items': {}})['items'].items(): check(f'{k}: 答えどおりに動く', v['ok'], v['text'])
    c = d.eval(t, "document.getElementById('copy').click(), sleep(800).then(() => document.getElementById('copy').textContent)"); print('コピーのボタン:', c, flush=True)


def popup():
    """文字の編集メニューなど、アプリの画面の上に浮いた小さな窓。画面の部品の一覧には出ない。"""
    return re.findall(r'Window #\d+ Window\{\S+ \S+ ((?:Popup|Floating)\S*)\}', sh('dumpsys window windows'))


def words(name):
    """画面の写真から文字を読み、文字とその中心の位置を返す。"""
    shot(name); out = subprocess.run(['tesseract', f'{OUT}/{name}.png', '-', '--psm', '11', 'tsv'], capture_output=True, text=True, timeout=60).stdout
    rows = [r.split('\t') for r in out.splitlines()[1:]]; return [(r[11].strip(), int(r[6]) + int(r[8]) // 2, int(r[7]) + int(r[9]) // 2) for r in rows if len(r) > 11 and r[11].strip()]


def longpress(d, target, selector, name):
    """画面の実際の位置で長押しし、出た編集メニューの文字と位置を返す。"""
    x, y, ratio = d.eval(target, f"(() => {{ const e = {selector}; if (!location.href.startsWith('devtools:')) e.scrollIntoView({{block: 'center'}}); const r = e.getBoundingClientRect(); return [r.x + Math.min(60, r.width / 2) - visualViewport.offsetLeft, r.y + r.height / 2 - visualViewport.offsetTop, devicePixelRatio]; }})()")
    top = re.search(r'control_container"[^>]*bounds="\[\d+,\d+\]\[\d+,(\d+)\]"', ui()); px, py = int(x * ratio), int((int(top[1]) if top else 250) + y * ratio); before = popup()
    sh(f'input swipe {px} {py} {px} {py} 1500'); time.sleep(2); w = popup(); t = words(name); menu = [r for r in t if re.fullmatch('Paste|PASTE|Select|SELECT|all|ALL|Cut|CUT|Copy|COPY', r[0])]
    print('  長押しの位置:', (x, y, ratio), (px, py), '浮いた窓:', before, w, '文字:', [r[0] for r in t][:60], flush=True)
    return menu if w else []


def test_devtools(d):
    """開発者ツールの入力行を長押しすると、編集メニューが出て、貼り付けられるか。"""
    url = f'{BASE}/edit.html'; view(url); t = wait(lambda: next((t for t in d.targets() if t['url'] == url), None), 30)['targetId']; time.sleep(3)
    m = longpress(d, t, 'document.getElementById("t")', 'edit-page'); check('比べる物: ふつうのページの入力欄では、編集メニューが出る', m, m)
    d.eval(t, "(async () => { const e = document.getElementById('t'); e.value = '6*7'; e.focus(); e.select(); return document.execCommand('copy'); })()"); sh('input keyevent BACK'); time.sleep(1)
    done, seen = menu_tap('開発者ツール|デベロッパー ツール|デベロッパーツール|DevTools|Developer tools'); check('メニューから開発者ツールを開ける', done, seen)
    dt = wait(lambda: next((t for t in d.targets() if t['url'].startswith('devtools://')), None), 40)
    if not dt: return check('開発者ツールの画面がある', False, [t['url'][:60] for t in d.targets()])
    dt = dt['targetId']; time.sleep(8)
    deep = """(sel => { const walk = n => { if (n.nodeType === 1 && n.matches(sel) && n.getBoundingClientRect().height) return n; for (const c of [...n.childNodes, ...(n.shadowRoot ? [n.shadowRoot] : [])]) { const r = walk(c); if (r) return r; } return null; }; return walk(document.body); })"""
    prompt = deep + "('.console-prompt .cm-content, #console-prompt .cm-content, .cm-content')"
    if not wait(lambda: d.eval(dt, f'!!{prompt}'), 5):
        tab = deep + "('#tab-console, [aria-label=\"Console\"][role=tab]')"; print('  コンソールへ切り替える:', d.eval(dt, f"(() => {{ const e = {tab}; if (!e) return 'なし'; e.dispatchEvent(new MouseEvent('mousedown', {{bubbles: true, button: 0}})); e.click(); return e.id; }})()"), flush=True)
    if not wait(lambda: d.eval(dt, f'!!{prompt}'), 20): shot('devtools-none'); return check('コンソールの入力行がある', False, d.eval(dt, 'document.body.innerText.slice(0, 300)'))
    d.eval(dt, """(() => { window.seen = []; for (const t of ['pointerdown', 'pointercancel', 'pointerup', 'contextmenu', 'focusin', 'focusout', 'paste']) addEventListener(t, e => { const p = e.composedPath()[0]; seen.push([t, p.className || p.nodeName, e.defaultPrevented, Math.round(e.x), Math.round(e.y)].join(' ')); }, true); addEventListener('contextmenu', e => seen.push('戻り ' + e.defaultPrevented)); })()""")
    told = [[]]
    def tell(n): told[0] = d.eval(dt, "seen.splice(0).concat('焦点 ' + (() => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement; return a && (a.className || a.nodeName); })())"); print('  知らせ', n, told[0], flush=True)
    def press(name, target=prompt, hit='pointerdown cm-'):
        """キーボードが出て指の位置がずれることがある。狙った所に届くまで、3回まで押し直す。"""
        for i in range(3):
            if 'cm-' not in hit: d.eval(dt, "(() => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement; a && a.blur(); getSelection().removeAllRanges(); })()"); time.sleep(3)      # キーボードと前のメニューを消す
            d.eval(dt, 'seen.length = 0'); m = longpress(d, dt, target, name); tell(name)
            if any(e.startswith(hit) for e in told[0]): break
            print('  狙った所に届いていないので、押し直す', flush=True); time.sleep(1)
        return m
    # 開発者ツールは、初めて貼り付けるときに警告を出して止める。その警告の指示どおりに打つと、次から貼り付けられる
    m = press('devtools-first'); at = next((r for r in m if r[0] in ('Paste', 'PASTE')), None); w = ''
    if at: sh(f'input tap {at[1]} {at[2]}'); time.sleep(3); w = d.eval(dt, f"{deep}('#console-messages')?.innerText") or ''; w = w if 'allow pasting' in w else ''; print('  貼り付けの警告:', w[:400].replace('\n', ' '), flush=True)
    if w:
        sh("input text 'allow%spasting'"); time.sleep(1)
        for _ in range(3):      # 1回目のENTERは、候補を選ぶだけのことがある
            sh('input keyevent ENTER'); time.sleep(2)
            if not d.eval(dt, f'{prompt}.innerText').strip(): break
    tell('警告の後'); shot('devtools-before'); m = press('devtools-press'); check('コンソールの入力行の長押しで、編集メニューが出る', m, m)
    at = next((r for r in m if r[0] in ('Paste', 'PASTE')), None)
    if at: sh(f'input tap {at[1]} {at[2]}'); time.sleep(2)
    a = d.eval(dt, f'{prompt}.innerText'); check('編集メニューから貼り付けられる', at and '6*7' in a, a); shot('devtools-paste')
    sh('input keyevent ENTER'); time.sleep(2); a = d.eval(dt, deep + "('.console-user-command-result')?.innerText"); print('  貼り付けた式の結果:', a, flush=True)
    m = press('devtools-empty'); check('空の入力行でも、編集メニューが出る', m, m)
    print('  入力行の親:', d.eval(dt, f"(() => {{ const r = []; for (let n = {prompt}; n && r.length < 14; n = n.parentNode || n.host) r.push(n.nodeName + (n.id ? '#' + n.id : '') + '.' + (n.className || '')); return r.join(' < '); }})()"), flush=True)
    f = deep + "('input[type=text], input:not([type]), [contenteditable].toolbar-input-prompt, .toolbar-input-prompt')"
    if d.eval(dt, f'!!{f}'):
        m = press('devtools-filter', f, 'pointerdown toolbar-input'); again = not m
        if again: m = longpress(d, dt, f, 'devtools-filter2'); tell('絞り込みの2回目')      # 1回目は、焦点が移るだけのことがある
        check('絞り込みの欄でも、編集メニューが出る', m, ('2回目で' if again else '1回目で', m))
    else: print('  絞り込みの欄が見つからない', flush=True)
    # 開発者ツールが自分のメニューを出す所は、今までどおりか
    soft = lambda: d.eval(dt, f"{deep}('.soft-context-menu')?.innerText"); m = press('devtools-soft', deep + "('.console-user-command, .console-message-text, .console-message')", 'pointerdown'); check('結果の行の長押しでは、開発者ツールのメニューが出る', soft(), soft())
    check('落ちていない', pid())


def test_vdiag(d):
    """動画の再生が、どの部品で止まるかを、形式と復号の部品を変えて比べる。"""
    cl = '/data/local/tmp/chrome-command-line'; before = sh(f'cat {cl}')
    for flag in ('', '--disable-accelerated-video-decode'):
        sh(f"echo '{before} {flag}' > {cl}"); sh(f'am force-stop {P}'); time.sleep(2); view('about:blank'); time.sleep(12); adb('forward', '--remove-all'); d = connect()
        for f in ('mp4', 'base.mp4', 'webm'):
            adb('logcat', '-c'); u = f'{BASE}/codecs.html?{f}{len(flag)}'; view(u); t = wait(lambda: next((t for t in d.targets() if t['url'] == u), None), 30)['targetId']; wait(lambda: d.eval(t, "typeof judge === 'function'"), 20)
            d.eval(t, f"v.src = '/real.{f}', v.play().then(() => window.ok = 1, e => window.ok = String(e)), 1"); time.sleep(8); shot(f'vdiag-{f}{len(flag)}')
            r = d.eval(t, "[window.ok, v.readyState, v.currentTime, v.getVideoPlaybackQuality().totalVideoFrames, v.webkitVideoDecodedByteCount, v.webkitAudioDecodedByteCount, v.videoWidth, v.error && v.error.message]"); names = re.findall(r'decoder name (\S+?),', adb('logcat', '-d')); print('  結果', flag or 'そのまま', f, r, '復号の部品', names, flush=True)
            check(f'{f} {flag or "そのまま"}', r[2] > 2 and r[3] > 20, names)
    sh(f"echo '{before}' > {cl}")


def renderer_pid(d, target):
    """プロセスの番号。その中で1.5秒だけ計算させ、一番計算した物を選ぶ。"""
    ps = renderers(d); used = lambda: {p: sum(map(int, (sh(f'cat /proc/{p}/stat').rsplit(')', 1)[-1].split() + ['0'] * 14)[11:13])) for p in ps}
    a = used(); d.eval(target, '(() => { const e = Date.now() + 1500; while (Date.now() < e); return 1; })()'); b = used(); return max(ps, key=lambda p: b[p] - a[p])


def crash(d, target):
    """プロセスが落ちたのと同じ形で終わらせる。返事は来ない。"""
    s = d.call('Target.attachToTarget', {'targetId': target, 'flatten': True})['sessionId']; d.n += 1
    d.ws.send(json.dumps({'id': d.n, 'method': 'Page.crash', 'sessionId': s}))


def backs(d, ctx=None):
    """uBlockの裏のページ。シークレットの物も含む。"""
    return {t['targetId']: t for t in d.targets() if t['url'].startswith(f'chrome-extension://{UBO}/background') and (ctx is None or t.get('browserContextId') == ctx)}


def test_crash(d):
    """uBlockのプロセスを終わらせ、自動で読み直すか、待つか、オフのままか、回数を守るかを見る。"""
    time.sleep(10); t0 = time.time(); used = [0]
    def kill(d, target):
        """端末のメモリー不足で終わらされたときと同じく、すぐ終わらせる。落ちた記録を書く時間がある形はcrash()。"""
        p = renderer_pid(d, target); print('  終わらせる:', p, sh(f'cat /proc/{p}/cmdline')[:80], flush=True); sh(f'kill -9 {p}'); used[0] += 1
    normal = next(iter(backs(d))); kill(d, normal); t = time.time(); view(f'{BASE}/t.html?name=crash-at-once'); r = marks(page('crash-at-once', 60)); check('落ちた直後に開いたページも、読み直しを待ってから進む', r == 'ooooo', f'{r} {time.time() - t:.1f}秒')
    b = wait(lambda: [k for k in backs(d) if k != normal], 20); check('uBlockが自動で読み直される', b); time.sleep(8)
    # シークレットの方だけが落ちたとき
    tab = incognito_tab(d, d.targets()); d.navigate(tab['targetId'], f'{BASE}/t.html?name=crash-inc0'); check('シークレットの前提', marks(page('crash-inc0', 60)) == 'ooooo'); time.sleep(5)
    ctx = next(t.get('browserContextId') for t in d.targets() if t['targetId'] == tab['targetId']); inc = next(iter(backs(d, ctx)), None)
    check('シークレットの裏のページがある', inc)
    if inc:
        kill(d, inc); time.sleep(.3); d.navigate(tab['targetId'], f'{BASE}/t.html?name=crash-inc1'); r = marks(page('crash-inc1', 60)); check('シークレットのuBlockが落ちた直後のページ', r == 'ooooo', r)
        view(f'{BASE}/t.html?name=crash-inc-normal'); r = marks(page('crash-inc-normal', 60)); check('そのときの、ふつうのタブ', r == 'ooooo', r)
    time.sleep(10)
    # 裏に回っている間に落ちたとき
    b = [k for k, t in backs(d).items() if t.get('browserContextId') != ctx]; sh('input keyevent HOME'); time.sleep(4); kill(d, b[0]); time.sleep(25)
    gone = [k for k, t in backs(d).items() if t.get('browserContextId') != ctx]; check('アプリが裏にある間は、読み直さない', not gone, gone)
    view(f'{BASE}/t.html?name=crash-back'); r = marks(page('crash-back', 60)); check('前に戻すと読み直し、戻った直後のページにも効く', r == 'ooooo', r); time.sleep(10)
    # 10分に3回まで。ここまでで3回使っている。
    b = [k for k, t in backs(d).items() if t.get('browserContextId') != ctx]; kill(d, b[0]); time.sleep(15); left = list(backs(d)); check(f'{used[0]}回目（{time.time() - t0:.0f}秒の間）は、読み直さずに止まる', not left, left)
    t = time.time(); view(f'{BASE}/first.html?name=crash-limit'); r = page('crash-limit', 40); check('止まった後も、ページは開ける', r and time.time() - t < 20, f'{r} {time.time() - t:.1f}秒')
    act = manage(d); print('  管理画面の一覧:', act('list'), flush=True); r = act('reload'); time.sleep(12); check('管理画面のボタンなら、読み直せる', backs(d), r)


def test_crashback(d):
    """裏にある間に終わらされ、前に戻した直後のページに効くかを繰り返す。回数の制限（10分に3回）にかからないよう、2回ごとにアプリを終わらせる。"""
    got = []
    for i in range(6):
        if i % 2 == 0: sh(f'am force-stop {P}'); time.sleep(2); view('about:blank'); time.sleep(20); adb('forward', '--remove-all'); d = connect()
        b = next(iter(backs(d))); p = renderer_pid(d, b); sh('input keyevent HOME'); time.sleep(4); sh(f'kill -9 {p}'); rest = (3, 25)[i // 2 % 2]; time.sleep(rest); gone = not backs(d)
        n = f'crashback{i}'; t = time.time(); view(f'{BASE}/t.html?name={n}'); r = marks(page(n, 60)); got.append((rest, gone, r, round(time.time() - t, 1))); time.sleep(8)
        n += 'b'; view(f'{BASE}/t.html?name={n}'); got[-1] += (marks(page(n, 60)),); print('  （裏にいた秒、裏で止まったまま、直後のページ、秒、次のページ）', got[-1], flush=True); time.sleep(3)
    for g in got: check('前に戻した直後のページ', g[1] and g[2] == 'ooooo' and g[4] == 'ooooo', g)


def test_crashoff(d):
    """落ちた直後に本人がオフにしたら、読み直さない。はじめからオフなら、何も起きない。"""
    time.sleep(10); act = manage(d); b = next(iter(backs(d))); act('list'); crash(d, b); time.sleep(.2); r = act('off'); time.sleep(12)
    check('落ちた直後にオフにすると、読み直さない', not backs(d), (r, list(backs(d)))); print('  一覧:', act('list'), flush=True)
    t = time.time(); view(f'{BASE}/t.html?name=crashoff'); r = marks(page('crashoff', 40)); check('そのときのページは、すぐ開く', r == 'xxxxx' and time.time() - t < 12, f'{r} {time.time() - t:.1f}秒')
    act = manage(d); r = act('on'); time.sleep(12); check('オンに戻せる', backs(d), r); view(f'{BASE}/t.html?name=crashon'); r = marks(page('crashon', 60)); check('戻した後のページ', r == 'ooooo', r)


def bounds(xml, pattern):
    """画面の部品の一覧から、文字かidが合う部品の中心を返す。"""
    for node in re.findall(r'<node [^>]*>', xml):
        if re.search(pattern, node):
            a, b, c, e = map(int, re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node).groups()); return (a + c) // 2, (b + e) // 2
    return None


def ui():
    """画面の部品の一覧。動きのある画面では取れないことがあり、前の物を読まないように消してから取る。"""
    for _ in range(5):
        x = sh('rm -f /sdcard/u.xml; uiautomator dump /sdcard/u.xml > /dev/null 2>&1; cat /sdcard/u.xml 2>/dev/null')
        if x: return x
        time.sleep(1)
    return ''


def menu_tap(pattern):
    """右上のメニューを開き、下へ送りながら項目を探して押す。見えた項目の名前も返す。"""
    at = bounds(ui(), r'id/menu_button"')
    if not at: return False, []
    sh(f'input tap {at[0]} {at[1]}'); time.sleep(2); seen = []; w, h = map(int, re.search(r'(\d+)x(\d+)', sh('wm size')).groups())
    for _ in range(6):
        x = ui(); seen += [t for t in re.findall(r'text="([^"]+)"', x) if t not in seen]; at = bounds(x, f'text="(?:{pattern})"')
        if at: sh(f'input tap {at[0]} {at[1]}'); time.sleep(3); return True, seen
        sh(f'input swipe {w // 2} {h * 3 // 4} {w // 2} {h // 3} 400'); time.sleep(1)
    sh('input keyevent BACK'); return False, seen


BLOCK = '画像や動画を読み込まない|Block images and videos'
def media(k): return sorted({r.split('?')[0][3:] for r in requests if r.startswith('/m/') and r.endswith('?' + k)})


def test_media(d):
    view(f'{BASE}/heavy.html?k=off'); check('止める前は全部届く', page('heavy-off') and len(media('off')) >= 14, media('off'))
    n = len(requests); view(f'{BASE}/m/direct.mp4?videooff'); time.sleep(6); print('止める前に動画のURLを直接開いたときの通信:', requests[n:], flush=True)
    view(f'{BASE}/heavy.html?k=switch'); page('heavy-switch'); n = len([r for r in requests if r.startswith('/heavy.html?k=switch')])
    done, seen = menu_tap(BLOCK); print('メニュー:', seen, flush=True); check('メニューに切り替えがある', done)
    if not done: shot('menu'); return
    check('切り替えると今のページを読み直す', wait(lambda: len([r for r in requests if r.startswith('/heavy.html?k=switch')]) > n, 20))
    view(f'{BASE}/heavy.html?k=on'); r = page('heavy-on'); check('止めた後は、画像、動画、音声、フォントが1つも届かない', r and media('on') == ['other.json'], media('on')); shot('media-on')
    tab = incognito_tab(d, d.targets())
    if tab: d.navigate(tab['targetId'], f'{BASE}/heavy.html?k=inc'); r = page('heavy-inc'); check('シークレットでも届かない', r and media('inc') == ['other.json'], media('inc'))
    view(f'{BASE}/m/direct.png?direct'); time.sleep(3); check('画像のURLを直接開くと届く', media('direct') == ['direct.png'], media('direct'))
    n = len(requests); view(f'{BASE}/m/direct.mp4?video'); time.sleep(6); check('動画のURLを直接開くと再生のための通信も届く', len([r for r in requests[n:] if 'direct.mp4' in r]) >= 2, requests[n:])
    t = d.call('Target.createTarget', {'url': f'chrome-extension://{UBO}/dashboard.html'})['targetId']; time.sleep(4)
    check('拡張機能のページの画像は出る', d.eval(t, "new Promise(r => { const i = new Image(); i.onload = () => r(true); i.onerror = () => r(false); i.src = '/img/icon_64.png'; })")); d.call('Target.closeTarget', {'targetId': t})
    view(f'{BASE}/heavy.html?k=again'); page('heavy-again'); done, _ = menu_tap(BLOCK); time.sleep(8)
    check('もう一度押すと元に戻る', done and len(media('again')) >= 14, media('again'))


def test_names(d):
    """夜間モードにして、このサイトだけの切り替えの名前を見る。"""
    view(f'{BASE}/t.html?name=names'); page('names'); done, _ = menu_tap('夜間モード|Night mode'); time.sleep(4); check('夜間モードを切り替えられる', done)
    found, seen = menu_tap('このサイトを暗くする|Darken this site'); check('このサイトだけの切り替えの名前', found and not {'Dark theme', 'ダークモード'} & set(seen), seen)
    menu_tap('夜間モード|Night mode')


def main():
    threading.Thread(target=ThreadingHTTPServer(('127.0.0.1', PORT), Server).serve_forever, daemon=True).start()
    adb('reverse', f'tcp:{PORT}', f'tcp:{PORT}'); view('about:blank'); time.sleep(10)
    which = sys.argv[2:] or ['setup', 'normal', 'press', 'incognito', 'reopen', 'window', 'media', 'names', 'cold', 'typed', 'late', 'devtools', 'codecs', 'crash', 'crashback', 'crashoff']
    for w in which:
        print(f'=== {w}', '端末の時刻', sh('date +%H:%M:%S'), flush=True)
        try: adb('forward', '--remove-all'); d = connect(); globals()['test_' + w](d)
        except Exception as e:
            check(f'{w}の途中で止まった', False, repr(e)[:400]); shot('error-' + w); print(''.join(traceback.format_tb(e.__traceback__)[-6:]), flush=True)
            try: dump(connect(), '止まった後')
            except Exception as e2: print(repr(e2)[:200])
            if w == 'setup': break      # フィルターを入れられないと、後の結果に意味がない
            if not pid(): view('about:blank'); time.sleep(12)
    shot('last')
    bad = [r for r in results if not r[1]]; print(f'=== まとめ: {len(results)}件中、不合格{len(bad)}件')
    for n, ok, detail in results: print('  ' + ('○' if ok else '×'), n)
    json.dump(results, open(f'{OUT}/results.json', 'w'), ensure_ascii=False, indent=1)
    log = [l for l in adb('logcat', '-d', timeout=120).splitlines() if re.search(r'FATAL|Fatal signal|AssertionError|DCHECK|Check failed|ActivityManager: Reason:|\(\d+\): .*backtrace|ANR in', l)]
    if any('ANR in' in l for l in log):
        full = adb('logcat', '-d', timeout=120).splitlines(); at = next(i for i, l in enumerate(full) if 'ANR in' in l); print('=== 応答なしの前後')
        near = [l for l in full[max(0, at - 1500):at + 60] if re.search(r'ANR|Reason|Choreographer|Skipped|Looper|InputDispatcher|not responding|Davey|chromium|cr_|WindowManager|lowmemory|Killing|input ', l)]; print('\n'.join(l[:230] for l in near[-70:]))
        print('=== 応答なしのときのメインスレッド'); print(sh('for f in $(ls -t /data/anr/* | head -2); do sed -n \'/^"main" prio/,/^$/p\' $f | head -70 | cut -c1-150; done'))
    print('=== 落ちた記録'); print('\n'.join(l[:240] for l in log[:40]))


main()
