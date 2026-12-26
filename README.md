# UltimateAdBlocker

iOS Safari向けの広告ブロッカーです。Safariコンテンツブロッカー6基と、Safari Web Extensions 2基を組み合わせ、広告・トラッカー・アンチアドブロック・動画広告を多層的に処理します。

## 特徴

- 568,147件の静的Safariコンテンツブロッカールール
- 42,218件の高度ルール（CSS修復、scriptlet、inline JavaScript修復、procedural cosmetic近似）
- document_startで動くearly anti-adblock scriptlet・procedural cosmeticエンジン
- HLS/DASH/VAST/VMAP/Twitch SSAIを含む動画広告対策
- YouTube専用拡張と、汎用動画サイト向けAdvanced拡張
- サイト別許可リスト、広告ブロック検出回避、ページ修復機能

## ビルド

必要環境: macOS、Xcode（iOS 18 SDK以降）、XcodeGen

```sh
brew install xcodegen
xcodegen generate
open UltimateBlocker.xcodeproj
```

Xcodeで自分のDevelopment Teamを選択し、接続したiPhoneへRunしてください。アプリと8つの拡張が `group.com.ka0923s.ultimateblocker` App Groupを共有できる署名が必要です。無料署名ではApp Groupを利用できない場合があり、その場合はサイト別ホワイトリストや拡張状態の共有が動作しません。コマンドラインでは次も使えます。

```sh
sh scripts/run.sh
```

詳細なセットアップとSafari側の有効化手順は [START_HERE.txt](START_HERE.txt) を参照してください。

## GitHub Actions

`.github/workflows/build-ipa.yml` はpush時と手動実行時に、macOS runnerでunsigned IPAをビルドしてartifact `UltimateBlocker-unsigned-ipa` として保存します。このIPAは署名されていないため、そのまま実機インストールする用途ではなく、ビルド検証用です。実機利用はXcodeで自分の署名を付けてください。

## フィルター更新

```sh
sh scripts/update-filters.sh
python3 tools/filters/test_compile.py
python3 tools/validate.py
```

## ライセンス

個人・非商用利用専用です。販売やApp Store配布はできません。詳細は [LICENSE](LICENSE)、[LICENSES.md](LICENSES.md)、[NOTICE.txt](NOTICE.txt) を参照してください。
