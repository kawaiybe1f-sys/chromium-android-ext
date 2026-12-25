"""拡張機能入りのAPKを、動かさずに調べる。 apk_look.py <APK>"""
import re, sys, zipfile
z = zipfile.ZipFile(sys.argv[1]); s = {"lib": 0, "dex": 0, "言語のpak": 0, "resources.arsc": 0, "ほか": 0}; loc = []
for i in z.infolist():
    n = i.filename; k = "lib" if n.startswith("lib/") else "dex" if n.endswith(".dex") else n if n == "resources.arsc" else "言語のpak" if "locale" in n and n.endswith(".pak") else "ほか"
    s[k] += i.compress_size
    if k == "言語のpak": loc.append(n.split("/")[-1])
print({k: round(v / 1e6, 1) for k, v in s.items()}); print("言語:", sorted({re.sub(r"_(FEM|MASC|NEU).*|\.pak", "", n) for n in loc}))
lib = z.read(next(n for n in z.namelist() if n.endswith("/libchrome.so"))); dex = b"".join(z.read(n) for n in z.namelist() if n.endswith(".dex"))
for t in ("extension_service", "chrome-extension", "ExtensionSystem", "manifest_v2", "chrome://extensions", "extensionsPrivate", "developerPrivate", "browserAction", "webRequestBlocking", "declarativeNetRequest"): print(f"  libchrome.so に {t}: {lib.count(t.encode())}")
for t in ("ExtensionsToolbar", "ExtensionsMenu", "NightMode", "extensions_menu"): print(f"  dex に {t}: {dex.count(t.encode())}")
