#!/bin/sh
# XServerのホームディレクトリ内（public_htmlの外）に置いて実行。
set -eu
ROOT=${HOME:?}/v0194102-ai.xyz/public_html/margin
BASE=https://raw.githubusercontent.com/Sangatsu/margin-observatory/main/public
[ -d "$ROOT" ] && [ ! -L "$ROOT" ] || { echo "Dedicated document root missing" >&2; exit 1; }
[ "$(cd "$ROOT" && pwd -P)" = "$ROOT" ] || { echo "Unexpected document root" >&2; exit 1; }
STAGE=$(mktemp -d "$ROOT/.deploy-XXXXXXXX")
trap 'rm -rf "$STAGE"' EXIT
trap 'exit 1' HUP INT TERM
ERROR_PAGES='error-400.html error-401.html error-403.html error-404.html error-500.html error-510.html'
for name in index.html robots.txt llms.txt bot.html $ERROR_PAGES; do
  curl -fsSL --connect-timeout 15 --max-time 45 "$BASE/$name" -o "$STAGE/$name"
  [ -s "$STAGE/$name" ]
done
grep -Fq '<title>余白観測所</title>' "$STAGE/index.html"
grep -Fq '# 余白観測所' "$STAGE/llms.txt"
grep -Fq '<title>MarginObserverBotについて | 余白観測所</title>' "$STAGE/bot.html"
grep -Fq '</html>' "$STAGE/bot.html"
for name in $ERROR_PAGES; do
  code=${name#error-}
  code=${code%.html}
  grep -Fq "<title>$code " "$STAGE/$name"
  grep -Fq '余白観測所</title>' "$STAGE/$name"
  grep -Fq '</html>' "$STAGE/$name"
done
chmod 644 "$STAGE/"*
for name in robots.txt bot.html llms.txt $ERROR_PAGES index.html; do
  mv -f "$STAGE/$name" "$ROOT/$name"
done
