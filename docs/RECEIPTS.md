# Receipt capture and import

The local worker accepts JPEG, PNG, WebP or `.receiptpack` files. It ignores hidden temporary files, symlinks, recent writes and previously seen exact digests. A file in the inbox is not automatically a financial transaction: manual approval is required.

## Photographing receipts

Use good lighting, capture the whole receipt, and ensure the smallest prices and payment text can be read. Long receipts can be captured in several overlapping photos. The Android scanner collects 1–6 high-resolution JPEGs in an ordered ZIP bundle with the `.receiptpack` extension; it does not require successful stitching. Preserve the paper if any text is missing. Quality metrics are heuristics, not coverage guarantees.

Maximum ordinary image size is 20 MiB and 45 MP input; bundle photos allow up to 64 MP JPEG input with safe decoder-level downsampling, 20 MiB per photo, 60 MiB total uncompressed and 64 MiB container. Processing resolution is bounded. Syncthing/inbox ingestion is preferable for large bundles. The archive stores original images or bundles; Firefly receives the receipt image or a labelled overview of the photo set.

## Review

1. Verify the header, date, merchant, currency and printed total.
2. Verify payment method and account. A remembered card ending can preselect the account only with corroborated OCR; cash mappings require matching evidence or manual selection. Conflicts and unrecognised values require review.
3. Check every physical product row, quantity, unit price, net amount, discounts and VAT. Optional barcodes and metadata can be cleared if unknown. Receipt total reconciliation is necessary but does not prove complete extraction.
4. Correct categories and budgets. Select item-level splitting for mixed purchases. A single unreconciled import can use the verified total only, with explicit confirmation and no unreliable itemised notes.
5. Remember a product only after confirming its name and category; opt into cross-shop barcode recognition only for supported codes and verified associations. Identical barcode purchases may be legitimate distinct lines.
6. Check for existing Firefly transactions before approving a new withdrawal. Attachment-only mode does not modify existing transaction amount or categories. If an import is uncertain, inspect Firefly before retrying; do not blindly repeat it.

## Verification

The pipeline uses Tesseract with Greek/English, optional improved OCR/footer scan, and Qwen vision. Python checks masked card endings, quantities, decimal arithmetic, discounts, EAN checksums, and available printed counts/VAT evidence. AB-style receipts can trigger a bounded focused transcription retry on cropped sections when incomplete. Disable that extra inference with `RECEIPT_RETRY_INCOMPLETE=0` in `.env` and recreate the sorter. This is format-specific support, not a general receipt parser.

## Purchase history

`/history` shows approved reconciled new imports; optional verified quantity/unit-price/VAT/barcode data and linked discounts are recorded as snapshots in SQLite. They are never additional ledger spending. Existing receipts, attachment-only imports, and Firefly edits/refunds are not backfilled automatically. Filter historical printed unit prices by identical billed units and currencies. Unknown discounts are not zero.

Back up `local/state` and `local/config` privately, preferably while the receipt sorter is stopped; the state includes receipts, OCR, mappings and the database. Keep backup and synced original photos outside version control.
