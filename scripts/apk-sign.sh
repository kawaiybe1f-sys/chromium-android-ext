#!/usr/bin/env bash
# できたAPKを、専用の鍵で署名し直す。中身は変えない。 apk-sign.sh <APK> <出力> [fresh|carry] [デバッグ用の鍵のファイル]
#   fresh  専用の鍵だけで署名する。初めて入れるスマホと、もう専用の鍵に切り替えたスマホ用。
#   carry  公開のデバッグ用の鍵からの引き継ぎの記録を付ける。古いアプリのデータを残して上書きできる。Android 9以上だけが対象のAPKで使える。
# 環境変数: KEYSTORE_B64（鍵のファイルのBase64）、KEYSTORE_PASSWORD、CERT_SHA256（証明書の指紋。公開してよい）
# どれかが無いとき、鍵が違うとき、デバッグ用の鍵のときは、何も作らずに失敗する。デバッグ用の鍵で代わりに署名することはない。
set -euo pipefail; set +x; umask 077
stop() { echo "::error::$1"; exit 1; }
in="$1" out="$2" how="${3:-fresh}" old="${4:-}"; me="${KEY_ALIAS:-release}"
DEBUG_CERT=32a2fc74d731105859e5a85df16d95f102d85b22099b8064c5d8915c61dad1e0      # 誰でも使える、Chromiumのデバッグ用の鍵の証明書
[[ -n "${KEYSTORE_B64:-}" ]] || stop "鍵（KEYSTORE_B64）が登録されていないので、署名しない"
[[ -n "${KEYSTORE_PASSWORD:-}" ]] || stop "パスワード（KEYSTORE_PASSWORD）が登録されていないので、署名しない"
want=$(tr -d ' :\r\n' <<< "${CERT_SHA256:-}" | tr 'A-F' 'a-f'); [[ "$want" =~ ^[0-9a-f]{64}$ ]] || stop "証明書の指紋（signing/cert-sha256.txt）が無いか、形が違うので、署名しない"
[[ "$want" != "$DEBUG_CERT" ]] || stop "指紋が公開のデバッグ用の鍵の物なので、署名しない"
[[ "$how" == fresh || "$how" == carry ]] || stop "署名のしかたは fresh か carry"
[[ ! -e "$out" ]] || stop "出力の $out がもうある"
b=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1)
# 鍵はメモリーの上だけに置き、終わったら消す
t=$(mktemp -d -p /dev/shm); trap 'rm -rf "$t"; [[ -z "${ok:-}" ]] && rm -f "$out"' EXIT
printf %s "$KEYSTORE_B64" | tr -d ' \r\n' | base64 -d > "$t/key" 2> /dev/null || stop "KEYSTORE_B64をBase64として読めない"
unset KEYSTORE_B64
min=$("$b/aapt2" dump badging "$in" | sed -nE "s/^(minSdkVersion|sdkVersion):'([0-9]+)'.*/\2/p" | head -1); [[ "$min" =~ ^[0-9]+$ ]] || stop "APKの対象のAndroidを読めない"
(( min >= 24 )) || stop "Android 7.0より前も対象のAPKには、まだ対応していない"
v2=false; (( min >= 28 )) || v2=true      # Android 9より前は方式v3を読めないので、v2でも署名する
new=(--ks "$t/key" --ks-type PKCS12 --ks-key-alias "$me" --ks-pass env:KEYSTORE_PASSWORD)
opt=(--v1-signing-enabled false --v2-signing-enabled $v2 --v3-signing-enabled true --v4-signing-enabled false --in "$in" --out "$out")
if [[ "$how" == carry ]]; then
  # Android 9より前が対象に入ると、apksignerは古い鍵（公開の鍵）でも署名してしまう
  (( min >= 28 )) || stop "Android 9より前も対象のAPKでは、引き継ぎを使えない（公開の鍵の署名が残る）"
  [[ -f "$old" ]] || stop "デバッグ用の鍵のファイルが無い"
  pub=(--ks "$old" --ks-key-alias chromiumdebugkey --ks-pass pass:chromium)
  # 古い鍵に許すのは、入っているアプリのデータの引き継ぎと、アプリが決めた権限の引き継ぎだけ。古い鍵への後戻りなどは許さない。
  # 権限の方は、許さないとスマホが上書きを断る（INSTALL_FAILED_DUPLICATE_PERMISSION）。許している間は、公開の鍵の別アプリにも権限が渡るので、続けてfreshの版を入れて終わらせる。
  "$b/apksigner" rotate --out "$t/lineage" --old-signer "${pub[@]}" --set-installed-data true --set-shared-uid false --set-permission true --set-rollback false --set-auth false --new-signer "${new[@]}" || stop "引き継ぎの記録を作れない（鍵かパスワードが違う見込み）"
  "$b/apksigner" sign "${pub[@]}" --next-signer "${new[@]}" --lineage "$t/lineage" --rotation-min-sdk-version 28 "${opt[@]}" || stop "署名できない"
else
  "$b/apksigner" sign "${new[@]}" "${opt[@]}" || stop "署名できない（鍵かパスワードが違う見込み）"
fi
rm -rf "$t"; unset KEYSTORE_PASSWORD
"$(dirname "$0")/apk-sign-check.sh" "$out" "$want" "$how" || stop "署名した後の検査に合格しない"
ok=1; chmod 644 "$out"
