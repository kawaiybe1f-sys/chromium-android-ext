#!/usr/bin/env bash
# Uptermでランナーに直接入って作業するためのセッションを開く。
# 入れるのは .github/upterm-authorized-keys の鍵を持つ人だけ。
# 接続文字列は session.json に書き、ワークフローが成果物として上げる。
# 作業が終わったら /tmp/upterm-done を作ると、このステップが終わる。
set -euo pipefail
v=v0.41.1
curl -sL "https://github.com/owenthereal/upterm/releases/download/$v/upterm_linux_amd64.tar.gz" -o /tmp/upterm.tgz
echo "3007d4ce09e9f70a390e1b52e5a0b591fc9fa473196ca76d8f72b5f1cd723b31  /tmp/upterm.tgz" | sha256sum -c -
tar -xzf /tmp/upterm.tgz -C /tmp upterm
echo "APK: $(find apk -name '*.apk' 2>/dev/null) / 画像: ${IMG:-} / ABI: ${ABI:-}"
/tmp/upterm host --detach --accept --allow-exec --skip-host-key-check --output json \
  --authorized-keys .github/upterm-authorized-keys -- bash -l > session.json
cat session.json
# 終了条件: /tmp/upterm-done、開始から5時間15分、30分操作なし(/tmp/upterm-activityの更新で判定)
start=$(date +%s); touch /tmp/upterm-activity
grep -q upterm-activity ~/.bashrc 2>/dev/null || echo 'PROMPT_COMMAND="touch /tmp/upterm-activity"' >> ~/.bashrc
( while [[ ! -e /tmp/upterm-done ]]; do pgrep -f 'siso|ninja' >/dev/null && touch /tmp/upterm-activity; sleep 60; done ) &
while :; do
  [ -e /tmp/upterm-done ] && break
  now=$(date +%s); (( now - start >= 18900 )) && { echo "5時間15分で終了"; break; }
  last=$(stat -c %Y /tmp/upterm-activity 2>/dev/null || echo $start)
  (( now - last >= 1800 )) && { echo "30分操作なしで終了"; break; }
  sleep 10
done
touch /tmp/upterm-done
echo "Uptermセッション終了"
