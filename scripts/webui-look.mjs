// 作った chrome://extensions の画面を、普通の Chrome にスマホの幅で開いて、横にはみ出す所を調べる。
//   node webui-look.mjs <gen フォルダ> <幅...>
// chrome:// は開けないので、手元のサーバーで置き換える。拡張機能の情報は見本。
import http from 'node:http'; import fs from 'node:fs'; import path from 'node:path';
import {chromium} from 'playwright-core';
const [gen, ...widths] = process.argv.slice(2);
const E = path.join(gen, 'chrome/browser/resources/extensions'), R = path.join(gen, 'ui/webui/resources');
const words = k => k.replace(/([A-Z]+)/g, ' $1').toLowerCase();
const special = {textdirection: 'ltr', language: 'ja', loadTimeClasses: 'in-dev-mode', webuiRefresh2026: '', roundedIconsAttribute: '', webuiRoundedIconsAttribute: '', fontfamily: 'Roboto', fontsize: '81.25%', fontfamilyMd: 'Roboto', toolbarTitle: '拡張機能', title: '拡張機能', toolbarDevMode: 'デベロッパー モード', toolbarLoadUnpacked: 'パッケージ化されていない拡張機能を読み込む', toolbarInstallFromFile: 'ファイルから追加', toolbarPack: '拡張機能をパッケージ化', toolbarUpdateNow: '更新', itemDetails: '詳細', remove: '削除', itemRemove: '削除', itemErrors: 'エラー', itemSiteAccess: 'サイトへのアクセス', itemAllowOnFileUrls: 'ファイルの URL へのアクセスを許可する', itemAllowUserScripts: 'ユーザー スクリプトを許可する', userScriptInfoWarning: '警告: この拡張機能は、Google による審査を受けていないコードを実行できるようになります。', hostAccessOnClick: 'クリックされた場合のみ', hostAccessOnSpecificSites: '特定のサイト', hostAccessOnAllSites: 'すべてのサイト', shortcutScopeInChrome: 'Chrome 内', shortcutInputLabel: 'ショートカットを入力'};
const fix = t => t.replace(/\$i18n(?:Raw|Polymer)?\{(\w+)\}/g, (_, k) => k in special ? special[k] : words(k))
  .replace(/chrome:\/\/resources\//g, '/resources/').replace(/(['"(`])\/\/resources\//g, '$1/resources/').replace(/href="chrome:\/\/extensions"/, 'href="/"');
const type = {'.js': 'text/javascript', '.html': 'text/html', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const find = (rel, dirs) => dirs.map(d => path.join(d, rel)).find(f => fs.existsSync(f) && fs.statSync(f).isFile());
const missing = new Set();
const strings = () => {
  const src = fs.readdirSync(E, {recursive: true}).filter(f => f.endsWith('.js')).map(f => fs.readFileSync(path.join(E, f), 'utf8')).join('\n');
  const d = {}; for (const m of src.matchAll(/["'`]([a-z]\w{2,60})["'`]/g)) d[m[1]] = words(m[1]);
  for (const m of src.matchAll(/get(Boolean|String|StringF|Integer)\(\s*["'](\w+)["']/g)) d[m[2]] = m[1] == 'Boolean' ? ['inDevMode', 'showActivityLog', 'enableUserPermittedSites', 'enableEnhancedSiteControls', 'enableGlobalScopedShortcuts'].includes(m[2]) : m[1] == 'Integer' ? 0 : m[2] in special ? special[m[2]] : words(m[2]);
  return d;
};
http.createServer((q, r) => {
  const p = decodeURIComponent(new URL(q.url, 'http://x').pathname);
  if (p == '/strings.m.js' || p == '/resources/strings.m.js') { r.setHeader('content-type', 'text/javascript'); return r.end(`import {loadTimeData} from '/resources/js/load_time_data.js'; loadTimeData.data = ${JSON.stringify(strings())};`); }
  // 色の変更を受け取る部品はブラウザーとの通信が要るので、何もしないものにする。
  if (p.endsWith('/colors_css_updater.js')) { r.setHeader('content-type', 'text/javascript'); return r.end(`export const COLORS_CSS_SELECTOR = ''; export async function refreshColorCss() { return true; } export class ColorChangeUpdater { static forDocument() { return {start() {}, eventTarget: new EventTarget()}; } }`); }
  let f;
  if (p.startsWith('/resources/lit/')) f = find(path.basename(p), ['bundled', ''].map(x => path.join(gen, 'third_party/lit/v3_0', x)));
  if (!f && p.startsWith('/resources/')) { const s = p.slice(11), top = s.split('/')[0], sub = s.split('/').slice(0, 2).join('/'), rest = s.split('/').slice(1).join('/'), rest2 = s.split('/').slice(2).join('/');
    f = find(s, ['', 'tsc', 'preprocessed'].map(x => path.join(R, x))) || find(rest, ['tsc', 'bundled', 'preprocessed'].map(x => path.join(R, top, x))) || find(rest2, ['tsc', 'preprocessed'].map(x => path.join(R, sub, x))); }
  if (!f && !p.startsWith('/resources/')) f = find(p.slice(1), ['bundled', 'tsc', 'minified', 'preprocessed', ''].map(x => path.join(E, x))) || (path.extname(p) ? null : find('extensions.html', ['', 'preprocessed', 'entrypoints_with_importmap'].map(x => path.join(E, x))));
  if (!f) { if (!missing.has(p)) console.log('  ない: ' + p); missing.add(p); r.statusCode = 404; return r.end(); }
  r.setHeader('content-type', type[path.extname(f)] || 'application/octet-stream');
  const b = fs.readFileSync(f); r.end(['.js', '.html', '.css'].includes(path.extname(f)) ? fix(b.toString()) : b);
}).listen(8099);

const mock = () => {
  const long = 'https://very-long-host-name-for-testing.example.com/a/very/long/path/without/any/breaks/script.bundle.min.js';
  const info = (id, name, x) => ({commands: [{description: '選んだ文字を翻訳して新しいタブで開く', keybinding: 'Ctrl+Shift+Y', name: 'a', isActive: true, scope: 'CHROME', isExtensionAction: false}, {description: '拡張機能を有効にする', keybinding: '', name: 'b', isActive: false, scope: 'CHROME', isExtensionAction: true}],
    dependentExtensions: [{id, name}], description: '広告を止めて、ページを読みやすくします。'.repeat(3), disableReasons: {}, errorCollection: {isEnabled: true, isActive: true}, fileAccess: {isEnabled: true, isActive: false}, fileAccessPendingChange: true, homePage: {url: 'https://example.com', specified: true}, iconUrl: 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7', id, incognitoAccess: {isEnabled: true, isActive: false}, userScriptsAccess: {isEnabled: true, isActive: false}, incognitoAccessPendingChange: false, isolatedModeAccessControlledByPolicy: false,
    installWarnings: ['Unrecognized manifest key ' + long], isCommandRegistrationHandledExternally: false, location: 'UNPACKED', locationText: '', manifestErrors: [], manifestHomePageUrl: 'https://example.com', mustRemainInstalled: false, name, offlineEnabled: false, optionsPage: {openInTab: false, url: 'x'}, path: '/data/x', prettifiedPath: '/data/user/0/org.chromium.chrome/app_chrome/Default/Extensions/' + id + '/1.0_0',
    permissions: {simplePermissions: [{message: 'すべてのウェブサイト上にある自分の全データの読み取りと変更', submessages: ['x.example.com']}, {message: '閲覧履歴の読み取り', submessages: []}], runtimeHostPermissions: {hasAllHosts: false, hostAccess: 'ON_SPECIFIC_SITES', hosts: [{host: 'https://*.very-long-host-name-for-testing.example.com/*', granted: true}, {host: 'https://b.example/*', granted: false}]}},
    runtimeErrors: [{type: 'RUNTIME', extensionId: id, fromIncognito: false, source: `chrome-extension://${id}/background.js`, message: 'Uncaught (in promise) TypeError: Failed to fetch ' + long, id: 1, severity: 'ERROR', contextUrl: long, occurrences: 1, renderViewId: 1, renderProcessId: 1, canInspect: true, isServiceWorker: false, stackTrace: [{lineNumber: 1, columnNumber: 2, url: `chrome-extension://${id}/${'long'.repeat(20)}.js`, functionName: 'handler'}]}],
    runtimeWarnings: ['This extension may soon no longer be supported because it does not follow best practices.'], state: 'ENABLED', type: 'EXTENSION', updateUrl: '', userMayModify: true, version: '1.0.0', views: [{url: long, type: 'EXTENSION_SERVICE_WORKER_BACKGROUND', incognito: false, isIframe: false, renderProcessId: 1, renderViewId: 1}], webStoreUrl: 'https://chromewebstore.google.com/detail/x', showSafeBrowsingAllowlistWarning: true, showAccessRequestsInToolbar: true, pinnedToToolbar: true, isAffectedByMV2Deprecation: true, canUploadAsAccountExtension: false, canShowReviewPrompt: false, safetyCheckText: {panelString: 'x', detailString: 'この拡張機能はウェブストアで公開が終わっています。'}, ...x});
  const A = 'a'.repeat(32), B = 'b'.repeat(32), list = [info(A, '動作確認 V2 とても長い名前の拡張機能です', {}), info(B, 'uBlock Origin', {permissions: {simplePermissions: []}})];
  const res = {getExtensionsInfo: list, getExtensionInfo: list[0], getExtensionSize: '1.2 MB', getProfileConfiguration: {canLoadUnpacked: true, inDeveloperMode: true, isDeveloperModeControlledByPolicy: false, isIncognitoAvailable: true, isChildAccount: false, isMv2DeprecationNoticeDismissed: true, extensionsPinnedByDefault: true},
    getUserSiteSettings: {permittedSites: ['https://very-long-host-name-for-testing.example.com'], restrictedSites: ['https://b.example']}, getUserAndExtensionSitesByEtld: [{etldPlusOne: 'example.com', numExtensions: 2, sites: [{site: 'very-long-host-name-for-testing.example.com', siteSet: 'USER_PERMITTED', numExtensions: 1}, {site: '*.example.com', siteSet: 'EXTENSION_SPECIFIED', numExtensions: 1}]}],
    getMatchingExtensionsForSite: [], requestFileSource: {beforeHighlight: 'var a = 1;\n', highlight: 'fetch("' + long + '")', afterHighlight: '\nend();', title: 't', message: 'm'}, getExtensionActivities: {activities: [{activityType: 'api_call', apiCall: 'tabs.query', count: 3, extensionId: A, activityId: '1', pageUrl: long, args: '[]'}]}};
  const api = new Proxy({}, {get: (_, k) => /^on[A-Z]/.test(k) ? {addListener() {}, removeListener() {}} : /^[A-Z]/.test(k) ? new Proxy({}, {get: (_, v) => v}) : (...a) => { const cb = typeof a.at(-1) == 'function' ? a.pop() : null; const v = structuredClone(res[k]); cb && cb(v); return Promise.resolve(v); }});
  globalThis.chrome = new Proxy({}, {get: (_, k) => k == 'send' ? () => {} : k == 'timeTicks' ? undefined : api});
};
const A = 'a'.repeat(32), pages = {'一覧': '/', '詳細': '/?id=' + A, 'エラー': '/?errors=' + A, 'ショートカット': '/shortcuts', '活動の記録': '/?activity=' + A, 'サイトの権限': '/sitePermissions', 'サイトの権限(全部)': '/sitePermissions/allSites'};
const browser = await chromium.launch({executablePath: process.env.CHROME || '/usr/bin/google-chrome'});
let bad = 0;
if (process.env.TREE) for (const d of [E, path.join(gen, 'third_party/lit'), R]) console.log(d + '\n  ' + fs.readdirSync(d, {recursive: true}).filter(f => /\.(js|html|css)$/.test(f) && f.split('/').length < 5).slice(0, 40).join('\n  '));
for (const w of widths.map(Number)) for (const [name, url] of Object.entries(pages)) {
  const ctx = await browser.newContext({viewport: {width: w, height: 800}, deviceScaleFactor: 1, isMobile: true, hasTouch: true, locale: 'ja'});
  const page = await ctx.newPage(), err = []; page.on('pageerror', e => err.push((e.stack || String(e)).slice(0, 400).replace(/\s+/g, ' '))); page.on('console', m => m.type() == 'error' && err.push(m.text().slice(0, 200)));
  await page.addInitScript(mock); await page.goto('http://localhost:8099' + url, {waitUntil: 'commit'}); await page.waitForTimeout(1200);
  const look = () => Promise.race([new Promise(r => setTimeout(() => r({out: [], n: '応答なし'}), 8000)), page.evaluate(() => {
    const W = innerWidth, out = [], clipped = (e) => { for (let p = e; p; p = p.assignedSlot || p.parentElement || p.getRootNode().host) { const s = getComputedStyle(p); if (p != e && /auto|scroll|hidden/.test(s.overflowX) && p.id != 'container' && p.localName != 'body' && p.localName != 'html' && p.getBoundingClientRect().right <= W + 1) return true; } return false; };
    let n = 0; const walk = r => { for (const e of r.querySelectorAll('*')) { n++; const b = e.getBoundingClientRect(); if (b.width && b.height && getComputedStyle(e).visibility != 'hidden' && (b.right > W + 1 || b.left < -1) && !clipped(e) && !e.closest('cr-drawer') && e.getRootNode().host?.localName != 'cr-drawer') out.push(`${e.getRootNode().host?.localName || ''} ${e.localName}#${e.id}.${[...e.classList].join('.')} ${Math.round(b.left)}..${Math.round(b.right)}`); if (e.shadowRoot) walk(e.shadowRoot); } };
    walk(document); const m = document.querySelector('extensions-manager')?.shadowRoot, c = m?.querySelector('#container'); const v = m?.querySelector('.active');
    return {W, n, view: v?.localName, scroll: c && `${c.scrollWidth}/${c.clientWidth}`, out};
  })]);
  const show = async (label, i) => { const k = await look(); if (k.out.length || !k.view) bad++; console.log(`${w}px ${label}: 画面=${k.view} 要素=${k.n} 横幅=${k.scroll} はみ出し=${k.out.length}`); k.out.slice(0, 12).forEach(x => console.log('    ' + x)); if (err.length) console.log('    誤り: ' + [...new Set(err)].slice(0, 4).join(' | '));
    if (process.env.SHOT && w == Number(process.env.SHOT)) { const b = await page.screenshot({type: 'jpeg', quality: 40, timeout: 5000}).catch(() => Buffer.from('')); console.log(`SHOT ${i} ${b.toString('base64')}`); } };
  await show(name, name);
  if (name == 'エラー') { await page.locator('.error-item .start').first().click().catch(() => {}); await page.waitForTimeout(600); await show('エラー（開いた）', 'エラー開'); }
  if (name == '詳細') { await page.evaluate(() => { const c = document.querySelector('extensions-manager')?.shadowRoot?.querySelector('#container'); if (c) c.scrollTop = 900; }); await page.waitForTimeout(200); await show('詳細（下）', '詳細下'); }
  if (name == 'サイトの権限') { await page.locator('extensions-site-permissions-list #addSite').first().click({timeout: 2000}).catch(() => {}); await page.waitForTimeout(500); await show('サイトの権限（追加の窓）', '権限窓'); }
  await Promise.race([ctx.close(), new Promise(r => setTimeout(r, 3000))]);
}
if (missing.size) console.log('見つからないファイル: ' + [...missing].slice(0, 40).join(' '));
await browser.close(); console.log(bad ? `問題あり ${bad}` : '問題なし'); process.exit(bad ? 1 : 0);
