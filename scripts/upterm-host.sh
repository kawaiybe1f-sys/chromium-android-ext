#!/usr/bin/env bash
# Uptermでランナーに直接入って作業するためのセッションを開く。
# 入れるのは .github/upterm-authorized-keys の鍵を持つ人だけ。
set -euo pipefail
v=v0.41.1
curl -sL "https://github.com/owenthereal/upterm/releases/download/$v/upterm_linux_amd64.tar.gz" | tar -xz -C /tmp upterm
echo "APK: $(find apk -name '*.apk' 2>/dev/null) / 画像: ${IMG:-} / ABI: ${ABI:-}"
exec /tmp/upterm host --accept --name muse-api25-7f3a --skip-host-key-check --authorized-keys .github/upterm-authorized-keys -- bash -l
