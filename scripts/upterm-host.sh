#!/usr/bin/env bash
# Uptermでランナーに直接入って作業するためのセッションを開く。
# 入れるのは .github/upterm-authorized-keys の鍵を持つ人だけ。
# 接続文字列は session.json に書き、ワークフローが成果物として上げる。
# 作業が終わったら /tmp/upterm-done を作ると、このステップが終わる。
set -euo pipefail
v=v0.41.1
curl -sL "https://github.com/owenthereal/upterm/releases/download/$v/upterm_linux_amd64.tar.gz" | tar -xz -C /tmp upterm
echo "APK: $(find apk -name '*.apk' 2>/dev/null) / 画像: ${IMG:-} / ABI: ${ABI:-}"
/tmp/upterm host --detach --accept --allow-exec --skip-host-key-check --output json \
  --authorized-keys .github/upterm-authorized-keys -- bash -l > session.json
cat session.json
for i in $(seq 1 330); do [ -e /tmp/upterm-done ] && break; sleep 10; done
echo "Uptermセッション終了"
