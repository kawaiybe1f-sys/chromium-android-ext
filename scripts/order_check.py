"""orderfileが効いたかを、できた libchrome.so の名前の表で調べる。  order_check.py <なしの.so> <ありの.so> <orderfile>（どちらも lib.unstripped の物）"""
import bisect, mmap, re, struct, sys

def load(p):
    h = open(p, "rb"); m = mmap.mmap(h.fileno(), 0, access=mmap.ACCESS_READ); off, = struct.unpack_from("<Q", m, 0x28); n, ix = struct.unpack_from("<HH", m, 0x3c)
    s = [struct.unpack_from("<IIQQQQIIQQ", m, off + 64 * i) for i in range(n)]; nm = lambda x: m[s[ix][4] + x:m.find(b"\0", s[ix][4] + x)].decode()
    d = {nm(x[0]): (i, x) for i, x in enumerate(s)}; ti, t = d[".text"]; y, z = d[".symtab"][1], d[".strtab"][1]; names = m[z[4]:z[4] + z[5]]; f, amb = {}, set()
    for a, info, _, sec, v, sz in struct.iter_unpack("<IBBHQQ", m[y[4]:y[4] + y[5]]):
        if sec != ti or not a: continue
        if info & 15 == 2 and sz or info & 15 == 0 and names.startswith(b"v8_Default_embedded_blob_code_\0", a):
            k = names[a:names.find(b"\0", a)].decode()
            if f.setdefault(k, (v, sz))[0] != v: amb.add(k)
    return t[3], t[5], f, amb, {k: x[1][5] for k, x in d.items() if x[1][2] & 2 and x[1][1] != 8 and x[1][5] > 1e5}

def asc(v):                                            # 前から順に見て、番地が前より後ろに進んだ割合
    return 100 * sum(b > a for a, b in zip(v, v[1:])) / max(1, len(v) - 1)
def lis(v):                                            # 順番どおりに並んでいる最大の個数
    t = []
    for x in v:
        i = bisect.bisect_left(t, x); t[i:i + 1] = [x]
    return len(t)
def pages(r, z): return len({p for a, s in r for p in range(a // z, (a + max(s, 1) - 1) // z + 1)})

def main(a, b, o):
    want = list(dict.fromkeys(l.strip() for l in open(o) if l.strip())); A, B = load(a), load(b); print(f"orderfileの名前 {len(want)}個")
    for t, x in (("なし", A), ("あり", B)):
        ta, ts, f, amb, _ = x; base = {}
        for k in f: base.setdefault(re.sub(r"\.llvm\.\d+$", "", k), k)
        hit = [k for k in want if k in f and k not in amb]; near = [k for k in want if k not in f and k in base]; seen, pos = set(), []
        for k in hit:
            if f[k][0] not in seen: seen.add(f[k][0]); pos.append(f[k])
        adr = [p[0] for p in pos]; total = sum(p[1] for p in pos); s = sorted(adr)
        print(f"== {t}: .text {ts/1e6:.2f}MB、関数の名前 {len(f)}個（番地は {len({v[0] for v in f.values()})}か所）")
        print(f"  同じ名前がある {len(hit)}個（{100*len(hit)/len(want):.1f}%）、同じ名前が複数の番地にある {sum(k in amb for k in want)}個、.llvm.番号 が付いて名前が合わない {len(near)}個、どこにもない {len(want)-len(hit)-len(near)-sum(k in amb for k in want)}個")
        print(f"  合った関数 {len(pos)}か所、合計 {total/1e6:.2f}MB。順番どおりの割合: 隣どうし {asc(adr):.1f}%、全体で {100*lis(adr)/max(1,len(adr)):.1f}%")
        q = lambda p: (s[min(len(s) - 1, int(len(s) * p))] - ta) / 1e6
        print("  .textの先頭からの位置（MB）: " + "、".join(f"{int(p*100)}% {q(p):.2f}" for p in (0, .1, .25, .5, .75, .9, .95, .99, .999)))
        print("  合った関数が載るページ: " + "、".join(f"{z//1024}KB {pages(pos, z)}枚（詰めれば{-(-total//z)}枚）" for z in (4096, 16384, 65536)))
        if t == "あり": print("  .llvm.番号 の例", near[:5]); print("  ない名前の例", [k for k in want if k not in f and k not in base][:8]); 
    fa, fb = A[2], B[2]; c = [k for k in fa if k in fb and k not in A[3] and k not in B[3]]; o1 = sorted(c, key=lambda k: fa[k][0]); nxt = {k: n for k, n in zip(o1, o1[1:])}; o2 = sorted(c, key=lambda k: fb[k][0])
    print(f"両方にある関数 {len(c)}個（なしだけ {len(fa.keys()-fb.keys())}、ありだけ {len(fb.keys()-fa.keys())}）。次に来る関数が変わった物 {100*sum(nxt.get(x) != y for x, y in zip(o2, o2[1:]))/max(1,len(c)-1):.1f}%、大きさが変わった関数 {sum(fa[k][1] != fb[k][1] for k in c)}個")
    print("区画の大きさ（なし → あり）:", {k: (A[4].get(k, 0), B[4].get(k, 0)) for k in A[4].keys() | B[4].keys()})
main(*sys.argv[1:])
