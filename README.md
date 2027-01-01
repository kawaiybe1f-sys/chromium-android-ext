# Chromium for Android ビルド手順（案）

変更なしのChromium 162.0.8222.0から、arm64用の `ChromePublic.apk` を作るための手順です。
GitHub Actionsの標準ランナー（4 CPU、16 GB）で、時間制限の前に途中経過を保存し、次のジョブで続けます。

- 実行: Actions タブの **build stock 162** を手動で始めます。自動では動きません。
- 記録: 段階ごとの容量は、実行の概要と `logs-*` に残ります。
- 続き: 10段で終わらなければ、実行番号と `state-10` を入れて始め直します。途中経過の保存は3日間です。
- 署名: 配るAPKは専用の鍵で署名します。鍵の作り方、登録、署名のしかたは [docs/signing.md](docs/signing.md) にあります。
- Android 7.1: 32ビットARM向けの版の方針、パッチの置き場所、署名は [API25.md](API25.md) にあります。

Chromium本体での動作はまだ確認していません。これはGoogleやKiwi Browserの公式の物ではありません。
