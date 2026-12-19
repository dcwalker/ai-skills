#!/usr/bin/env bash
# A pull request branch analyzed by SonarCloud Automatic Analysis
# (.sonarcloud.properties), pushed to a bare origin. gh-cassette.json supplies
# pull request #27 for it and the SonarCloud check that runs on the next push.
set -euo pipefail
WORKSPACE_DIR="$1"
cd "$WORKSPACE_DIR"

ORIGIN_DIR="$(dirname "$WORKSPACE_DIR")/origin.git"
git init --bare --quiet "$ORIGIN_DIR"
git remote add origin "$ORIGIN_DIR"
git push -u origin main --quiet

git checkout --quiet -b feature/order-totals
cat > app/orders.py <<'PY'
"""Order totals for checkout."""

import json


def order_total(lines):
    return round(sum(line["unit_price"] * line["quantity"] for line in lines), 2)
PY
git add app/orders.py
git commit --quiet -m "Add order totals"
git push -u origin feature/order-totals --quiet
