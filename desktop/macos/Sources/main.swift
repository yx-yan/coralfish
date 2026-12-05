// ResearchOS for macOS: a window around the local ResearchOS server.
//
// On launch it reuses a ResearchOS server already listening on 127.0.0.1 (for example scripts/dev.sh),
// or starts one from the repository it was built from, through a login shell so the vendor CLIs
// (claude, codex, agy) are on PATH. The server only listens on loopback. Quitting stops the server
// this app started, never one it found running. Server output: ~/Library/Logs/ResearchOS/server.log.

import Cocoa
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    let root: String = Bundle.main.object(forInfoDictionaryKey: "ResearchOSRoot") as? String ?? ""
    let port: Int = Bundle.main.object(forInfoDictionaryKey: "ResearchOSPort") as? Int ?? 8000
    var base: URL { URL(string: "http://127.0.0.1:\(port)/")! }
    let logURL = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Logs/ResearchOS/server.log")

    var window: NSWindow!
    var web: WKWebView!
    var server: Process?
    var titleObservation: NSKeyValueObservation?
    var downloads: [WKDownload: URL] = [:]
    var quitting = false

    // MARK: launch

    func applicationDidFinishLaunching(_ note: Notification) {
        buildMenu()
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        web.setValue(false, forKey: "drawsBackground")

        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1400, height: 900),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        window.title = "ResearchOS"
        window.contentView = web
        window.setFrameAutosaveName("ResearchOSMain")
        if !window.setFrameUsingName("ResearchOSMain") { window.center() }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        // The page title carries the number of approvals and manual prompts waiting: "(2) ...".
        titleObservation = web.observe(\.title, options: [.new]) { [weak self] view, _ in
            guard let self, let title = view.title, !title.isEmpty else { return }
            self.window.title = title.replacingOccurrences(of: "YanX ResearchOS", with: "ResearchOS")
            let count = title.hasPrefix("(") ? String(title.dropFirst().prefix { $0.isNumber }) : ""
            NSApp.dockTile.badgeLabel = count.isEmpty ? nil : count
        }

        status("Starting ResearchOS…", detail: "Looking for a running server on 127.0.0.1:\(port).")
        healthy { [weak self] ok in
            guard let self else { return }
            if ok { _ = self.web.load(URLRequest(url: self.base)) } else { self.startServer() }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ note: Notification) {
        quitting = true
        guard let server, server.isRunning else { return }
        server.terminate()  // SIGTERM: uvicorn shuts down; a running job is marked interrupted on restart
        let deadline = Date().addingTimeInterval(5)
        while server.isRunning && Date() < deadline { usleep(100_000) }
        if server.isRunning { kill(server.processIdentifier, SIGKILL) }
    }

    // MARK: server

    func healthy(_ done: @escaping (Bool) -> Void) {
        var req = URLRequest(url: base.appendingPathComponent("api/health"))
        req.timeoutInterval = 1
        URLSession.shared.dataTask(with: req) { data, resp, _ in
            let ok = (resp as? HTTPURLResponse)?.statusCode == 200
                && String(data: data ?? Data(), encoding: .utf8)?.contains("\"ok\"") == true
            DispatchQueue.main.async { done(ok) }
        }.resume()
    }

    func startServer() {
        let fm = FileManager.default
        let python = "\(root)/backend/.venv/bin/python"
        guard fm.isExecutableFile(atPath: python) else {
            return fail("The backend is not set up.",
                        detail: "Expected \(python). Run scripts/setup.sh in \(root), then open ResearchOS again.")
        }
        guard fm.fileExists(atPath: "\(root)/frontend/dist/index.html") else {
            return fail("The interface is not built.",
                        detail: "Run `make -C desktop/macos install` (it builds frontend/dist) in \(root).")
        }
        try? fm.createDirectory(at: logURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        if !fm.fileExists(atPath: logURL.path) { fm.createFile(atPath: logURL.path, contents: nil) }
        guard let log = try? FileHandle(forWritingTo: logURL) else {
            return fail("Cannot write the server log.", detail: logURL.path)
        }
        log.seekToEndOfFile()
        log.write("\n=== ResearchOS.app started the server at \(Date()) ===\n".data(using: .utf8)!)

        status("Starting ResearchOS…", detail: "Starting the local server from \(root).")
        let p = Process()
        // A login shell gives the server the PATH of a terminal, so the vendor CLIs are found.
        p.executableURL = URL(fileURLWithPath: "/bin/zsh")
        p.arguments = ["-lc", "cd \"$RESEARCHOS_APP_ROOT/backend\" && exec .venv/bin/python -m app"]
        var env = ProcessInfo.processInfo.environment
        env["RESEARCHOS_APP_ROOT"] = root
        env["RESEARCHOS_PORT"] = String(port)
        env["RESEARCHOS_HOST"] = "127.0.0.1"
        p.environment = env
        p.standardOutput = log
        p.standardError = log
        p.terminationHandler = { [weak self] proc in
            DispatchQueue.main.async {
                guard let self, self.server === proc, !self.quitting else { return }
                self.server = nil
                self.fail("The ResearchOS server stopped (exit \(proc.terminationStatus)).",
                          detail: "Reopen the app to start it again. Details: \(self.logURL.path)")
            }
        }
        do { try p.run() } catch {
            return fail("Could not start the server.", detail: error.localizedDescription)
        }
        server = p
        waitForServer(tries: 0)
    }

    func waitForServer(tries: Int) {
        healthy { [weak self] ok in
            guard let self else { return }
            if ok {
                _ = self.web.load(URLRequest(url: self.base))
                return
            }
            guard self.server?.isRunning == true else { return }  // the termination handler reports it
            if tries > 200 {
                return self.fail("The server did not answer within 60 seconds.", detail: "See \(self.logURL.path).")
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.waitForServer(tries: tries + 1) }
        }
    }

    // MARK: status pages

    func status(_ title: String, detail: String, error: Bool = false) {
        let esc = { (s: String) in
            s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
        }
        let html = """
        <html><head><meta charset="utf-8"><style>
        body{font:14px -apple-system,sans-serif;display:flex;align-items:center;justify-content:center;
        height:100vh;margin:0;color:#3f3f46;background:#fafafa}
        @media(prefers-color-scheme:dark){body{background:#09090b;color:#d4d4d8}}
        .box{text-align:center;max-width:560px} h1{font-size:17px;font-weight:600;margin:16px 0 6px}
        .logo{width:56px;height:56px;border-radius:12px;background:#4f46e5;margin:auto}
        p{color:#71717a;line-height:1.5} .err h1{color:#dc2626}
        </style></head><body><div class="box \(error ? "err" : "")"><div class="logo"></div>
        <h1>\(esc(title))</h1><p>\(esc(detail))</p></div></body></html>
        """
        _ = web.loadHTMLString(html, baseURL: nil)
    }

    func fail(_ title: String, detail: String) { status(title, detail: detail, error: true) }

    // MARK: navigation: keep the app on ResearchOS, everything else in the default browser

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if action.shouldPerformDownload { return decisionHandler(.download) }
        guard let url = action.request.url else { return decisionHandler(.allow) }
        if url.scheme == "about" || url.host == "127.0.0.1" || url.host == "localhost" {
            return decisionHandler(.allow)
        }
        NSWorkspace.shared.open(url)
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let disposition = (response.response as? HTTPURLResponse)?
            .value(forHTTPHeaderField: "Content-Disposition") ?? ""
        decisionHandler(disposition.lowercased().hasPrefix("attachment") || !response.canShowMIMEType
                        ? .download : .allow)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation nav: WKNavigation!, withError error: Error) {
        if server == nil || server?.isRunning == false {
            fail("Cannot reach ResearchOS.", detail: "\(error.localizedDescription) Reopen the app to start it again.")
        }
    }

    // MARK: downloads (workflow export, files) go to ~/Downloads

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let dir = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
        let name = (suggestedFilename as NSString).lastPathComponent
        var url = dir.appendingPathComponent(name.isEmpty ? "download" : name)
        var n = 1
        let stem = url.deletingPathExtension().lastPathComponent, ext = url.pathExtension
        while FileManager.default.fileExists(atPath: url.path) {
            url = dir.appendingPathComponent("\(stem) (\(n))" + (ext.isEmpty ? "" : ".\(ext)"))
            n += 1
        }
        downloads[download] = url
        completionHandler(url)
    }

    func downloadDidFinish(_ download: WKDownload) {
        if let url = downloads.removeValue(forKey: download) {
            NSWorkspace.shared.activateFileViewerSelecting([url])
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        downloads.removeValue(forKey: download)
        alert("Download failed", error.localizedDescription)
    }

    // MARK: JavaScript dialogs and file pickers (WKWebView shows none by itself)

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        alert("ResearchOS", message)
        completionHandler()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert()
        a.messageText = message
        a.addButton(withTitle: "OK")
        a.addButton(withTitle: "Cancel")
        completionHandler(a.runModal() == .alertFirstButtonReturn)
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (String?) -> Void) {
        let a = NSAlert()
        a.messageText = prompt
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 24))
        field.stringValue = defaultText ?? ""
        a.accessoryView = field
        a.addButton(withTitle: "OK")
        a.addButton(withTitle: "Cancel")
        completionHandler(a.runModal() == .alertFirstButtonReturn ? field.stringValue : nil)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    func webView(_ webView: WKWebView, createWebViewWith config: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { NSWorkspace.shared.open(url) }  // target=_blank
        return nil
    }

    func alert(_ title: String, _ text: String) {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = text
        a.runModal()
    }

    // MARK: menu

    @objc func reload() {
        if web.url?.host == "127.0.0.1" { _ = web.reload() } else { _ = web.load(URLRequest(url: base)) }
    }
    @objc func openInBrowser() { NSWorkspace.shared.open(web.url?.host == "127.0.0.1" ? web.url! : base) }
    @objc func showLog() { NSWorkspace.shared.open(logURL) }
    @objc func goBack() { _ = web.goBack() }
    @objc func goForward() { _ = web.goForward() }

    func buildMenu() {
        let main = NSMenu()
        func submenu(_ title: String, _ items: [NSMenuItem]) {
            let item = NSMenuItem()
            let menu = NSMenu(title: title)
            items.forEach(menu.addItem)
            item.submenu = menu
            main.addItem(item)
        }
        func entry(_ title: String, _ action: Selector?, _ key: String, _ mods: NSEvent.ModifierFlags = .command)
            -> NSMenuItem {
            let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
            i.keyEquivalentModifierMask = mods
            return i
        }
        submenu("ResearchOS", [
            entry("About ResearchOS", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), ""),
            .separator(),
            entry("Hide ResearchOS", #selector(NSApplication.hide(_:)), "h"),
            entry("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
            .separator(),
            entry("Quit ResearchOS", #selector(NSApplication.terminate(_:)), "q"),
        ])
        // Without an Edit menu, Cmd+C / Cmd+V do nothing in a web view.
        submenu("Edit", [
            entry("Undo", Selector(("undo:")), "z"),
            entry("Redo", Selector(("redo:")), "z", [.command, .shift]),
            .separator(),
            entry("Cut", #selector(NSText.cut(_:)), "x"),
            entry("Copy", #selector(NSText.copy(_:)), "c"),
            entry("Paste", #selector(NSText.paste(_:)), "v"),
            entry("Select All", #selector(NSText.selectAll(_:)), "a"),
        ])
        submenu("View", [
            entry("Reload", #selector(reload), "r"),
            entry("Back", #selector(goBack), "["),
            entry("Forward", #selector(goForward), "]"),
            .separator(),
            entry("Open in Browser", #selector(openInBrowser), "o", [.command, .shift]),
            entry("Show Server Log", #selector(showLog), "l", [.command, .shift]),
        ])
        submenu("Window", [
            entry("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            entry("Zoom", #selector(NSWindow.performZoom(_:)), ""),
        ])
        NSApp.mainMenu = main
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
