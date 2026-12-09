# Galaxy S24 receipt inbox

Use a dedicated FolderSync folder pair. Do not connect the entire Gallery, the application root, archives or `tax_handoff`.

- Phone: `Pictures/Receipts_Inbox`
- Google Drive: `Business_Receipts/text/inbox/android`
- Mac: the same inbox inside the local Drive app folder; download/make available offline in Drive for desktop.

The Mac dashboard reads this inbox every minute while its server is running. Files must finish downloading (at least five seconds without a recent write, plus unchanged metadata during reading). It preserves source bytes, deduplicates by SHA-256 and retains original-name provenance. Root files and direct `YYYY-MM` folders are accepted; generated/nested folders and symlinks are excluded. A folder month or valid filename date is only a collection-month hint. With neither, the first ingestion month in Asia/Seoul is used. Receipt date edits and existing judgments take precedence in settlement.

## One-time phone setup

1. Install FolderSync from its official Google Play listing and connect your receipts Google Drive account. Review the requested account and file permissions on the phone.
2. Select only the two folders above. Start with deletion sync disabled. Enable a periodic schedule and Wi-Fi if preferred; retain checksum and file-size validation and the temporary-file transfer setting.
3. Add a disposable test photo to the phone folder. Check FolderSync success, its presence in Drive, and the dashboard's inbox count and archived-copy verification. This does not confirm month-wide completeness.
4. To reuse an empty folder, configure this dedicated pair as **Two-way**, with **Sync deletions** and **Do deletions after file transfers** only after the test succeeds. Test deletion propagation with the disposable test file, verifying the retained test copy first. Do not connect the accountant folder to this pair. Avoid mirror/upload-then-delete modes that would clear input before settlement.
5. Keep normal camera images separate; put receipt photos into this dedicated album/folder. The Mac cannot configure Samsung's camera or verify the phone's background-sync settings.

## Month-end cleanup

Invoice sending is explicitly confirmed and final Dext Excel registered. Connect receipts to final Dext rows or documented non-submission, then create and verify the tax folder. The **Approve archiving** (보관 승인) step previews exact original file paths. Only the explicit **Clean up** (정리) action Trashes validated inbox files and any other selected redundant originals; it never clears the whole inbox. Unrelated/new files stay. A two-way FolderSync pair subsequently propagates the removal to the phone; local Trash success does not prove Drive or phone synchronization. Android Trash preservation is not guaranteed. The verified tax copies, final Excel and filename mapping remain outside the synchronized inbox, and the Mac Trash is not emptied.

Current dashboard connection label is deliberately **Phone connection unverified** (폰 연결 미확인): local file presence cannot prove phone configuration or deletion propagation. Complete the phone-side upload and cleanup test before treating the full connection as live.

Official setup: https://foldersync.io/docs/help/quickstart/
Settings: https://foldersync.io/docs/help/v2/folderpairsettings/
