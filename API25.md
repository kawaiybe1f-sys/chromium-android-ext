# Android 7.1（API 25）対応の方針

Chromium 162をAndroid 7.1で動かすための作業メモ。上流追従のしやすさを優先する。

## 原則

1. **最低APIはGN引数だけで下げる。** `build-args/debug-api25.gn` の
   `default_min_sdk_version = 25` が入口で、上流の `config.gni` や
   マニフェスト生成には手を入れない。NDKのAPIレベルも追随する。
2. **互換パッチは通常ビルドにも常時当てられる形にする。** API 25専用の
   パッチ置き場やWorkflow分岐は作らない。各パッチは
   `Build.VERSION.SDK_INT` 分岐や `#if __ANDROID_API__` で守り、
   API 29以降の挙動を変えない。これなら上流更新時の競合は
   拡張機能パッチと同じ列で一度に処理できる。
3. **古い実装の丸ごと巻き戻しはしない。** Chrome 119（Android 7最終）や
   138（Android 8/9最終）は参照元としてだけ使い、呼び出し箇所ごとに
   一番小さい対処（実行時分岐・機能無効化・動的解決）を選ぶ。
4. **機能単位でパッチを分ける。** 通知、GPU、メディアなど問題ごとに分け、
   上流が直した・不要になったパッチを個別に落とせるようにする。
   パッチのコミットメッセージには、なぜAPI 25で壊れるかと、
   API 29以降で挙動が変わらない理由を書く。
5. **Lint無効化で隠さない。** `disable_android_lint = true` はビルドを
   通すためで、API 26以降のJava API参照は別途監査し、新しい上流変更で
   増えたら分かるようにする。

## 進め方

1. `default_min_sdk_version=25` で `gn gen` とコンパイルを行い、
   エラーを実数で分類する（GN assert、NDKシンボル不足、Java参照）。
2. 起動に必要なものから直す。機能は落としてでもまず起動とページ表示。
3. APKの `minSdkVersion`、署名v2、ネイティブ参照シンボルを確認する。
4. Android 7.1実機（またはエミュレータ）で起動ログを取り、
   `NoSuchMethodError` などを潰す。
5. 拡張機能込みの通常パッチ列と合わせて確認する。

## 既知の壁

- Chrome 120でAndroid 7が、139でAndroid 8/9が切り捨てられ、
  旧分岐の削除が進んでいる。API 26〜29のAPIを無条件に呼ぶ箇所が
  起動時・機能使用時の失敗候補になる。
- `AHardwareBuffer` 系はAPI 26、`ASurfaceControl` 系はAPI 29から。
  API 25でコンパイルすれば未解決参照として表面化する。
- API 29でビルドした `.so` はELF TLSのためAndroid 7.1で読めないが、
  API 25で再コンパイルすればemutlsに切り替わる。
- AndroidXの標準最低APIは24なので、依存ライブラリは大半が障害にならない。
- 139以降でAPI 25を維持している既存フォークは見つかっていない。
  流用できるパッチ集はない前提で進める。

## 原則1の例外: 番号付きサンドボックスサービス

`bindIsolatedService`（同じサービス名＋instanceNameで別プロセス化）は
API 29で追加されたため、29未満では番号付きサービス
（`SandboxedProcessService0`〜`39`）を宣言し、固定数割り当て
（`FixedSizeAllocatorImpl`）でレンダラーを分けるしかない。
そのためマニフェスト生成に手を入れ、番号付きサービスを常時40個
宣言する（Chrome 119の値）。割り当て側は `SDK_INT < 29` のときだけ
固定数割り当てを使い、**API 29以降の割り当ては変わらない**。
GPUは特権サービス側の退避を残すため変えない。

## 既知の制限（ビルド1時点）

- 動画: 0088で、端末のデコーダーの映像をSurfaceTexture経由で受け取る
  （Chromium 139までの道。実機では未確認）。使えないときはソフトウェア
  デコードに回る。`--disable-features=MediaCodecVideoOnSurfaceTexture` で
  0087までと同じソフトウェアデコードに戻る。SurfaceViewへの直接表示は
  API 26未満では切ってある（DRM用を除く）。
- 音声: AAudioのOpenはAPI 26未満でfalseになる（0066）。別の出力に
  切り替わるか無音になるか未確認。
- 自動入力・PiP・TextClassifier・ContentCaptureなどAPI 26以降の
  機能は入口で切る方針（仕分け中）。

- DRM: API 29未満はHandler版リスナーで代える（セッション喪失通知のみ
  API 29以降）。鍵状態・期限・イベントは届く。
- ArCore shim: 115シンボルをdlsymで取り、取得失敗でもtrueを返すため
  7.1でも到達しうる。AR機能を使った場合に落ちる見込み。
- ANGLE/DawnのAHardwareBuffer系: Vulkan/AHB経路に入った場合に通る。
  0066の入口ガード外なので、GPU経路で当たれば個別に切る。
