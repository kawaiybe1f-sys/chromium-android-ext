#!/usr/bin/env python3
"""APKに、決めた版のuBlock Originが変更なしで入っているかを見る。

  ublock-in-apk.py <APK> <version.json（ソースの third_party/ublock_origin/ にある）>
"""
import hashlib
import json
import sys
import zipfile

apk, version = sys.argv[1:]
info = json.load(open(version, encoding='utf-8'))
with zipfile.ZipFile(apk) as z:
    names = [n for n in z.namelist() if n.endswith('ublock_origin.crx')]
    if names != ['assets/ublock_origin.crx']:
        sys.exit(f'uBlock Originが見つからない: {names}')
    entry = z.getinfo(names[0])
    if entry.compress_type != zipfile.ZIP_STORED:
        sys.exit('圧縮されていて、アプリから読めない')
    if hashlib.sha256(z.read(entry)).hexdigest() != info['sha256']:
        sys.exit('SHA-256が決めた値と違う')
print(f'uBlock Origin {info["tag"]}: 入っている（{entry.file_size}バイト、SHA-256一致）')
