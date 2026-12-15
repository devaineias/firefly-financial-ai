#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
DEST="${1:?Usage: bash mobile/setup.sh /path/to/receipt_scanner}"
for dependency in flutter python3; do
    if ! command -v "$dependency" >/dev/null 2>&1; then
        echo "Error: $dependency is not installed or missing from PATH." >&2
        exit 1
    fi
done
if [[ -e "$DEST" ]]; then echo 'Destination already exists; choose a fresh directory.' >&2; exit 1; fi
mkdir -p "$(dirname -- "$DEST")"
flutter create --no-pub --platforms=android --org org.devaineias --project-name receipt_scanner "$DEST"
# Choose the SDK's own generated Material import. Do not force a legacy Gradle template.
if grep -q 'package:material_ui/material_ui.dart' "$DEST/lib/main.dart"; then
  cp "$ROOT/lib/main.dart" "$DEST/lib/main.dart"
else
  sed 's@package:material_ui/material_ui.dart@package:flutter/material.dart@' "$ROOT/lib/main.dart" > "$DEST/lib/main.dart"
fi
NATIVE="$DEST/android/app/src/main/kotlin/org/devaineias/receipt_scanner"
mkdir -p "$NATIVE" "$DEST/quality-tests"
cp "$ROOT/native/"*.kt "$NATIVE/"
cp "$ROOT/tests/"*.kt "$DEST/quality-tests/"
cp "$ROOT/test-quality.sh" "$DEST/"
rm -f "$DEST/test/widget_test.dart"
python3 - "$DEST/android/app/src/main/AndroidManifest.xml" "$DEST/pubspec.yaml" <<'PY'
import re, sys
from pathlib import Path
p=Path(sys.argv[1]);s=p.read_text()
s=s.replace('<application','<uses-permission android:name="android.permission.CAMERA" />\n    <uses-feature android:name="android.hardware.camera" android:required="true" />\n    <application android:allowBackup="false"',1)
s=s.replace('android:label="receipt_scanner"','android:label="Receipt Scanner"');p.write_text(s)
p=Path(sys.argv[2]); s=p.read_text()
s,n=re.subn(r'^version:.*$', 'version: 0.3.1+2', s, flags=re.M)
if n != 1: raise SystemExit('Expected one version entry in generated pubspec.yaml')
p.write_text(s)
PY
cd "$DEST"
flutter pub add camera
if grep -q 'package:material_ui/material_ui.dart' lib/main.dart && ! grep -q '^  material_ui:' pubspec.yaml; then flutter pub add material_ui; fi
flutter analyze lib
printf '\nBuild with flutter run --release. See mobile/README.md in the source repository.\n'
