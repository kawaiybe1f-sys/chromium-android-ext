"""NativeLinkの置き場から、コンパイル結果だけを取り出して持ち運べる形にする。入力のソースや道具は入れない。

  reapi_cache.py export <置き場> <出力先>   置き場は ac/content と cas/content を含むフォルダー
  reapi_cache.py import <出力先> <置き場>   NativeLinkを始める前に戻す
"""
import os, re, shutil, sys

def fields(b):                                             # protobufを読む（ActionResultに要る分だけ）
    i = 0
    def varint():
        nonlocal i
        n = s = 0
        while True:
            x = b[i]; i += 1; n |= (x & 127) << s; s += 7
            if x < 128: return n
    while i < len(b):
        k = varint(); t = k & 7
        if t == 0: yield k >> 3, varint()
        elif t == 2:
            n = varint(); yield k >> 3, b[i:i + n]; i += n
        elif t == 1: i += 8
        elif t == 5: i += 4
        else: raise ValueError("読めない形")

def digest(b):
    m = dict(fields(b)); return f"{m[1].decode()}-{m.get(2, 0)}" if 1 in m else None

def blobs(ar):                                             # 結果が指すファイル
    code = 0
    for k, v in fields(ar):
        if k == 2: yield from (digest(x) for n, x in fields(v) if n == 2)      # output_files
        elif k in (6, 8): yield digest(v)                                      # stdout, stderr
        elif k == 3: raise ValueError("フォルダーの出力は扱わない")
        elif k == 4: code = v
    if code: raise ValueError("失敗した結果")

def index(root):
    out = {}
    for sub in ("d2", "d"):
        p = f"{root}/content/{sub}"
        for f in os.listdir(p) if os.path.isdir(p) else []:
            m = re.match(r"([0-9a-f]{64}-\d+)", f)
            if m and m[1] not in out: out[m[1]] = f"{p}/{f}"
    return out

def link(a, b):
    try: os.link(a, b)
    except OSError: shutil.copyfile(a, b)

def export(src, dst):
    ac, cas = index(f"{src}/ac"), index(f"{src}/cas"); n = skip = size = 0; done = set()
    for s in ("ac", "cas"): os.makedirs(f"{dst}/{s}", exist_ok=True)
    for k, p in ac.items():
        try:
            need = {x for x in blobs(open(p, "rb").read()) if x and not x.endswith("-0")}
        except (ValueError, IndexError): skip += 1; continue
        if not need <= cas.keys(): skip += 1; continue
        for x in need - done: link(cas[x], f"{dst}/cas/{x}"); size += os.path.getsize(cas[x])
        done |= need; link(p, f"{dst}/ac/{k}"); n += 1
    print(f"結果 {n:,}件、ファイル {len(done):,}個、{size / 1e6:,.0f}MB。入れなかった結果 {skip:,}件")

def import_(src, dst):
    for s in ("ac", "cas"):
        os.makedirs(f"{dst}/{s}/content/d", exist_ok=True)
        fs = os.listdir(f"{src}/{s}") if os.path.isdir(f"{src}/{s}") else []
        for f in fs: link(f"{src}/{s}/{f}", f"{dst}/{s}/content/d/{f}")
        print(f"{s}: {len(fs):,}件を戻した")

{"export": export, "import": import_}[sys.argv[1]](*sys.argv[2:])
