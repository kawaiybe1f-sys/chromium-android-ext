"""できたAPKを作り直さずに、中の圧縮のしかただけを変えたAPKを作る。大きさの見積もりと動作の確認用。
  apk_squeeze.py measure <APK> <作業先>            種類・区画ごとに圧縮後の大きさを数える
  apk_squeeze.py repack  <APK> <出力> <lib|lib+dex>  ライブラリ（とdex）を圧縮し、展開して使う設定に変える
圧縮しない物: resources.arsc（圧縮するとインストールできない）と .pak（APKの中を直接読む）。
"""
import collections, os, re, struct, subprocess, sys, tempfile, zipfile, zlib
from concurrent.futures import ProcessPoolExecutor

EXTRACT = 0x010104EA                      # android:extractNativeLibs

def deflated(data):
    """7-Zipで強く縮めたときの大きさ（中身は普通のdeflateなので、Androidで読める）"""
    with tempfile.TemporaryDirectory() as d:
        open(d + "/f", "wb").write(data)
        subprocess.run(["7z", "a", "-tzip", "-mx=9", "-mfb=258", "-mpass=10", "-mmt=1", d + "/o.zip", d + "/f"], check=True, stdout=subprocess.DEVNULL)
        with zipfile.ZipFile(d + "/o.zip") as z: return z.infolist()[0].compress_size

def sizes(item):
    name, data = item
    z9 = len(zlib.compress(data, 9)); return name, len(data), z9, min(deflated(data), z9) if len(data) else 0

def manifest_flag(b, value=None):
    """バイナリのAndroidManifest.xmlの extractNativeLibs を読む、または書き換える"""
    b = bytearray(b); off = 8; ids = []
    while off < len(b):
        kind, head, size = struct.unpack_from("<HHI", b, off)
        if kind == 0x0180: ids = list(struct.unpack_from(f"<{(size - head) // 4}I", b, off + head))
        if kind == 0x0102:
            start, step, count = struct.unpack_from("<HHH", b, off + head + 8)
            for i in range(count):
                a = off + head + start + i * step; name = struct.unpack_from("<I", b, a + 4)[0]
                if name < len(ids) and ids[name] == EXTRACT:
                    if value is None: return struct.unpack_from("<I", b, a + 16)[0] != 0
                    struct.pack_into("<I", b, a + 16, 0xFFFFFFFF if value else 0); return bytes(b)
        off += size
    return None

def group(n):
    if n.startswith("lib/"): return "lib"
    if n.endswith(".dex"): return "dex"
    if n == "resources.arsc": return "arsc"
    if n.endswith(".pak"): return "言語のpak" if "locale" in n else "ほかのpak"
    return "res" if n.startswith("res/") else "その他"

def measure(apk, out):
    z = zipfile.ZipFile(apk); os.makedirs(out, exist_ok=True); jobs = []
    print("extractNativeLibs:", manifest_flag(z.read("AndroidManifest.xml")))
    pk = collections.defaultdict(lambda: [0, 0])
    for i in z.infolist():
        g = group(i.filename)
        if g in ("lib", "dex"): jobs.append((i.filename, z.read(i)))
        if g == "言語のpak":
            n = os.path.basename(i.filename)[:-4]
            m = re.search(r"_(FEMININE|MASCULINE|NEUTER)", n, re.I)
            k = "疑似言語" if re.match(r"(ar[-_]XB|en[-_]XA)", n) else (m.group(1) if m else "既定")
            pk[k][0] += 1; pk[k][1] += i.file_size
    print("言語のpak:", {k: (v[0], round(v[1] / 1e6, 2)) for k, v in pk.items()})
    for i in sorted((i for i in z.infolist() if group(i.filename) in ("ほかのpak", "その他")), key=lambda i: -i.compress_size)[:22]:
        print(f"  {i.file_size/1e6:7.2f} {i.compress_size/1e6:7.2f}MB {i.filename}")
    for n in [j[0] for j in jobs if j[0].startswith("lib/") and len(j[1]) > 3e6]:
        p = f"{out}/{os.path.basename(n)}"; open(p, "wb").write(z.read(n)); data = z.read(n)
        for l in subprocess.run(["readelf", "-SW", p], capture_output=True, text=True).stdout.splitlines():
            m = re.match(r"\s*\[\s*\d+\]\s+(\.\S+)\s+(\S+)\s+\S+\s+(\S+)\s+(\S+)", l)
            if m and m.group(2) != "NOBITS" and int(m.group(4), 16) > 2e5:
                o, s = int(m.group(3), 16), int(m.group(4), 16); jobs.append((f"{os.path.basename(n)} {m.group(1)}", data[o:o + s]))
    print("名前\t展開MB\tzlib9 MB\t7-Zip MB"); tot = collections.Counter()
    with ProcessPoolExecutor() as ex:
        for n, a, b, c in ex.map(sizes, sorted(jobs, key=lambda j: -len(j[1]))):
            if a > 1e5: print(f"{n}\t{a/1e6:.2f}\t{b/1e6:.2f}\t{c/1e6:.2f}")
            if " " not in n: tot[group(n)] += a; tot[group(n) + " zlib9"] += b; tot[group(n) + " 7-Zip"] += c
    print({k: round(v / 1e6, 2) for k, v in tot.items()})

def repack(apk, out, what):
    """圧縮する物だけ7-Zipで先に詰め、残りはそのまま入れる。位置合わせと署名はこの後で行う。"""
    z = zipfile.ZipFile(apk); d = tempfile.mkdtemp(); press = {"lib"} | ({"dex"} if "dex" in what else set())
    if os.path.exists(out): os.remove(out)
    for i in z.infolist():
        if group(i.filename) in press and i.file_size: z.extract(i, d)
    subprocess.run(["7z", "a", "-tzip", "-mx=9", "-mfb=258", "-mpass=10", os.path.abspath(out), "."], cwd=d, check=True, stdout=subprocess.DEVNULL)
    with zipfile.ZipFile(out, "a") as o:
        have = set(o.namelist())
        for i in z.infolist():
            if i.filename in have or re.match(r"META-INF/.*\.(SF|RSA|MF)$", i.filename): continue
            data = z.read(i)
            if i.filename == "AndroidManifest.xml":
                data = manifest_flag(data, True); assert data, "extractNativeLibsがない"
            # 展開して使う設定では、非圧縮のままの空のライブラリも置き場は問わない
            o.writestr(zipfile.ZipInfo(i.filename, (2009, 1, 1, 0, 0, 0)), data, i.compress_type, 9)

{"measure": lambda: measure(*sys.argv[2:4]), "repack": lambda: repack(*sys.argv[2:5])}[sys.argv[1]]()
