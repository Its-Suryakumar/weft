#!/usr/bin/env bash
# WEFT end-to-end demo against a fictional site served on 127.0.0.1.
#
#   bash examples/demo/demo.sh              # the full workflow
#   bash examples/demo/demo.sh --with-leak  # also show the security gate blocking a leak
#
# Needs: weft-tools on PATH (pip install .), python3, free ports 8000 and 8765
# (override with DEMO_SITE_PORT and DEMO_SERVE_PORT). Set DEMO_PAUSE=2 to pause
# between steps while screen recording. Nothing leaves this machine: the
# target site, the build and the published snapshot are all local.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SITE_PORT="${DEMO_SITE_PORT:-8000}"
SERVE_PORT="${DEMO_SERVE_PORT:-8765}"
PAUSE="${DEMO_PAUSE:-0}"
WITH_LEAK=0
[[ "${1:-}" == "--with-leak" ]] && WITH_LEAK=1

command -v weft-tools >/dev/null || { echo "weft-tools not found: run 'pip install .' in the repository first" >&2; exit 1; }

WORK="$(mktemp -d "${TMPDIR:-/tmp}/weft-demo.XXXXXX")"
PIDS=()
cleanup() { for pid in "${PIDS[@]}"; do kill "$pid" 2>/dev/null || true; done; }
trap cleanup EXIT

step() { printf '\n\033[1;36m## %s\033[0m\n' "$1"; sleep "$PAUSE"; }
show() {  # print a command the way you would type it
  local out="" arg
  for arg in "$@"; do
    if [[ "$arg" =~ [[:space:]\(\)\?\'] ]]; then out+=" \"$arg\""; else out+=" $arg"; fi
  done
  printf '\033[1m$%s\033[0m\n' "$out"
}
run() { show "$@"; "$@"; }

wait_for() {  # wait until a local URL answers
  for _ in $(seq 50); do python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "$1" 2>/dev/null && return 0; sleep 0.1; done
  echo "server at $1 did not start" >&2; exit 1
}

cp -R "$HERE/site" "$WORK/site"
python3 -m http.server "$SITE_PORT" --bind 127.0.0.1 --directory "$WORK/site" >/dev/null 2>&1 &
PIDS+=($!)
wait_for "http://127.0.0.1:$SITE_PORT/"
mkdir "$WORK/project" && cd "$WORK/project"
echo "Demo workspace: $WORK  (target site: http://127.0.0.1:$SITE_PORT/, a fictional bike shop)"

step "1. Initialise a WEFT project"
run weft-tools init --url "http://127.0.0.1:$SITE_PORT/" --name "Brightpath Bikes (demo)"

step "2. Configure the target website"
run cat weft.yaml

step "3-4. Discover, crawl, extract and generate"
run weft-tools build
run ls -R weft-output/.well-known

step "5. Validate"
run weft-tools validate

step "6. Security scan"
run weft-tools security scan

if [[ $WITH_LEAK == 1 ]]; then
  step "6b. A database URL is pasted into the returns page by mistake"
  cp "$HERE/leak/support/returns/index.html" "$WORK/site/support/returns/index.html"
  run weft-tools build
  run weft-tools security scan || true
  run weft-tools publish --approved-by "Demo Maintainer" || true
  step "6c. Remove the leak and rebuild"
  cp "$HERE/site/support/returns/index.html" "$WORK/site/support/returns/index.html"
  run weft-tools build
  run weft-tools security scan
fi

step "7. Approve and publish"
run weft-tools publish --approved-by "Demo Maintainer"

step "8. Serve the approved snapshot and let an agent use it"
show weft-tools serve --port "$SERVE_PORT" "&"
weft-tools serve --port "$SERVE_PORT" &
PIDS+=($!)
wait_for "http://127.0.0.1:$SERVE_PORT/.well-known/weft.json"
for q in "How long is the frame warranty?" "What is the return window?" "What torque for the stem faceplate bolts?"; do
  show python3 examples/agent_client.py "http://127.0.0.1:$SERVE_PORT" "$q"
  python3 "$HERE/../agent_client.py" "http://127.0.0.1:$SERVE_PORT" "$q"
  sleep "$PAUSE"
done

printf '\nDone. Inspect the output in %s/project\n' "$WORK"
