#!/usr/bin/env bash
# 当てるパッチを1か所に集める。 collect-patches.sh <設定の組（build-args）> <置き場>
# いつも: patches/（機能）と build-patches/（言語の切り替え。設定しなければ何も変わらない）。
# 名前に api25 を含む設定の組のときだけ: patches-api25/（Android 7.1向け）を、patches/ の後に当てる。
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."; profile="$1" d="$2"
mkdir -p "$d"; cp patches/*.patch build-patches/*.patch "$d/"
# 番号順に当てられるので、先頭の0を1に変えて（0089 → 1089）、patches/ の後、build-patches/（9001）の前に置く
if [[ "$profile" == *api25* ]]; then for f in patches-api25/0*.patch; do n="${f##*/}"; cp "$f" "$d/1${n:1}"; done; fi
