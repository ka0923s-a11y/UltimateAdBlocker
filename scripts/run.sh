#!/bin/sh
# Generate the Xcode project, build UltimateBlocker, and install it on a connected,
# unlocked iPhone or iPad. Usage: scripts/run.sh [device-id]
# With several Apple teams or a fresh project, pass TEAM_ID=ABCDEF1234 in the environment.
set -e
cd "$(dirname "$0")/.."
command -v xcodegen >/dev/null 2>&1 || { echo "XcodeGen is required: brew install xcodegen"; exit 1; }
# Always regenerate: XcodeGen materializes the file list into the project, so reusing
# an old project silently omits extension files added by newer source snapshots.
xcodegen generate -q

DEVICE="${1:-$(xcrun devicectl list devices 2>/dev/null | awk '/available \(paired\)/ && /physical/ { for (i = 1; i <= NF; i++) if ($i ~ /^[0-9A-F]{8}-[0-9A-F]+$/) { print $i; exit } }')}"
[ -n "$DEVICE" ] || { echo "No unlocked, paired iPhone/iPad found. Connect and unlock it, or pass its id."; exit 1; }
if [ -n "${TEAM_ID:-}" ]; then
  xcodebuild -scheme UltimateBlocker -destination "id=$DEVICE" -derivedDataPath build -allowProvisioningUpdates -quiet "DEVELOPMENT_TEAM=$TEAM_ID" build
else
  xcodebuild -scheme UltimateBlocker -destination "id=$DEVICE" -derivedDataPath build -allowProvisioningUpdates -quiet build
fi
xcrun devicectl device install app --device "$DEVICE" build/Build/Products/Debug-iphoneos/UltimateBlocker.app
xcrun devicectl device process launch --device "$DEVICE" com.ka0923s.ultimateblocker || true
