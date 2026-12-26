#!/usr/bin/env python3
# 仮想のスマホに入れたAPKを、adbと開発者ツールの口から操作し、拡張機能の動きを確かめる。
#   ext_emu.py <結果の置き場> [試す項目...]
# 確かめるページは、このスクリプトが出す。ページの結果と、サーバーに届いた通信の両方を見る。
import json, os, re, subprocess, sys, threading, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import websocket

P, MAIN = 'org.chromium.chrome', 'com.google.android.apps.chrome.Main'
UBO = 'fkgkibajhfbepljeaefdnfnegdcjomkh'
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
PORT, BASE = 8000, 'http://localhost:8000'
FILTERS = 'localhost##+js(set, __ubt, true)\n/ubtblocked.js\nlocalhost##.ubtad\n'
requests, reports, results = [], {}, []

PAGE = '''<!DOCTYPE html><meta charset="utf-8"><title>%(name)s</title>
<script>window.early = window.__ubt === true;</script>
<script src="/ubtblocked.js?%(name)s"></script>
<meta name="viewport" content="width=device-width">
<h1>%(name)s</h1><div class="ubtad">AD</div><iframe srcdoc="<script>parent.inner = window.__ubt === true<\\/script>"></iframe>
<script>setTimeout(() => fetch('/report?name=%(name)s&early=' + early + '&late=' + (window.__ubt === true) +
  '&inner=' + window.inner + '&net=' + (window.blockedRan !== true) +
  '&cosmetic=' + (getComputedStyle(document.querySelector('.ubtad')).display === 'none')), 2500)</script>'''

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


class Server(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query))
        requests.append(self.path); kind, body = 'text/html; charset=utf-8', ''
        if u.path == '/t.html': body = PAGE % {'name': q.get('name', 'x')}
        elif u.path == '/video.html': body = VIDEO % ()
        elif u.path == '/ubtblocked.js': kind, body = 'text/javascript', 'window.blockedRan = true;'
        elif u.path == '/report': reports.setdefault(q.pop('name'), []).append(q)
        self.send_response(200); self.send_header('Content-Type', kind); self.send_header('Cache-Control', 'no-store')
        self.end_headers(); self.wfile.write(body.encode())

    def log_message(self, *a): pass


def adb(*a, timeout=60):
    try: return subprocess.run(['adb', *a], capture_output=True, text=True, timeout=timeout).stdout.strip()
    except subprocess.TimeoutExpired: return ''


def sh(cmd, **k): return adb('shell', cmd, **k)
def pid(): return sh(f'pidof {P}').split(' ')[0]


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
    t = d.call('Target.createTarget', {'url': f'chrome-extension://{UBO}/dashboard.html#about.html'})['targetId']
    if not wait(lambda: d.eval(t, "typeof vAPI === 'object' && !!vAPI.messaging"), 40):
        raise RuntimeError('uBlockのページが開かない')
    return t


def ready(d, t):
    return wait(lambda: d.eval(t, "vAPI.messaging.send('dashboard', {what: 'readyToFilter'})"), 180, 2)


def dump(d, label):
    ts = d.targets()
    print(f'--- 対象の一覧（{label}）', flush=True)
    for t in ts: print('  ', t['type'], t.get('browserContextId', '')[:6], t['url'][:90], flush=True)
    return ts


def test_setup(d):
    t = dashboard(d); check('uBlockが同梱されて動く', ready(d, t))
    print('設定:', d.eval(t, "(async()=>{ await vAPI.messaging.send('dashboard', {what:'writeUserFilters', content:" + json.dumps(FILTERS) +
          ", enabled:true, trusted:true}); await vAPI.messaging.send('dashboard', {what:'reloadAllFilters'});"
          " return new Promise(r => chrome.extension.isAllowedIncognitoAccess(r)); })()"), '（シークレットの許可）', flush=True)
    time.sleep(5); d.call('Target.closeTarget', {'targetId': t})


