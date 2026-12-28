#!/usr/bin/env bash
# できたAPKのライブラリとdexを強く圧縮し、位置をそろえる。 apk-squeeze.sh <APK> <出力> [lib|lib+dex] [test-key]
# できる物には署名がなく、そのままではスマホに入らない。専用の鍵での署名は apk-sign.yml で行う。
# test-key と書いたときだけ、仮想のスマホでの試験用に、誰でも使えるChromiumのデバッグ用の鍵で署名する。人には渡さない。
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; b=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1); t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
python3 -I "$here/apk_squeeze.py" repack "$1" "$t/a.apk" "${3:-lib+dex}"
"$b/zipalign" -f -P 16 4 "$t/a.apk" "$2"; "$b/zipalign" -c -P 16 4 "$2"
if [[ "${4:-}" == test-key ]]; then
  "$here/debug-key.sh" "$t/key"
  "$b/apksigner" sign --ks "$t/key" --ks-pass pass:chromium --ks-key-alias chromiumdebugkey --v1-signing-enabled false --v4-signing-enabled false "$2"
  "$b/apksigner" verify "$2"; echo "試験用: 公開のデバッグ用の鍵で署名した"
else
  echo "署名はしていない"
fi
echo "$(stat -c %s "$1") → $(stat -c %s "$2") バイト"
