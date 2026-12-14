#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ -d "$ROOT/native" ]]; then N="$ROOT/native"; T="$ROOT/tests"; else N="$ROOT/android/app/src/main/kotlin/org/fireflyfinancialai/receipt_scanner"; T="$ROOT/quality-tests"; fi
JAR=$(mktemp --suffix=.jar); trap 'rm -f "$JAR"' EXIT
kotlinc "$N/Quality.kt" "$N/Geometry.kt" "$N/ReceiptPack.kt" "$T/QualityTest.kt" "$T/GeometryTest.kt" "$T/ReceiptPackTest.kt" -include-runtime -d "$JAR"
for test in QualityTest GeometryTest ReceiptPackTest; do java -cp "$JAR" "org.fireflyfinancialai.receipt_scanner.${test}Kt"; done