def test_normal(d):
    for i in range(2):
        view(f'{BASE}/t.html?name=normal{i}'); r = page(f'normal{i}'); check(f'ふつうのタブ {i + 1}回目', good(r), r)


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
    sh('uiautomator dump /sdcard/u.xml'); x = sh('cat /sdcard/u.xml')
    check('シークレットのツールバーに拡張機能のボタンがある', re.search(r'extensions_menu_button', x))
    m = re.search(r'extensions_menu_button"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x)
    if m:
        a, b, c, e = map(int, m.groups()); sh(f'input tap {(a + c) // 2} {(b + e) // 2}'); time.sleep(4); shot('incognito-menu')
        sh('uiautomator dump /sdcard/u.xml'); check('シークレットの拡張機能メニューにuBlockが出る', 'uBlock' in sh('cat /sdcard/u.xml'))
        sh('input keyevent BACK'); time.sleep(2)


def test_window(d):
    for inc in ('false', 'true'):
        before = pid(); t = dashboard(d)
        r = None
        try: r = d.eval(t, "new Promise(r => { setTimeout(() => r('返事なし'), 20000); chrome.windows.create({incognito: " + inc + f", url: '{BASE}/t.html?name=window{inc}'"
                        "}, w => r(JSON.stringify([w && w.id, w && w.incognito, chrome.runtime.lastError && chrome.runtime.lastError.message]))); })")
        except Exception as e: r = f'例外 {e}'[:200]
        time.sleep(3); alive = pid() == before
        check(f'windows.create(incognito:{inc})で落ちない', alive, r)
        if not alive: view('about:blank'); time.sleep(8); d = connect()
    return d


def cold(name, start, reps=3):
    """完全に終了してから、start(ページのURL)で開く。"""
    for i in range(reps):
        n = f'{name}{i}'; time.sleep(3); sh(f'am force-stop {P}'); time.sleep(2); t0 = time.time(); start(f'{BASE}/t.html?name={n}')
        r = page(n, 90); check(f'完全終了の後の最初の読み込み（{name}） {i + 1}回目', good(r), f'{r} {time.time() - t0:.1f}秒')


def typed(url):
    sh(f'am start -W -n {P}/{MAIN} -a android.intent.action.MAIN -c android.intent.category.LAUNCHER')
    def bar():
        sh('uiautomator dump /sdcard/u.xml'); return re.search(r'(?:url_bar|search_box_text)"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', sh('cat /sdcard/u.xml'))
    m = wait(bar, 30, 0)
    if not m: shot('typed-fail'); return
    a, b, c, e = map(int, m.groups()); sh(f'input tap {(a + c) // 2} {(b + e) // 2}'); time.sleep(1)
    sh("input text '" + url.replace('&', '\\&') + "'"); sh('input keyevent ENTER')


def restored(name, reps=3):
    n = f'restored-{name}'; view(f'{BASE}/t.html?name={n}'); page(n)
    for i in range(reps):
        time.sleep(6); have = len(reports.get(n, [])); sh('input keyevent HOME'); time.sleep(3); sh(f'am force-stop {P}'); time.sleep(2)
        sh(f'am start -W -n {P}/{MAIN} -a android.intent.action.MAIN -c android.intent.category.LAUNCHER')
        r = page(n, 90, have + 1); check(f'完全終了の後に戻ったタブ {i + 1}回目', good(r), r)


def test_cold(d):
    cold('外からのリンク', view); restored('a'); cold('アドレスバー', typed)


def test_press(d):
    view(f'{BASE}/video.html'); t = wait(lambda: next((t for t in d.targets() if t['url'].endswith('/video.html')), None), 30)
    if not t: return check('動画のページが開く', False)
    time.sleep(3); info = d.eval(t['targetId'], "[outerWidth, innerWidth, devicePixelRatio, outerHeight - innerHeight].join()"); print('画面:', info)
    sh('uiautomator dump /sdcard/u.xml'); size = re.search(r'(\d+)x(\d+)', sh('wm size')); w = int(size[1]); ratio = float(info.split(',')[2])
    top = re.search(r'control_container"[^>]*bounds="\[\d+,\d+\]\[\d+,(\d+)\]"', sh('cat /sdcard/u.xml')); top = int(top[1]) if top else 250
    for name, y, menu in (('重なった要素', 125, False), ('動画そのもの', 375, True)):
        d.eval(t['targetId'], 'seen.length = 0'); py = int(top + y * ratio)
        sh(f'input swipe {w // 2} {py} {w // 2} {py} 2500'); time.sleep(1); seen = d.eval(t['targetId'], 'seen.join()'); shot('press-' + ('video' if menu else 'over'))
        check(f'{name}の長押しで{"メニューが出る" if menu else "指が切られない"}', ('pointercancel' in seen) == menu, seen)
        sh('input keyevent BACK') if 'pointercancel' in seen else None; time.sleep(2)


def main():
    threading.Thread(target=ThreadingHTTPServer(('127.0.0.1', PORT), Server).serve_forever, daemon=True).start()
    adb('reverse', f'tcp:{PORT}', f'tcp:{PORT}'); view('about:blank'); time.sleep(10); d = connect()
    which = sys.argv[2:] or ['setup', 'normal', 'press', 'incognito', 'window', 'cold']
    for w in which:
        print(f'=== {w}', flush=True)
        try: d = globals()['test_' + w](d) or d
        except Exception as e:
            check(f'{w}の途中で止まった', False, repr(e)[:400]); shot('error-' + w)
            if not pid(): view('about:blank'); time.sleep(8)
            try: d = connect()
            except Exception as e2: print('つなぎ直せない', e2); break
    shot('last')
    bad = [r for r in results if not r[1]]; print(f'=== まとめ: {len(results)}件中、不合格{len(bad)}件')
    for n, ok, detail in results: print('  ' + ('○' if ok else '×'), n)
    json.dump(results, open(f'{OUT}/results.json', 'w'), ensure_ascii=False, indent=1)
    log = [l for l in adb('logcat', '-d', timeout=120).splitlines() if re.search(r'FATAL|Fatal signal|AssertionError|DCHECK|Check failed|\(\d+\): .*backtrace|ANR in', l)]
    print('=== 落ちた記録'); print('\n'.join(l[:240] for l in log[:40]))


main()
