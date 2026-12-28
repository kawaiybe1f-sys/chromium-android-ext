# 専用の鍵での署名

配るAPKは、このリポジトリの持ち主だけが持つ鍵で署名する。以前の版は、Chromiumのソースで公開されているデバッグ用の鍵で署名していた。

- 鍵のファイルとパスワードは、持ち主が自分のパソコンで作り、GitHubの環境（Environment）`signing` に登録する。会話、コミット、Issueには書かない。
- 鍵を使うのは `apk-sign.yml` の「署名する」の1工程だけ。mainから手で動かしたときだけ動く。プルリクエストやpushでは動かない。
- 鍵が登録されていないとき、鍵が違うときは、何も作らずに失敗する。デバッグ用の鍵で代わりに署名することはない。
- `signing/cert-sha256.txt` の指紋は、公開してよい値。署名のたびに、できたAPKの証明書と比べる。

## 1. 鍵を作る（パソコンで1回だけ）

JDK（`keytool`）が要る。無ければ、Windowsは `winget install Microsoft.OpenJDK.21`（入れた後にPowerShellを開き直す）、macOSは `brew install openjdk@21`（`keytool` は `$(brew --prefix openjdk@21)/bin/keytool` にある）、Ubuntuは `sudo apt install openjdk-21-jre-headless`。

パスワードは、先にパスワード管理ソフトで作っておく（英数字だけ、24文字以上）。次のコマンドは、Windows（PowerShell）、macOS、Linuxで同じ。リポジトリの写しの中では動かさない。

```
mkdir chromium-key
cd chromium-key
keytool -genkeypair -keystore release.p12 -storetype PKCS12 -alias release -keyalg RSA -keysize 4096 -sigalg SHA256withRSA -validity 36500 -dname "CN=chromium-android-ext"
```

`CN=` の名前は、できたAPKから誰でも読める。本名やメールアドレスは書かない。

指紋を見る。`SHA256:` の行だけが、公開してよい値。

```
keytool -list -v -keystore release.p12 -alias release
```

## 2. バックアップ

`release.p12` を、パソコンのほかに2か所（例: USBメモリーと、パスワード管理ソフトの添付ファイル）に置く。パスワードは、鍵のファイルとは別にも控える。

鍵かパスワードをなくすと、同じアプリへの上書きの更新は二度と作れない。GitHubに登録したシークレットは、後から読み出せないので、バックアップにはならない。鍵が漏れたら、他人が上書きの更新を作れる。

## 3. GitHubに登録する

リポジトリの Settings → Environments → New environment で `signing` を作る。

1. **Deployment branches and tags** を **Selected branches and tags** にして、`main` を足す。ほかの枝からは鍵を読めなくなる。
2. **Required reviewers** に自分を足す（すすめる）。署名のたびに、自分が画面で承認するまで鍵は渡らない。**Prevent self-review** は付けない。
3. **Environment secrets** に、`KEYSTORE_PASSWORD`（パスワード）と `KEYSTORE_B64`（下で写した値）を足す。Repository secrets ではなく、Environment secrets の方に入れる。

`KEYSTORE_B64` の値をクリップボードに写す。画面には出さない。

Windows（PowerShell）:

```
[Convert]::ToBase64String([IO.File]::ReadAllBytes("$PWD\release.p12")) | Set-Clipboard
```

macOS:

```
base64 -i release.p12 | tr -d '\n' | pbcopy
```

Linux:

```
base64 -w0 release.p12 | xclip -selection clipboard
```

登録したら、ほかの文字をコピーしてクリップボードを上書きする。Windowsで履歴（Win+V）を使っているなら、履歴からも消す。

最後に、1で見た指紋（`SHA256:` の行）を `signing/cert-sha256.txt` に書いて、mainに入れる。Claudeに頼むなら、この行だけを伝える。鍵のファイル、パスワード、Base64の値は伝えない。

## 4. 署名する

1. `apk-one.yml`（release）や `apk-dist.yml` が、署名のない `ChromePublic-unsigned-…` を作る。このままではスマホに入らない。
2. Actions の **apk sign** を、mainで動かす。`run_id` と `artifact` に、1の実行の番号と成果物の名前を入れる。
3. 承認すると、`ChromePublic-signed-…` ができる。

`how` の選び方:

- `fresh`: 専用の鍵だけで署名する。ふだんはこれ。Android 7.0以上。
- `carry`: 公開の鍵の版の上に、データを残して入れるときだけに使う。対象がAndroid 9以上だけのAPKで使える。

### 公開の鍵の版からの切り替え（スマホごとに1回）

1. `carry` の版を、アンインストールせずに上書きで入れる。
2. 続けて、同じAPKを `fresh` で署名した版を上書きで入れる。

2までで、公開の鍵で作ったAPKは上書きで入らなくなり、データは残る。1だけでも上書きは防げるが、公開の鍵で署名した別のアプリが、このアプリの決めた権限（signature）を受け取れる状態が残る。この権限の引き継ぎを外した `carry` は、スマホが断る（INSTALL_FAILED_DUPLICATE_PERMISSION）ので作れない。2を入れると、渡っていた権限も取り上げられる。

アンインストールしてから `fresh` の版を入れてもよい。その場合、アプリのデータは全部消える。

### Android 7.1用など、ほかの枝のAPK

mainの `apk sign` に、実行の番号（`run_id`）、成果物の名前（`artifact`）、`how`＝`fresh`、目印（`label`）を渡せば署名できる。枝に `apk-sign.yml` がなくてもよい。

古い手順のままの枝が作る `ChromePublic-release-…` は、公開の鍵で署名されている。そのまま入れない。デバッグ版の `ChromePublic-one-…` と、圧縮前の `ChromePublic-raw-…`、`ChromePublic-dist-…` も同じ。`apk sign` は前の署名を専用の鍵の物に置き換える。スマホに入れるのは、名前が `ChromePublic-signed-…` の物だけにする。

対象に9より前が入るAPKは、方式v3を読めないスマホのために、方式v2でも署名する。`carry` は使えない。Android 9より前では、公開の鍵の署名も残す必要があり、切り替えの意味がなくなるため。

## 確かめ方

`key-check.yml` は、鍵の登録が合っているかを、値を出さずに確かめる。

`sign-test.yml` が、その場で作る使い捨ての鍵で、署名、断るはずの場合、仮想のスマホでの上書きを試す。本番の鍵は使わない。
