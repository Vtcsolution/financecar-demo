#!/usr/bin/env bash
# Once, on the server:  bash /var/www/financecar-demo/deploy/lab-nginx.sh
# Lets the call agent test lab use live sockets (needed for Deepgram and for Retell's live words). Safe to run twice.
set -euo pipefail
CONF=/etc/nginx/sites-available/financecar-demo.conf
if grep -q 'location /lab/ws/' "$CONF"; then
  echo "Already set up."
  exit 0
fi
cp "$CONF" "$CONF.before-lab"
python3 - "$CONF" <<'PY'
import sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read()
block = """    location /lab/ws/ {
        proxy_pass http://127.0.0.1:8440;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 900s;
    }

"""
mark = "    location / {"
if mark not in text:
    sys.exit("Could not find the place to add it. Nothing was changed.")
open(path, "w", encoding="utf-8").write(text.replace(mark, block + mark))
PY
if nginx -t; then
  systemctl reload nginx
  echo "Done: the test lab sockets are on."
else
  cp "$CONF.before-lab" "$CONF"
  echo "The web server did not accept the change, so it was undone. Nothing is broken."
  exit 1
fi
