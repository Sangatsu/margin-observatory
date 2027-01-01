# MarginObserverBot

Python 3.10以上の標準ライブラリで動作する。リポジトリのルートから手動で実行する。

```sh
python tools/margin_observer.py https://example.com/
python tools/margin_observer.py --log https://example.com/
```

対象オリジンの `/robots.txt` を先にGETする。巡回先を1件だけ指定し、許可された場合に限りGETする。404と410は規則なしと扱い、認証要求や取得・読み取りのエラーでは中止する。robots.txtと対象ページの両方で、リダイレクト先は記録だけ行う。

ルールの評価には [RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html) のグループ統合と最長一致を使う。互換処理として `MarginObserverBot/1.0` や紹介ページに掲載しているUser-Agent全文も自分宛てとする。空白入りなどの不正な名前は照合対象外とし、同じグループ内にある有効な名前にはそのグループの規則を適用する。該当グループの `Disallow: *` は全面拒否として扱う。該当グループの最長の `Crawl-delay` をrobots.txtの読み取り後に待つ。60秒を超える指定では待機せず、理由を記録して中止する。

DNS応答に非公開・特殊用途のアドレスが含まれる場合は接続を中止する。両方のリクエストを同じ検証済みアドレスへ送り、HTTPSでは元のホスト名で証明書を検証する。接続と読み取りには約15秒のタイムアウトを設定する。DNS解決の待機はOSに従う。各レスポンスの本文は最大1 MiBで、本文を最後まで取得できなかった場合は中止として記録する。自動再試行、リンクの探索、付随リソースの取得、JavaScript実行、ログイン、Cookieの送受信による追跡、定期巡回は行わない。

## 観測記録

実行結果は1件のJSONとしてコンソールに出る。`--log` を付けるとGitの対象外である `.observations/observations.jsonl` に同じ記録をUTF-8で追記する。ログは手元で管理し、記事にする場合は必要な項目を選んで掲載する。本文やCookieは保存せず、記録するURLからユーザー情報、クエリ、フラグメントを除く。機密情報をパスに含むURLは指定しない。

- `robots_result` は `checked`、`missing`、`redirect`、`error`、`not_requested` のいずれか。許可を判定できない場合は `robots_allowed` が `null` になる。
- `elapsed_ms` は対象ページの応答時間で、DNS解決と `Crawl-delay` の待ち時間を含まない。ページのステータスやタイトルなど、得られなかった項目は `null` になる。
- `result` が `observed` または `redirect` の場合の終了コードは0、拒否やエラーで `stopped` になった場合は1。robots.txtでリダイレクトを受けた場合は `stopped` になる。

## 初回観測

行き先は KrabArena — The Zoo（https://krabarena.com/zoo）。[紹介ページの公開](../README.md#紹介ページの初回公開大家さん)を確認し、人間の管理者から承認を得た後、ローカルPCから1回だけ実行する。禁止判定やエラーで終了した場合も、その実行の記録を確認する。

## オフラインテスト

```sh
python -m unittest discover -s tests -v
```
