"""APKに付いている署名の方式と、証明書のSHA-256を出す。 apk_sign_look.py <APK>"""
import hashlib, re, struct, sys, zipfile
p = sys.argv[1]; b = open(p, "rb").read(); e = b.rfind(b"PK\x05\x06"); cd, = struct.unpack_from("<I", b, e + 16)
v1 = [n for n in zipfile.ZipFile(p).namelist() if re.match(r"META-INF/[^/]+\.(RSA|DSA|EC|SF)$", n)]
names = {0x7109871a: "v2", 0xf05368c0: "v3", 0x1b93ad61: "v3.1"}; r = {"v1": bool(v1), "v2": False, "v3": False, "v3.1": False}
if b[cd - 16:cd] == b"APK Sig Block 42":
    n, = struct.unpack_from("<Q", b, cd - 24); i = cd - n
    while i < cd - 24:
        l, k = struct.unpack_from("<QI", b, i); v = b[i + 12:i + 8 + l]; i += 8 + l
        if k in names:
            r[names[k]] = True
            for m in re.finditer(rb"\x30\x82", v):
                c, = struct.unpack_from(">H", v, m.start() + 2); d = v[m.start():m.start() + 4 + c]
                if struct.unpack_from("<I", v, m.start() - 4)[0] == len(d): print(names[k], "証明書", hashlib.sha256(d).hexdigest()); break
print("署名の方式", r)
