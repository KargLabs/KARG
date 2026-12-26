#!/bin/bash
# Builds dist/KARG.app from this source. Needs an Apple chip Mac with macOS 14 or newer, Xcode's Command Line Tools and Python 3.12 or newer.
#   ./build.sh          KARG with the free 35B
#   ./build.sh --mock   the window with a stand-in model, for working on the interface
# KARG Trace (shared history) is included when Node.js 22.15 or newer is installed. The app uses the Python in .venv here, so keep this folder.
set -euo pipefail
cd "$(dirname "$0")"; ROOT=$PWD; APP=dist/KARG.app; R=$APP/Contents/Resources; T=arm64-apple-macos14.0
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -c 'import numpy, tokenizers, cryptography, websockets' 2>/dev/null || .venv/bin/pip install -r requirements.txt
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$R" build
swiftc -O -target $T -o "$APP/Contents/MacOS/KARG" app/main.swift -framework Cocoa -framework WebKit -framework Speech -framework AVFoundation
cp -R backend ui engine "$R/"; mkdir -p "$R/backend/bin"; rm -rf "$R"/backend/{tests,__pycache__} "$R"/backend/test_*.py
swiftc -O -target $T -o "$R/backend/bin/kern-render" app/render.swift
swiftc -O -target $T -o "$R/backend/bin/kern-ocr" app/ocr.swift -framework Vision -framework AppKit
swiftc -O -target $T -o "$R/backend/bin/kern-pdf" app/pdftext.swift -framework PDFKit
if NODE=$(command -v node) && "$NODE" -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>22||a===22&&b>=15?0:1)'; then
  mkdir -p "$R/trace/bin"; cp -R trace/src trace/public trace/package.json "$R/trace/"; ln -s "$NODE" "$R/trace/bin/karg-trace"
else echo "note: no Node.js 22.15 or newer, so this build has no shared history"; fi
if [ ! -f build/KARG.icns ]; then
  swift app/icon.swift ui/karg-helmet.svg build/icon.png; mkdir -p build/KARG.iconset
  for s in 16 32 128 256 512; do
    sips -z $s $s build/icon.png --out build/KARG.iconset/icon_${s}x${s}.png >/dev/null
    sips -z $((s*2)) $((s*2)) build/icon.png --out build/KARG.iconset/icon_${s}x${s}@2x.png >/dev/null
  done
  iconutil -c icns build/KARG.iconset -o build/KARG.icns
fi
cp build/KARG.icns "$R/"
V=$(sed -n "s/^APP_VERSION = '\(.*\)'/\1/p" backend/license.py)
{ echo "PYTHON=$ROOT/.venv/bin/python"; echo "ENGINE_DIR=$ROOT/engine"; if [ "${1:-}" = --mock ]; then echo "MOCK=1"; fi; } > "$R/kern.conf"
cat > "$APP/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>KARG</string>
  <key>CFBundleIdentifier</key><string>ai.karg.app.source</string>
  <key>CFBundleExecutable</key><string>KARG</string>
  <key>CFBundleIconFile</key><string>KARG</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$V</string>
  <key>CFBundleVersion</key><string>8</string>
  <key>CFBundleURLTypes</key><array><dict><key>CFBundleURLName</key><string>KARG invite</string><key>CFBundleURLSchemes</key><array><string>karg</string></array></dict></array>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>KARG listens only while the microphone button is on, to type what you say.</string>
  <key>NSSpeechRecognitionUsageDescription</key><string>KARG turns what you say into text in the message box.</string>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
P
codesign --force --sign - "$APP"
echo "built $APP"
