import AppKit
import WebKit
import UniformTypeIdentifiers

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    var window: NSWindow!
    var webView: WKWebView!
    var launcher: Process?
    var attempts = 0
    var generation = 0
    var started = false
    let origin = URL(string: "http://127.0.0.1:8769")!
    var settings: [String: String] = [:]

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let appItem = NSMenuItem(); appItem.submenu = NSMenu()
        appItem.submenu?.addItem(withTitle: "영수증 대시보드 종료", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(appItem)
        let file = NSMenuItem()
        file.submenu = NSMenu(title: "파일")
        let exportItem = file.submenu?.addItem(withTitle: "인보이스 PDF로 내보내기…", action: #selector(exportInvoicePDF), keyEquivalent: "")
        exportItem?.target = self
        menu.addItem(file)
        let edit = NSMenuItem(); edit.submenu = NSMenu(title: "편집")
        for (title, action, key) in [("실행 취소", "undo:", "z"), ("잘라내기", "cut:", "x"), ("복사", "copy:", "c"), ("붙여넣기", "paste:", "v"), ("모두 선택", "selectAll:", "a")] {
            edit.submenu?.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
        }
        menu.addItem(edit)
        let view = NSMenuItem(); view.submenu = NSMenu(title: "보기")
        view.submenu?.addItem(withTitle: "다시 연결", action: #selector(reconnect), keyEquivalent: "r")
        view.submenu?.addItem(withTitle: "확대", action: #selector(zoomIn), keyEquivalent: "+")
        view.submenu?.addItem(withTitle: "축소", action: #selector(zoomOut), keyEquivalent: "-")
        view.submenu?.addItem(withTitle: "실제 크기", action: #selector(zoomReset), keyEquivalent: "0")
        menu.addItem(view); NSApp.mainMenu = menu
        if let url = Bundle.main.url(forResource: "Runtime", withExtension: "plist"),
           let data = try? Data(contentsOf: url),
           let value = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: String] { settings = value }
        let config = WKWebViewConfiguration(); config.websiteDataStore = .default()
        webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = self; webView.uiDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 860), styleMask: [.titled,.closable,.miniaturizable,.resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.title = "영수증 대시보드"; window.minSize = NSSize(width: 480, height: 600)
        window.contentView = webView; window.setFrameAutosaveName("ReceiptDashboardMainWindow")
        window.center(); window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
        reconnect()
    }
    @objc func exportInvoicePDF() {
        let picker = NSOpenPanel()
        picker.title = "저장한 인보이스 선택"
        picker.allowedContentTypes = [UTType(filenameExtension: "docx")!]
        guard picker.runModal() == .OK, let source = picker.url else { return }
        let save = NSSavePanel()
        save.allowedContentTypes = [.pdf]
        save.directoryURL = source.deletingLastPathComponent()
        save.nameFieldStringValue = source.deletingPathExtension().lastPathComponent + ".pdf"
        guard save.runModal() == .OK, let destination = save.url else { return }
        let candidates = [settings["PDFConverter"], "/Applications/LibreOffice.app/Contents/MacOS/soffice",
                          "/opt/homebrew/bin/soffice", "/usr/local/bin/soffice"]
        guard let converter = candidates.compactMap({ $0 }).first(where: FileManager.default.isExecutableFile),
              let helper = Bundle.main.url(forResource: "invoice_pdf", withExtension: "py"),
              let python = settings["PythonPath"] else {
            let alert = NSAlert()
            alert.messageText = "PDF 변환 도구를 찾지 못했습니다. LibreOffice 설치를 확인해 주세요."
            alert.runModal()
            return
        }
        DispatchQueue.global(qos: .userInitiated).async {
            let process = Process()
            process.executableURL = URL(fileURLWithPath: python)
            process.arguments = [helper.path, source.path, destination.path, converter]
            process.standardError = FileHandle.nullDevice
            let succeeded: Bool
            do {
                try process.run()
                process.waitUntilExit()
                succeeded = process.terminationStatus == 0
            } catch { succeeded = false }
            DispatchQueue.main.async {
                if succeeded { NSWorkspace.shared.open(destination) }
                else {
                    let alert = NSAlert()
                    alert.messageText = "PDF를 저장하지 못했습니다. Word 파일과 저장 위치를 확인해 주세요."
                    alert.runModal()
                }
            }
        }
    }
    @objc func zoomIn() { webView.pageZoom = min(2, webView.pageZoom + 0.1) }
    @objc func zoomOut() { webView.pageZoom = max(0.65, webView.pageZoom - 0.1) }
    @objc func zoomReset() { webView.pageZoom = 1 }
    @objc func reconnect() {
        generation += 1; attempts = 0; started = false
        showMessage("영수증 대시보드를 여는 중입니다…", "저장된 월별 자료와 검토 상태에 연결합니다.")
        guard let root = settings["ProjectRoot"], let python = settings["PythonPath"], settings["RootID"] != nil,
              FileManager.default.fileExists(atPath: root + "/config.yaml"), FileManager.default.isExecutableFile(atPath: python) else {
            showError("작업 폴더 또는 Python 실행 환경을 찾지 못했습니다. 기존 자료는 그대로 보존됩니다. 앱을 만든 작업 폴더에서 다시 빌드해주세요."); return
        }
        connect(generation)
    }
    func connect(_ ticket: Int) {
        var request = URLRequest(url: origin.appendingPathComponent("api/health")); request.timeoutInterval = 2
        URLSession.shared.dataTask(with: request) { data, response, error in
            DispatchQueue.main.async {
                guard ticket == self.generation else { return }
                if let response = response as? HTTPURLResponse {
                    guard response.statusCode == 200, let data = data,
                          let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                          value["app"] as? String == "receipt-dashboard", [self.settings["RootID"], self.settings["RootIDDecomposed"]].compactMap({ $0 }).contains(value["root_id"] as? String ?? "") else {
                        self.showError("다른 앱 또는 다른 작업 폴더가 연결 주소를 사용 중입니다. 기존 서비스를 종료하거나 설정을 확인해주세요."); return
                    }
                    self.webView.load(URLRequest(url: self.origin)); return
                }
                if !self.started {
                    self.started = true
                    guard self.startService() else { return }
                }
                self.attempts += 1
                if self.attempts < 40 {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.connect(ticket) }
                } else { self.showError("로컬 서비스를 시작하지 못했습니다. 보기 → 다시 연결을 선택하거나 작업 폴더의 data/dashboard/app-launch.log를 확인해주세요.") }
            }
        }.resume()
    }
    func startService() -> Bool {
        guard let root = settings["ProjectRoot"], let python = settings["PythonPath"] else { return false }
        let process = Process(); process.executableURL = URL(fileURLWithPath: python)
        process.currentDirectoryURL = URL(fileURLWithPath: root)
        process.arguments = ["-m", "receipt_calendar_matcher.dashboard", "--config", root + "/config.yaml", "--background"]
        var env = ProcessInfo.processInfo.environment
        env["PYTHONPATH"] = root + "/src"; env["PYTHONDONTWRITEBYTECODE"] = "1"
        process.environment = env; process.standardInput = FileHandle.nullDevice
        let logDir = URL(fileURLWithPath: root).appendingPathComponent("data/dashboard")
        do {
            try FileManager.default.createDirectory(at: logDir, withIntermediateDirectories: true)
            let path = logDir.appendingPathComponent("app-launch.log").path
            if !FileManager.default.fileExists(atPath: path) { FileManager.default.createFile(atPath: path, contents: nil, attributes: [.posixPermissions: 0o600]) }
            let log = try FileHandle(forWritingTo: URL(fileURLWithPath: path)); log.seekToEndOfFile()
            process.standardOutput = log; process.standardError = log
            try process.run(); launcher = process; try? log.close()
            return true
        } catch { showError("로컬 서비스를 시작하지 못했습니다. 작업 폴더의 접근 권한과 실행 환경을 확인해주세요."); return false }
    }
    func showMessage(_ title: String, _ message: String) {
        webView.loadHTMLString("<html lang='ko'><meta charset='utf-8'><body style='font:18px -apple-system;padding:60px;background:#f4f6fa;color:#213b35'><h1>\(title)</h1><p>\(message)</p></body></html>", baseURL: nil)
    }
    func showError(_ text: String) { showMessage("연결을 확인해주세요", text) }
    func local(_ url: URL) -> Bool { url.scheme == "http" && url.host == "127.0.0.1" && url.port == 8769 }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if url.scheme == "blob" || (local(url) && action.shouldPerformDownload) { decisionHandler(.download); return }
        if url.scheme == "about" || local(url) { decisionHandler(.allow); return }
        if action.navigationType == .linkActivated && ["https", "http"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        decisionHandler(.cancel)
    }
    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let attachment = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition")?.lowercased().contains("attachment") ?? false
        decisionHandler(!response.canShowMIMEType || attachment ? .download : .allow)
    }
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url {
            if local(url) { webView.load(action.request) }
            else if ["http", "https"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        }
        return nil
    }
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert(); alert.messageText = message; alert.addButton(withTitle: "확인")
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert(); alert.messageText = message; alert.addButton(withTitle: "확인"); alert.addButton(withTitle: "취소")
        alert.beginSheetModal(for: window) { result in completionHandler(result == .alertFirstButtonReturn) }
    }
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel(); panel.allowsMultipleSelection = parameters.allowsMultipleSelection; panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { result in completionHandler(result == .OK ? panel.urls : nil) }
    }
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel(); panel.nameFieldStringValue = URL(fileURLWithPath: suggestedFilename).lastPathComponent
        panel.beginSheetModal(for: window) { result in completionHandler(result == .OK ? panel.url : nil) }
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if window.isMiniaturized { window.deminiaturize(nil) }; window.makeKeyAndOrderFront(nil); return true
    }
    // The detached local server is shared with the browser. Closing this window
    // must not interrupt a collection/reconciliation/write already in progress.
}
let app = NSApplication.shared
let delegate = AppDelegate()
app.setActivationPolicy(.regular); app.delegate = delegate; app.run()
