# Mac app

Like Owned First, Receipt Dashboard opens in a standalone AppKit window backed by WebKit. Launch it from the Dock or Finder. It reuses the server for the same workspace or starts one if needed. If a different workspace or service is using the address, the app refuses the connection.

```bash
python3 macos/build.py --install
```

- The installer places the app at `~/Applications/Receipt Dashboard.app`. Its display name is **Receipt Dashboard** (영수증 대시보드).
- Build output and the ZIP for this Mac are in `work/macos/`. When replacing an installed version, the installer saves the previous app as `work/macos/previous-*.app`.
- The default interpreter is `$HOME/.receipt-calendar-matcher/venv/bin/python`. Use `--python` to select another interpreter or `--project-root` to select the workspace.
- On another Mac, install the project, configure your local settings and rebuild the app on that machine. Receipts, the database, review history and invoices stay in the workspace across app updates.
- Close the window and reopen it from the Dock. Quitting the app leaves the local server running. After restarting the Mac, open the app to start the server again. Installation does not add a login item.
- Choose **View → Reconnect** (보기 → 다시 연결) or press **⌘R** to retry the connection.
- The app supports file selection, confirmation dialogs and choosing where to save downloads.
- A separately authorized chat automation checks Gmail for Samsung Card messages on a schedule.
- For launch problems, see `data/dashboard/app-launch.log`. Server logs are in `data/dashboard/server.log`.
- Keep the machine-specific `Runtime.plist`, app bundles, ZIP archives and screenshots of actual data out of public Git.
