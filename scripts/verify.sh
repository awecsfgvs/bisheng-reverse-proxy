#!/usr/bin/env bash
# 反代自检：BASE=http://127.0.0.1:8787 ./scripts/verify.sh
set -uo pipefail

BASE="${BASE:-http://127.0.0.1:8787}"

echo "== 1. 工作台首页（期望 200）=="
curl -sS -o /dev/null -w 'HTTP %{http_code}\n' "$BASE/workspace/"

echo "== 2. 未登录用户信息（期望 401）=="
curl -sS -o /dev/null -w 'HTTP %{http_code}\n' "$BASE/workspace/api/v1/user/info"

echo "== 3. 静态资源（期望 200）=="
curl -sS -o /dev/null -w 'HTTP %{http_code}\n' "$BASE/workspace/assets/index.DMKNBS-k.js"

echo "== 4. X-Frame-Options 应已剥离（期望无输出）=="
curl -sSI "$BASE/workspace/" | grep -i '^x-frame-options' || echo '(none)'

echo "== 5. 响应里不应出现上游真实域名（--rewrite 开启时）=="
curl -sS "$BASE/workspace/" | grep -o 'https://[a-z0-9.-]*cas-check' || true
