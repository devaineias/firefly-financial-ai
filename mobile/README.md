# Android receipt scanner (v0.3.1)

A Flutter interface with native Kotlin image analysis and Android storage picker. Build the Android project with your local Flutter SDK instead of committing generated Gradle files or a signing key. The scanner can be used without the desktop stack online.

[![Download APK](https://img.shields.io/badge/Download-Android%20APK-3DDC84?style=for-the-badge&logo=android&logoColor=white)](https://github.com/devAineias/firefly-financial-ai/releases)

## Build

Install Flutter, Android SDK, and a compatible JDK, and verify `flutter doctor -v`. Use a fresh project so the installed SDK generates its own Gradle/AGP configuration. Recent Android build tools may need JDK 21; keep the application JVM target set to the generated compatible value. This release's setup script adapts to the generated Material import.

From the source repository:

```sh
bash mobile/setup.sh "$HOME/development/receipt_scanner_public"
cd "$HOME/development/receipt_scanner_public"
flutter devices
flutter run --release
```

Enable Android USB debugging only while developing. For a manually installed APK:

```sh
flutter build apk --release
adb install -r build/app/outputs/flutter-apk/app-release.apk
```

A release-signed APK is available on the [GitHub Releases](https://github.com/devAineias/firefly-financial-ai/releases) page, alongside a SHA-256 checksum for integrity verification. The Android application ID and Kotlin namespace are `org.devaineias.receipt_scanner` starting with scanner v0.3.1 (combined release v0.1.0-beta.2). Android treats earlier installations as separate apps; this is not an in-place APK update. Verify or export any unsynced receipts before uninstalling an old app, and reselect your export folder in the new app. The receiptpack format and desktop compatibility are unchanged.

The setup script requires a fresh directory. Maintainers with an existing generated public Flutter project from beta.1 can use `python3 mobile/migrate-namespace.py /path/to/receipt_scanner_public --check` to preview the namespace migration, then rerun without `--check`. The migration retains the existing Gradle signing configuration and does not read or modify signing credentials. Back up or version your generated source privately first.

For a signed release, use your own private signing configuration. Never commit `key.properties`, signing keys or generated APKs to Git.

## Use

Choose your local export folder. Configure Syncthing separately, to synchronize into the desktop's `local/inbox` (do not exclude `.receiptpack`). Quick mode captures one image, optionally crops and corrects perspective, and exports a JPEG. Scan mode continuously collects up to six photos with overlapping views. Start at the header, move slowly toward the payment footer, stop and review, remove bad photos or resume if needed. The capture UI does not require alignment or stitching. The scan exports a single ordered ZIP bundle, not six separate receipts. Temporary `.part` files are ignored by the desktop.

Review all original photos for complete coverage and readability before discarding the physical receipt. Automatic frame selection, full coverage verification and on-device OCR are not guaranteed/implemented. Unsaved capture state is temporary. Keep the receipt if any text is unreadable. Original-photo archival is optional; the local archive can be cleared in settings.

## Data contract

A `.receiptpack` is a ZIP of `frame-01.jpg` … `frame-06.jpg` in capture order, 1–6 original JPEGs. Limits: 20 MiB per image, 60 MiB total uncompressed, 64 MiB bundle. The desktop validates sizes and names and does not extract arbitrary paths. Images are processed independently, Qwen receives ordered images and a human verifies the final product list. Exact bundle digests prevent repeat ingestion; separate overlapping bundles are not automatically proven duplicates.

## Tests

`bash mobile/test-quality.sh` runs pure JVM Kotlin tests for quality heuristics, paper geometry/registration and ZIP serialization (requires `kotlinc` and Java). The complete Flutter/Android build and device camera behavior need testing on your device. The native geometry/stitching functions are retained, but stitching is not required in the current continuous capture workflow. No on-device NPU integration is included.
