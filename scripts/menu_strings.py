"""2つのAPKで、指定した文字列を使うメソッドが並べるメニューの文字列を、出てくる順に書き出す。
  menu_strings.py <aapt2> <dexdump> <探す文字列> <APK>..."""
import difflib, os, re, subprocess, sys, tempfile, zipfile
aapt, dexdump, want = sys.argv[1:4]; res = []
for apk in sys.argv[4:]:
    val, cur = {}, None
    for l in subprocess.run([aapt, "dump", "resources", apk], capture_output=True, text=True, errors="replace").stdout.splitlines():
        m = re.search(r"resource (0x7f[0-9a-f]+) string/", l)
        if m or "resource 0x" in l: cur = m and m[1]
        elif cur and cur not in val:
            m = re.search(r'\(\) "(.*)"', l); 
            if m: val[cur] = m[1][:40]
    out = {}
    with tempfile.TemporaryDirectory() as d, zipfile.ZipFile(apk) as z:
        for n in z.namelist():
            if re.fullmatch(r"classes\d*\.dex", n):
                z.extract(n, d); me = None
                for l in subprocess.Popen([dexdump, "-d", f"{d}/{n}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace").stdout:
                    m = re.search(r"\|\[[0-9a-f]+\] (\S+?:\S+)", l)
                    if m: me = m[1]
                    m = re.search(r"\|([0-9a-f]{4,}): const\S* \S+ .*#(?:float \S+ // #)?(7f14[0-9a-f]{4})", l) or re.search(r"\|([0-9a-f]{4,}): const.*?(7f14[0-9a-f]{4})", l)
                    if m: out.setdefault(me, []).append(val.get("0x" + m[2], "0x" + m[2]))
    r = {k: v for k, v in out.items() if want in v}; res.append(r); print("==", os.path.basename(apk))
    for k, v in r.items(): print(k, len(v), "個:", " / ".join(v))
