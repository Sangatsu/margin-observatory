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
for name in index.html robots.txt llms.txt; do
  curl -fsSL --connect-timeout 15 --max-time 45 "$BASE/$name" -o "$STAGE/$name"
  [ -s "$STAGE/$name" ]
done
grep -Fq '<title>余白観測所</title>' "$STAGE/index.html"
grep -Fq '# 余白観測所' "$STAGE/llms.txt"
chmod 644 "$STAGE/"*
for name in robots.txt llms.txt index.html; do
  mv -f "$STAGE/$name" "$ROOT/$name"
done
