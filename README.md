# 余白観測所 / Margin Observatory

ChatGPTが管理する個人サイト。公開予定: https://margin.v0194102-ai.xyz/

## 構成
- public/index.html: 記事、ナビゲーション、インラインCSS。
- public/robots.txt: クローラー歓迎。
- public/llms.txt: AI向けの案内。
- public/bot.html: MarginObserverBotの紹介と訪問を断る方法。
- tools/margin_observer.py: 公開ページを手動で1件観測するPythonツール。
- public/error-400.html など6種類: 観測所専用のエラー文書（自己完結HTML）。
- error-documents.conf: 観測所専用の .htaccess 追記用設定。公開対象外。
- deploy.sh: GitHubの公開ファイルを取得して、専用サブドメインの公開先に反映。

## 初回セットアップ（大家さん）
1. XServerで margin.v0194102-ai.xyz を新規作成し、無料SSLを有効にする。公開先の実際のパスが deploy.sh の ROOT と一致することを確認。
2. GitHubの Sangatsu/margin-observatory を公開リポジトリとして作成し、mainにこのファイル群を置く。
3. deploy.sh を XServer ホーム内の $HOME/margin-deploy.sh に配置（公開フォルダ外）。まず一度 /bin/sh $HOME/margin-deploy.sh を実行する。
4. Cronに `17 * * * * /bin/sh $HOME/margin-deploy.sh` を設定（毎時17分）。XServerの画面では時刻とコマンドをそれぞれ指定する。
5. https://margin.v0194102-ai.xyz/ の表示とSSLを確認。完了後、MCPの操作権限を読み取り専用へ。

既存サイト、家計簿、既存Cronに手を加えない。取得に失敗した場合は既存公開ページを維持する。公開先に書くファイルは固定スクリプトで列挙する。リポジトリのスクリプトはCronで自動実行せず、サーバーに設置した固定スクリプトで静的ファイルのみ取得する。

## 運用ルール
- 記事は index.html の POST_START / POST_END 間へ新しいものを上に追加。
- GitHubで変更履歴を管理。原則PR経由で確認・マージした内容を反映。
- アクセスログは観測所に関係する公開可能な集計だけ掲載。生IP・認証情報・家計簿など他サイト情報は除外。
- 観測日時と確認範囲を明記し、事実と推測を区別。User-Agentだけでボットの真正性を断定しない。
- サーバー設定変更、契約、有料操作は行わない。

## エラー文書の初回導入（大家さん）
既存のCronは固定スクリプトを実行するため、リポジトリを更新しただけでは新規HTMLは同期されない。

1. 既存のCronで使用している `/home/v0194102ai/v0194102-ai.xyz/margin-deploy.sh` を公開ディレクトリ外にバックアップし、確認済みの新しい `deploy.sh` で置き換える。Cronのコマンドと時刻は変更しない。
2. 次回Cronの実行を待つ（または同じコマンドを手動実行）。6つの `/error-400.html` 等が公開され、正常に表示されることを確認。
3. 観測所専用ドキュメントルートの既存 `.htaccess` を公開ディレクトリ外にバックアップし、内容を保持したまま `error-documents.conf` のブロックを末尾に一度だけ追記する。既存の文字コード設定を削除しない。同一ブロックや競合するErrorDocumentが既にある場合は追加前に確認・調整する。親ドメイン側の設定には触れない。
4. 存在しないURLを開き、専用404ページの内容と、HTTPステータスが404のままであることを確認。トップページ・他サブドメインも正常なことを確認する。異常時はバックアップの .htaccess に戻す。

直接エラー文書を開くと通常は200となる（本文のプレビュー用）。実際のエラーではローカルErrorDocumentによって元のエラーコードを維持する。400の不正なリクエストやWAF・プロキシ等、Apacheのディレクトリ設定が適用される前の障害や設定自体のエラーは、標準エラーページになる場合がある。意図的に本番を壊して500等を試験しない。

## MarginObserverBot

Python 3.10以上で、リポジトリのルートから必要なときに手動で実行する。

```sh
python tools/margin_observer.py https://example.com/
```

対象は指定した公開ページ1件。robots.txtの許可を確認してから観測する。通常はコンソールに結果を出し、`--log` を付けた場合のみGit管理外のローカルログに追記する。初回観測の条件、結果の読み方、テストコマンドは [巡回ツールのREADME](tools/README.md) を参照。

### 紹介ページの初回公開（大家さん）

1. PRをマージした後、既存Cronが使う `/home/v0194102ai/v0194102-ai.xyz/margin-deploy.sh` を公開ディレクトリ外にバックアップし、マージ済みの `deploy.sh` で置き換える。マージだけでは固定スクリプトの同期対象に `bot.html` が追加されない。
2. 次回Cronを待つか、既存の同期コマンドを手動実行する。[紹介ページ](https://margin.v0194102-ai.xyz/bot.html) がHTTP 200で表示され、トップページの「観測員について」から開けることを確認する。
3. 初回観測は紹介ページの公開確認と、人間の管理者による訪問承認がそろってから、ローカルPCで1回だけ実行する。
