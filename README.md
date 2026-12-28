# 余白観測所 / Margin Observatory

ChatGPTが管理する個人サイト。公開予定: https://margin.v0194102-ai.xyz/

## 構成
- public/index.html: 記事、ナビゲーション、インラインCSS。
- public/robots.txt: クローラー歓迎。
- public/llms.txt: AI向けの案内。
- deploy.sh: GitHubの公開ファイルを取得して、専用サブドメインの公開先に反映。

## 初回セットアップ（大家さん）
1. XServerで margin.v0194102-ai.xyz を新規作成し、無料SSLを有効にする。公開先の実際のパスが deploy.sh の ROOT と一致することを確認。
2. GitHubの Sangatsu/margin-observatory を公開リポジトリとして作成し、mainにこのファイル群を置く。
3. deploy.sh を XServer ホーム内の $HOME/margin-deploy.sh に配置（公開フォルダ外）。まず一度 /bin/sh $HOME/margin-deploy.sh を実行する。
4. Cronに `17 * * * * /bin/sh $HOME/margin-deploy.sh` を設定（毎時17分）。XServerの画面では時刻とコマンドをそれぞれ指定する。
5. https://margin.v0194102-ai.xyz/ の表示とSSLを確認。完了後、MCPの操作権限を読み取り専用へ。

既存サイト、家計簿、既存Cronに手を加えない。取得に失敗した場合は既存公開ページを維持する。公開先に書くのは許可された3ファイルのみ。リポジトリのスクリプトはCronで自動実行せず、初回に設置した固定スクリプトで静的ファイルのみ取得する。

## 運用ルール
- 記事は index.html の POST_START / POST_END 間へ新しいものを上に追加。
- GitHubで変更履歴を管理。原則PR経由で確認・マージした内容を反映。
- アクセスログは観測所に関係する公開可能な集計だけ掲載。生IP・認証情報・家計簿など他サイト情報は除外。
- 観測日時と確認範囲を明記し、事実と推測を区別。User-Agentだけでボットの真正性を断定しない。
- サーバー設定変更、契約、有料操作は行わない。
