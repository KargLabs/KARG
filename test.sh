#!/bin/bash
# Runs every test. No model, account or window is used.
cd "$(dirname "$0")"; bad=0; PY=${PY:-python3}; [ -x .venv/bin/python ] && PY=.venv/bin/python      # the phone test needs requirements.txt installed (./build.sh does that)
# draws pictures for the design test
[ -x build/kern-render ] || { mkdir -p build; swiftc -O -target arm64-apple-macos14.0 -o build/kern-render app/render.swift; }
for t in backend/tests/test_*.py backend/test_*.py; do
  if "$PY" "$t" >/tmp/karg-test.$$ 2>&1; then echo "ok    $t"; else echo "FAIL  $t"; tail -5 /tmp/karg-test.$$; bad=1; fi
done
rm -f /tmp/karg-test.$$
(cd trace && node --no-warnings --test test/*.test.mjs >/dev/null 2>&1) && echo "ok    trace" || { echo "FAIL  trace (needs Node.js 22.15 or newer)"; bad=1; }
exit $bad
