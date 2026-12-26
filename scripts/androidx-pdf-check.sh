#!/usr/bin/env bash
# 162のDEPSが指すandroidxの部品から、PDFの分がAndroidのどの版まで動く作りかを調べる。
# 使い方: androidx-pdf-check.sh <DEPSにあるCIPDの版> <作業フォルダ（空のもの）>
set -euo pipefail
ver="$1" w="$2"; mkdir -p "$w"
git clone -q --depth 1 https://chromium.googlesource.com/chromium/tools/depot_tools.git "$w/depot_tools"
export DEPOT_TOOLS_UPDATE=0 DEPOT_TOOLS_METRICS=0
printf 'chromium/third_party/androidx %s\n' "$ver" > "$w/ensure.txt"
"$w/depot_tools/cipd" ensure -root "$w/ax" -ensure-file "$w/ensure.txt" -log-level warning
for n in pdf_core pdf_document_service pdf_viewer pdf_viewer_fragment pdf_ink; do
  a="$w/ax/libs/androidx_pdf_$n"; a=$(ls "$a"/*.aar | head -1); d="$w/x/$n"; mkdir -p "$d/c"
  unzip -q "$a" -d "$d"; unzip -q "$d/classes.jar" -d "$d/c"
  echo "== $n $(stat -c %s "$a") $(sha256sum "$a" | cut -c1-16) クラス$(find "$d/c" -name '*.class' | wc -l)"
  grep -aoE 'minSdkVersion="[0-9]+"|<service[^>]*|isolatedProcess="[a-z]+"' "$d/AndroidManifest.xml" || true
done
echo "== 古い版向けの部品"; find "$w/x" -name '*Compat*Adapter*.class' -o -name 'PdfFeature*.class' | sed "s|$w/x/||"
j() { javap -p -c -cp "$w/x/$1/c" "$2"; }
echo "== PdfDocumentRendererFactoryImpl"; j pdf_document_service androidx.pdf.adapter.PdfDocumentRendererFactoryImpl
echo "== isFeatureSupported"; j pdf_document_service androidx.pdf.SandboxedPdfDocument | awk '/isFeatureSupported\(/{p=1} p{print} p&&/^$/{exit}'
echo "== 機能を調べてから呼ぶ所、Androidの版を見ている所"
for n in pdf_core pdf_document_service pdf_viewer pdf_viewer_fragment pdf_ink; do
  (cd "$w/x/$n/c"; find . -name '*.class' | sort | xargs javap -p -c 2>/dev/null) | awk -v n="$n" '
    /^(public |final |abstract |class |interface )/ && /\{$/ {c=$0; sub(/ (extends|implements) .*/,"",c); sub(/ \{$/,"",c)}
    /^  [a-z].*;$/ {m=$0}
    /isFeatureSupported/ {print n" | "c" | "m" | isFeatureSupported"}
    /SDK_INT|SdkExtensions.getExtensionVersion/ {k=3; h=$0; sub(/.*\/\/ /,"",h); s=""}
    k>0 {if ($0 ~ /bipush|sipush|const/) {s=s" "$2" "$3; } k--; if (k==0) print n" | "c" | "m" | "h" |"s}'
done
echo "== 差し替えの候補になる部品"
for c in PdfDocumentRenderer 'PdfDocumentRenderer$DefaultImpls' PdfPage PdfPageCache RendererClosedException PdfPageCompatAdapter; do javap -p -v -cp "$w/x/pdf_document_service/c" "androidx.pdf.adapter.$c" 2>/dev/null | grep -E '^  [a-z].*\);$|^  [a-z].*;$|^(public|final|abstract|class|interface)' || true; done
echo "== PdfRendererCompatAdapter"; j pdf_document_service androidx.pdf.adapter.PdfRendererCompatAdapter
echo "== getPageInfo"; j pdf_document_service androidx.pdf.service.PdfDocumentRemoteImpl | awk '/getPageDimensions/{p=1} p{print} p&&/^$/{exit}'
