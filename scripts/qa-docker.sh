#!/usr/bin/env bash
# Docker smoke test: the first-run checks from the release check list (CONTRIBUTING.md), automated.
#
#   scripts/qa-docker.sh                  build the image from this checkout and test it (what CI does)
#   scripts/qa-docker.sh IMAGE            test an image that already exists, for example a release candidate:
#                                         scripts/qa-docker.sh ghcr.io/hyperfocus-studios/roast-command:0.2.2-rc.1
#
# It needs docker, curl and python3. It uses its own container, volume and compose project names (roast-smoke-<pid>)
# and a free port, and removes all of them (and the image it built) when it ends, so it is safe next to a live setup.
# Checks: health and user, the pages, the host/origin/key refusals, a typed cook that survives a restart, export,
# a volume backup, the demo, the compose file with ROAST_ALLOWED_HOSTS, and a ./data folder owned for the container.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
P="roast-smoke-$$"
KEY="smoke-key-$$"
WORK="$(mktemp -d)"
IMAGE="${1:-}"
BUILT=""
FAILS=0

free_port() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
code() { curl -s -o /dev/null -m 10 -w '%{http_code}' "$@"; }
field() { python3 -c 'import json, sys; d = json.load(sys.stdin)
for k in sys.argv[1].split("."): d = d[k]
print(d)' "$1"; }
ok() { echo "  ok    $1"; }
bad() { echo "  FAIL  $1"; FAILS=$((FAILS + 1)); }
expect() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (wanted $3, got $2)"; fi; }

cleanup() {
  docker rm -f -v "$P" "$P-demo" "$P-folder" >/dev/null 2>&1 || true
  [ -f "$WORK/compose.yaml" ] && (cd "$WORK" && docker compose -p "$P-c" down -v >/dev/null 2>&1) || true
  docker volume rm "$P-data" "$P-compose-data" >/dev/null 2>&1 || true
  # the folder may hold files owned by the container's user: remove it through the image, which goes last
  [ -d "$WORK/data" ] && docker run --rm --user 0 --entrypoint rm -v "$WORK":/w "$IMAGE" -rf /w/data >/dev/null 2>&1 || true
  [ -n "$BUILT" ] && docker rmi "$BUILT" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

wait_healthy() {  # container name; waits up to 90 s
  for _ in $(seq 1 90); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$1" 2>/dev/null)" = "healthy" ] && return 0
    sleep 1
  done
  return 1
}

if [ -z "$IMAGE" ]; then
  echo "building the image from this checkout"
  BUILT="roast-smoke:$$"
  docker build -q -t "$BUILT" . >/dev/null || { echo "the image does not build"; exit 1; }
  IMAGE="$BUILT"
fi
DINNER="$(python3 -c 'from datetime import datetime, timedelta, timezone; print((datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=18, minute=30, second=0, microsecond=0).isoformat())')"
COOK="{\"roast\": {\"weight_lb\": 9, \"length_in\": 9, \"girth_in\": 19, \"ribs\": 4, \"start_temp_f\": 38}, \"plan\": {\"dinner_time\": \"$DINNER\"}, \"label\": \"smoke\"}"

echo "1. starts, healthy, not root"
PORT="$(free_port)"; URL="http://127.0.0.1:$PORT"
docker run -d --name "$P" -p "127.0.0.1:$PORT:8433" -v "$P-data:/data" -e ROAST_KEY="$KEY" -e TZ=UTC "$IMAGE" >/dev/null
if wait_healthy "$P"; then ok "healthy within 90 s"; else bad "never became healthy"; docker logs "$P" 2>&1 | tail -20; fi
expect "runs as user 10001" "$(docker exec "$P" id -u 2>/dev/null)" 10001
LOGS="$(docker logs "$P" 2>&1)"
if grep -q "<this machine's address>" <<<"$LOGS"; then ok "logs print the address placeholder"; else bad "logs have no address placeholder"; fi

echo "2. pages and refusals"
for page in / /setup.html /cooks.html /faq.html /api/state; do expect "GET $page" "$(code "$URL$page")" 200; done
expect "an unknown Host gets 421" "$(code -H 'Host: evil.example.com' "$URL/")" 421
expect "POST without the key gets 403" "$(code -X POST -H 'Content-Type: application/json' -d "$COOK" "$URL/api/cook")" 403
expect "POST with a wrong key gets 403" "$(code -X POST -H 'X-Roast-Key: wrong' -H 'Content-Type: application/json' -d "$COOK" "$URL/api/cook")" 403
expect "a cross-origin POST with the right key gets 403" "$(code -X POST -H "Origin: http://evil.example.com" -H "X-Roast-Key: $KEY" -H 'Content-Type: application/json' -d "$COOK" "$URL/api/cook")" 403

echo "3. a typed cook, a restart, resume, export, backup"
RESP="$(curl -s -m 20 -X POST -H "X-Roast-Key: $KEY" -H 'Content-Type: application/json' -d "$COOK" "$URL/api/cook")"
CID="$(field cook_id <<<"$RESP" 2>/dev/null || true)"
if [ -n "$CID" ] && [ "$CID" != "None" ]; then ok "cook started ($CID)"; else bad "cook did not start: $RESP"; fi
READ="$(curl -s -m 10 -X POST -H "X-Roast-Key: $KEY" -H 'Content-Type: application/json' -d '{"cmd":"reading","args":{"probe":"m","temp_f":39},"t":null}' "$URL/api/command")"
expect "a typed reading is accepted" "$(field ok <<<"$READ" 2>/dev/null || true)" True
docker restart "$P" >/dev/null
if wait_healthy "$P"; then ok "healthy again after a restart"; else bad "not healthy after a restart"; fi
RES="$(curl -s -m 20 -X POST -H "X-Roast-Key: $KEY" -H 'Content-Type: application/json' -d "{\"cook_id\": \"$CID\"}" "$URL/api/cook/resume")"
expect "the cook resumes after the restart" "$(field ok <<<"$RES" 2>/dev/null || true)" True
expect "the cook is the active one" "$(curl -s "$URL/api/state" | field cook_id 2>/dev/null || true)" "$CID"
expect "export gives a file" "$(code -H "X-Roast-Key: $KEY" "$URL/api/cooks/$CID/export")" 200
docker run --rm --user 0 --entrypoint tar -v "$P-data:/data" -v "$WORK":/backup "$IMAGE" czf /backup/data.tgz -C /data . >/dev/null 2>&1
LISTING="$(tar tzf "$WORK/data.tgz" 2>/dev/null)"
if grep -q "^\./cooks/" <<<"$LISTING"; then ok "a volume backup lists ./cooks/"; else bad "the volume backup has no cooks folder"; fi
docker rm -f "$P" >/dev/null

echo "4. the demo"
DPORT="$(free_port)"
docker run -d --name "$P-demo" -p "127.0.0.1:$DPORT:8433" "$IMAGE" --demo --loop >/dev/null
if wait_healthy "$P-demo"; then ok "demo is healthy"; else bad "demo never became healthy"; fi
expect "demo state says demo mode" "$(curl -s "http://127.0.0.1:$DPORT/api/state" | field mode 2>/dev/null || true)" demo
docker rm -f "$P-demo" >/dev/null

echo "5. the compose file, with ROAST_ALLOWED_HOSTS from .env"
CPORT="$(free_port)"
# The compose file as shipped, with only the host port and the image changed to the one under test (no pull, no build).
# The volume gets its own name: compose.yaml fixes it as roast-data, which would be a real person's cooks.
sed -e "s#127.0.0.1:8433:8433#127.0.0.1:$CPORT:8433#" -e "s#^\([[:space:]]*image:\).*#\1 $IMAGE#" -e '/^[[:space:]]*build: \./d' \
    -e "s#^\([[:space:]]*name:\) roast-data\$#\1 $P-compose-data#" -e "s#roast-data:/data#$P-compose-data:/data#" -e "s#^\([[:space:]]*\)roast-data:\$#\1$P-compose-data:#" compose.yaml > "$WORK/compose.yaml"
if grep -v '^[[:space:]]*#' "$WORK/compose.yaml" | grep -q 'roast-data'; then
  echo "refusing to go on: the compose copy still names the volume roast-data (someone's real cooks)"; exit 1
fi
cp example.env "$WORK/.env"   # the shipped file, then our values after it (the last one wins)
printf 'ROAST_KEY=%s\nTZ=UTC\nROAST_ALLOWED_HOSTS=smoke.example.com\n' "$KEY" >> "$WORK/.env"
if (cd "$WORK" && docker compose -p "$P-c" up -d >/dev/null 2>&1); then ok "docker compose up"; else bad "docker compose up failed"; fi
CNAME="$(cd "$WORK" && docker compose -p "$P-c" ps -q roast 2>/dev/null | head -n 1)"
if [ -n "$CNAME" ] && wait_healthy "$CNAME"; then ok "compose service healthy"; else bad "compose service not healthy"; fi
CURL="http://127.0.0.1:$CPORT"
expect "a name from ROAST_ALLOWED_HOSTS is answered" "$(code -H 'Host: smoke.example.com' "$CURL/")" 200
expect "a local .home name is answered" "$(code -H 'Host: roast.home' "$CURL/")" 200
expect "another public name gets 421" "$(code -H 'Host: other.example.com' "$CURL/")" 421
(cd "$WORK" && docker compose -p "$P-c" down -v >/dev/null 2>&1)

echo "6. a ./data folder, owned for the container user"
mkdir -p "$WORK/data"
docker run --rm --user 0 --entrypoint chown -v "$WORK/data":/data "$IMAGE" 10001:10001 /data
FPORT="$(free_port)"
docker run -d --name "$P-folder" -p "127.0.0.1:$FPORT:8433" -v "$WORK/data":/data -e ROAST_KEY="$KEY" "$IMAGE" >/dev/null
if wait_healthy "$P-folder"; then ok "healthy on a bind-mounted folder"; else bad "not healthy on a folder"; docker logs "$P-folder" 2>&1 | tail -5; fi
expect "a cook can be saved to the folder" "$(curl -s -m 20 -X POST -H "X-Roast-Key: $KEY" -H 'Content-Type: application/json' -d "$COOK" "http://127.0.0.1:$FPORT/api/cook" | field ok 2>/dev/null || true)" True
docker rm -f "$P-folder" >/dev/null

echo
if [ "$FAILS" -eq 0 ]; then echo "all checks passed"; else echo "$FAILS check(s) failed"; fi
exit "$([ "$FAILS" -eq 0 ] && echo 0 || echo 1)"
