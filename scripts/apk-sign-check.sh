#!/usr/bin/env bash
# 署名した後のAPKを調べる。鍵は要らない。 apk-sign-check.sh <APK> <証明書の指紋> <fresh|carry>
set -euo pipefail
f="$1" want="$2" how="$3" d=32a2fc74d731105859e5a85df16d95f102d85b22099b8064c5d8915c61dad1e0; b=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1); r=$(mktemp); trap 'rm -f "$r"' EXIT
bad() { echo "署名の検査: 不合格。$1"; exit 1; }
"$b/apksigner" verify -v --print-certs "$f" > "$r" 2>&1 || { head -20 "$r"; bad "apksignerが認めない"; }
grep -E "^Verified using|Signer.*(DN|SHA-256 digest)" "$r" | grep -v "public key" || true
certs=$(sed -nE 's/.*certificate SHA-256 digest: ([0-9a-f]{64}).*/\1/p' "$r" | sort -u); [[ "$certs" == "$want" ]] || bad "証明書が登録した指紋と違う: $certs"
grep -q "v1 scheme (JAR signing): true" "$r" && bad "使わないはずのv1の署名がある"
if "$b/apksigner" lineage --in "$f" --print-certs > "$r" 2>&1; then
  grep -E "^Signer|SHA-256 digest|^Has|capabilit" "$r" | grep -v "public key"
  [[ "$how" == carry ]] || bad "引き継ぎの記録は付けないはずなのに、ある"
  [[ $(grep -c "certificate SHA-256 digest" "$r") == 2 ]] && grep -q "$d" "$r" || bad "引き継ぎの記録の中身が違う"
  # 最初に出る古い鍵の方で、許しているのはデータと権限の引き継ぎだけ
  [[ $(awk '/^Signer #2/{exit} /^Has/' "$r" | tr '\n' ' ') =~ ^Has\ installed\ data\ capability:\ true\ Has\ shared\ UID\ capability\ *:\ false\ Has\ permission\ capability\ *:\ true\ Has\ rollback\ capability\ *:\ false\ Has\ auth\ capability\ *:\ false\ $ ]] || bad "古い鍵に許している事が違う"
else
  [[ "$how" == fresh ]] || bad "引き継ぎの記録が無い"
  echo "引き継ぎの記録: なし"
fi
"$b/zipalign" -c -P 16 4 "$f" || bad "位置がそろっていない"
unzip -tq "$f" > /dev/null || bad "壊れている"
echo "署名の検査: 合格"
