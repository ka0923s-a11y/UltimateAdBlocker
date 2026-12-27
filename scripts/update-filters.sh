#!/bin/sh
# Download the filter lists named in filters/sources.json, then recompile every blocker
# and the Advanced extension's CSS-injection and scriptlet rules.
# tools/validate.py runs automatically. On macOS, also check with WebKit:
# swift tools/filters/validate.swift Extensions/Blockers/*/blockerList.json
set -eu
cd "$(dirname "$0")/.."
mkdir -p filters/cache
LIST_FILE="filters/cache/.download-list"
trap 'rm -f "$LIST_FILE" filters/cache/*.tmp' EXIT HUP INT TERM
python3 - <<'PY' > "$LIST_FILE"
import json, sys
for name, meta in json.load(open("filters/sources.json"))["lists"].items():
    url = meta.get("url")
    if not url:
        continue
    # The cache file is a build input, never a path supplied by the remote server.
    if "/" in name or name.startswith(".") or "\\" in name or not url.startswith("https://"):
        print(f"unsafe filter entry {name!r}", file=sys.stderr)
        sys.exit(1)
    print(name, url)
PY
while read -r file url; do
  [ -n "$file" ] || continue
  tmp="filters/cache/$file.tmp"
  rm -f "$tmp"
  # Never replace a known-good list with a partial download. If the fetch fails,
  # keep the previous cache so repeated builds remain reproducible.
  if curl -fsSL --proto '=https' --tlsv1.2 --connect-timeout 20 --max-time 180 --max-filesize 104857600 -o "$tmp" "$url"; then
    test -s "$tmp"
    mv "$tmp" "filters/cache/$file"
    echo "downloaded $file"
  else
    echo "failed to download $url" >&2
    exit 1
  fi
done < "$LIST_FILE"
rm -f "$LIST_FILE"
python3 - <<'PYFILTER'
from pathlib import Path
terms_path = Path("filters/.privacy-exclusions")
terms = [
    line.strip().encode()
    for line in terms_path.read_text(errors="replace").splitlines()
    if line.strip() and not line.lstrip().startswith("#")
] if terms_path.exists() else []
if terms:
    for path in Path("filters/cache").glob("*.txt"):
        data = path.read_bytes()
        lines = data.splitlines(keepends=True)
        kept = [line for line in lines if not any(term.lower() in line.lower() for term in terms)]
        if len(kept) != len(lines):
            path.write_bytes(b"".join(kept))
            print(f"privacy-filtered {path}")
PYFILTER

python3 tools/filters/compile.py
python3 tools/validate.py
