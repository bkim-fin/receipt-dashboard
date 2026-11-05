#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$ROOT_DIR/build"

swiftc "$ROOT_DIR/helpers/ReceiptOCR.swift" \
  -framework Foundation -framework AppKit -framework Vision -framework PDFKit \
  -o "$ROOT_DIR/build/receipt_ocr"

swiftc "$ROOT_DIR/helpers/CalendarEvents.swift" \
  -framework Foundation -framework EventKit \
  -o "$ROOT_DIR/build/calendar_events"

echo "Built helpers in $ROOT_DIR/build"

swiftc "$ROOT_DIR/helpers/DashboardCalendar.swift" -framework Foundation -framework EventKit -o "$ROOT_DIR/build/dashboard_calendar"
swiftc "$ROOT_DIR/helpers/InvoicePdfText.swift" -framework Foundation -framework PDFKit -o "$ROOT_DIR/build/invoice_pdf_text"
