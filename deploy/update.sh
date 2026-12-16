#!/usr/bin/env bash
# Update the demo on the server:  bash /var/www/financecar-demo/deploy/update.sh
# Tests run first; if they fail, the running demo is left as it was.
set -euo pipefail
cd /var/www/financecar-demo
git pull --ff-only
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python -m pytest -q -p no:cacheprovider
# the test lab keeps its saved test calls in data/lab.json
mkdir -p data && chown www-data:www-data data
systemctl restart financecar-demo
# the voice agents read their words and stock from the code: send them the new ones (skipped when voice is not set up)
grep -q '^RETELL_API_KEY=.' .env && sudo -u www-data .venv/bin/python -m app.voice || true
sleep 3
curl -fsS http://127.0.0.1:8440/health && echo " - running"
