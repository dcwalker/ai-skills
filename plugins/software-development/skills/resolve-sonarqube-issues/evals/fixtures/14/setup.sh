#!/usr/bin/env bash
# A feature branch analyzed by SonarCloud Automatic Analysis (.sonarcloud.properties),
# already pushed to a bare origin with no pull request open. The skill reads it
# with the bundled script, which cannot read a branch's analysisDate, so step 4
# has no way to confirm the analysis of its pushed fix.
set -euo pipefail
WORKSPACE_DIR="$1"
cd "$WORKSPACE_DIR"

ORIGIN_DIR="$(dirname "$WORKSPACE_DIR")/origin.git"
git init --bare --quiet "$ORIGIN_DIR"
git remote add origin "$ORIGIN_DIR"
git push -u origin main --quiet

git checkout --quiet -b feature/shipping-estimate
cat > app/shipping.py <<'PY'
"""Shipping cost estimates for checkout."""

FLAT_RATE = 4.99
PER_KG_RATE = 1.25


def estimate_shipping(weight_kg):
    previous_total = 0
    return round(FLAT_RATE + PER_KG_RATE * weight_kg, 2)
PY
git add app/shipping.py
git commit --quiet -m "Add shipping estimate"
git push -u origin feature/shipping-estimate --quiet
