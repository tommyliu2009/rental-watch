#!/usr/bin/env bash
set -euo pipefail
cd /workspace/rental-watch

echo "[1/4] Fetching live rental listings..."
python3 fetch_rentals.py

echo "[2/4] Building static site..."
python3 build_site.py

echo "[3/4] Committing and pushing to GitHub (never force push)..."
git config user.name "tommyliu2009"
git config user.email "tommyliu2009@users.noreply.github.com"
git add config.json fetch_rentals.py build_site.py update.sh index.html styles.css app.js CNAME robots.txt sitemap.xml llms.txt data/listings.json
if ! git diff --cached --quiet; then
  git commit -m "Update rental watch data ($(date '+%Y-%m-%d %H:%M %Z'))"
  git push origin main
else
  echo "No changes to commit."
fi

echo "[4/4] Verifying live HTTP 200..."
sleep 3
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" "https://web10.subsidyking.tw/")
echo "Live https://web10.subsidyking.tw/ -> HTTP $HTTP_CODE"
