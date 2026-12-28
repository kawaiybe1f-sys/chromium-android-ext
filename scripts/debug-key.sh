#!/usr/bin/env bash
# Chromiumのソースで公開されているデバッグ用の鍵を取る。誰でも使えるので、試験と、引き継ぎの記録を作るときだけに使う。 debug-key.sh <出力>
set -euo pipefail
curl -sSf --retry 3 "https://chromium.googlesource.com/chromium/src/+/refs/tags/162.0.8222.0/build/android/chromium-debug.keystore?format=TEXT" | base64 -d > "$1"
sha256sum "$1"
