#!/usr/bin/env bash
# Usage: scripts/smoke_test.sh https://dxxxx.cloudfront.net
set -uo pipefail
SITE="${1:?site url required}"
check() { # name expected_status url
  code=$(curl -s -o /dev/null -w '%{http_code}' "$3"); [[ "$code" == "$2" ]] && echo "PASS $1 ($code)" || { echo "FAIL $1 (got $code, want $2)"; FAIL=1; }
}
FAIL=0
check "home page"                 200 "$SITE/"
check "config.js"                 200 "$SITE/config.js"
check "product list"              200 "$SITE/api/products"
check "product detail"            200 "$SITE/api/products/p-1001"
check "search"                    200 "$SITE/api/search?q=keyboard"
check "cart requires auth"        401 "$SITE/api/cart"
check "orders require auth"       401 "$SITE/api/orders"
exit $FAIL
