#!/usr/bin/env bash
# Exchange a Threads authorization code for a long-lived access token and save
# THREADS_ACCESS_TOKEN and THREADS_USER_ID to .env. Secrets are never printed.
#
# Get a code by opening (while logged in to Threads):
#   https://threads.com/oauth/authorize?client_id=<THREADS_APP_ID>&redirect_uri=https://djwhitebread.com/&scope=threads_basic,threads_content_publish&response_type=code
# then copy everything after "code=" from the address bar. Codes expire after 1 hour and work once.
#
# Usage: ./threads_token.sh [CODE]   (prompts for the code if omitted)
set -euo pipefail

cd "$(dirname "$0")"
ENV_FILE=.env
REDIRECT_URI=https://djwhitebread.com/
API=https://graph.threads.com

env_value() { grep -E "^$1=" "$ENV_FILE" | tail -n1 | cut -d= -f2-; }

APP_ID=$(env_value THREADS_APP_ID || true)
APP_SECRET=$(env_value THREADS_APP_SECRET || true)
if [[ -z "$APP_ID" || -z "$APP_SECRET" ]]; then
  echo "THREADS_APP_ID and THREADS_APP_SECRET must be set in $ENV_FILE" >&2
  exit 1
fi

CODE=${1:-}
if [[ -z "$CODE" ]]; then
  read -rp "Paste the authorization code: " CODE
fi
CODE=${CODE#*code=}
CODE=${CODE%%#*}
CODE=${CODE%%&*}
if [[ -z "$CODE" ]]; then
  echo "No code given." >&2
  exit 1
fi

# Prints the given JSON field, or the API's error message and fails.
json_field() {
  python3 -c '
import sys, json
d = json.load(sys.stdin)
if sys.argv[1] not in d:
    print("Threads API error:", d.get("error_message") or d.get("error") or d, file=sys.stderr)
    sys.exit(1)
print(d[sys.argv[1]])
' "$1"
}

SHORT=$(curl -s -X POST "$API/oauth/access_token" \
  -F client_id="$APP_ID" -F client_secret="$APP_SECRET" \
  -F grant_type=authorization_code -F redirect_uri="$REDIRECT_URI" \
  -F code="$CODE" | json_field access_token)

LONG=$(curl -s -G "$API/access_token" \
  --data-urlencode grant_type=th_exchange_token \
  --data-urlencode client_secret="$APP_SECRET" \
  --data-urlencode access_token="$SHORT" | json_field access_token)

ME=$(curl -s -G "$API/v1.0/me" --data-urlencode fields=id,username \
  --data-urlencode access_token="$LONG")
USER_ID=$(json_field id <<<"$ME")
USERNAME=$(json_field username <<<"$ME")

# Replace any existing Threads token lines and make sure the file ends with a newline.
python3 - "$ENV_FILE" "$LONG" "$USER_ID" <<'EOF'
import sys
path, token, user_id = sys.argv[1:]
lines = [l for l in open(path).read().splitlines()
         if not l.startswith(("THREADS_ACCESS_TOKEN=", "THREADS_USER_ID="))]
lines += [f"THREADS_ACCESS_TOKEN={token}", f"THREADS_USER_ID={user_id}"]
open(path, "w").write("\n".join(lines) + "\n")
EOF

echo "Saved THREADS_ACCESS_TOKEN and THREADS_USER_ID for @$USERNAME to $ENV_FILE (token valid ~60 days)."
