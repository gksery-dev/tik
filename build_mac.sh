#!/bin/bash
set -e
cd "$(dirname "$0")"
python3 -m pip install -r requirements.txt
NAME="OtoTiklayici_v$(python3 -c 'from version import VERSION; print(VERSION)')"
python3 -m PyInstaller --clean --noconfirm OtoTiklayici_v1.5.spec
codesign --force --deep --sign - "dist/$NAME.app"
STAGING=$(mktemp -d)
trap 'rm -rf "$STAGING"' EXIT
cp -R "dist/$NAME.app" "$STAGING/"
ln -s /Applications "$STAGING/Applications"
hdiutil create -volname "$NAME" -srcfolder "$STAGING" -ov -format UDZO "dist/$NAME.dmg"
