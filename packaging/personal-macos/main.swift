import AppKit
import WebKit

private let appName = "David's KiroCrew"

enum Profile: String, CaseIterable {
    case claude, codex, kiro

    var title: String {
        switch self {
        case .claude: return "Claude Code"
        case .codex: return "Codex"
        case .kiro:
            if let model = Bundle.main.object(forInfoDictionaryKey: "CrewKiroModel") as? String, !model.isEmpty {
                return "Kiro Agent (\(model))"
            }
            return "Kiro Agent"
        }
    }

}

enum LaunchFailure: LocalizedError {
    case message(String)
    var errorDescription: String? {
        switch self { case .message(let text): return text }
    }
}

struct Reply: Decodable {
    var url: URL?
    var profile: String?
    var error: String?
}

enum Destination: String {
    case sessions, new
    var path: String { self == .sessions ? "/sessions" : "/chat" }
}

// One ordinary gateway per harness. Only this application's pipes carry its launch links.
final class PrivateGateway {
    private let profile: Profile
    private let work: DispatchQueue
    private var process: Process?
    private var input: FileHandle?
    private var output: FileHandle?

    init(_ profile: Profile) {
        self.profile = profile
        work = DispatchQueue(label: "io.github.davidhendi.kirocrew." + profile.rawValue)
    }

    private func start() throws {
        guard let resources = Bundle.main.resourceURL else {
            throw LaunchFailure.message("The app's resource directory is missing.")
        }
        let python = resources.appendingPathComponent("runtime/bin/python3.12")
        let task = Process()
        task.executableURL = python
        task.arguments = ["-I", "-B", resources.appendingPathComponent("gateway.py").path, profile.rawValue]
        task.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
        var env = ProcessInfo.processInfo.environment
        for key in ["PYTHONPATH", "PYTHONHOME", "KIROCREW_HOME", "KIROCREW_PORT"] {
            env.removeValue(forKey: key)
        }
        let configured = Bundle.main.object(forInfoDictionaryKey: "CrewToolDirectories") as? [String] ?? []
        let nodeDirectory = resources.appendingPathComponent("bin").path
        env["KIROCREW_BUNDLED_KAS_DIR"] = resources.appendingPathComponent("kas").path
        if profile == .kiro, let model = Bundle.main.object(forInfoDictionaryKey: "CrewKiroModel") as? String {
            task.arguments?.append(contentsOf: ["--model", model])
        }
        env["PATH"] = ([nodeDirectory] + configured + [env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"]).joined(separator: ":")
        if profile == .claude {
            env["CLAUDE_AGENT_ACP_BIN"] = resources.appendingPathComponent("claude-acp/node_modules/@agentclientprotocol/claude-agent-acp/dist/index.js").path
        }
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        task.environment = env
        let requests = Pipe()
        let replies = Pipe()
        task.standardInput = requests
        task.standardOutput = replies
        task.standardError = FileHandle.nullDevice
        try task.run()
        process = task
        input = requests.fileHandleForWriting
        output = replies.fileHandleForReading
    }

    func request(_ destination: Destination, completion: @escaping (Result<URL, Error>) -> Void) {
        work.async {
            let result = Result { () throws -> URL in
                if self.process?.isRunning != true { try self.start() }
                guard let input = self.input, let output = self.output else {
                    throw LaunchFailure.message("Couldn't connect to the private gateway.")
                }
                try input.write(contentsOf: Data((destination.rawValue + "\n").utf8))
                var line = Data()
                while !line.contains(10) {
                    let chunk = output.availableData
                    guard !chunk.isEmpty, line.count + chunk.count <= 65536 else {
                        throw LaunchFailure.message("The private gateway stopped before opening the chat.")
                    }
                    line.append(chunk)
                }
                let reply = try JSONDecoder().decode(Reply.self, from: line)
                if let error = reply.error { throw LaunchFailure.message(error) }
                guard reply.profile == self.profile.rawValue, let url = reply.url,
                      url.scheme == "http", url.host == "localhost", url.port != nil,
                      url.path == destination.path, url.user == nil, url.password == nil else {
                    throw LaunchFailure.message("Crew returned an invalid local session.")
                }
                return url
            }
            DispatchQueue.main.async { completion(result) }
        }
    }

    func stop() {
        // EOF lets the bridge gracefully stop the gateway it owns, including on app exit.
        try? input?.close()
    }
}

final class App: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, NSWindowDelegate,
                 WKScriptMessageHandler, NSMenuItemValidation {
    private final class Chat {
        let profile: Profile
        let destination: Destination
        let label: String
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1160, height: 780),
                              styleMask: [.titled, .closable, .resizable, .miniaturizable], backing: .buffered, defer: false)
        let switcher = NSPopUpButton(frame: .zero, pullsDown: true)
        var nextProfile: Profile
        var port: Int?
        var creating = false

        init(profile: Profile, destination: Destination, label: String) {
            self.profile = profile
            self.nextProfile = profile
            self.destination = destination
            self.label = label
        }
    }

    private var gateways: [Profile: PrivateGateway] = [:]
    private var chats: [Chat] = []
    private var chatCounts: [Profile: Int] = [:]

    func applicationDidFinishLaunching(_ notification: Notification) {
        makeMenus()
        openSessions()
    }

    private func openSessions() {
        let saved = UserDefaults.standard.string(forKey: "lastHarness") ?? ""
        openWindow(profile: Profile(rawValue: saved) ?? .claude, destination: .sessions)
    }

    private func makeMenus() {
        let bar = NSMenu()
        NSApp.mainMenu = bar
        func menu(_ title: String) -> NSMenu {
            let item = NSMenuItem()
            bar.addItem(item)
            let menu = NSMenu(title: title)
            item.submenu = menu
            return menu
        }
        menu(appName).addItem(withTitle: "Quit " + appName, action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let file = menu("File")
        let new = file.addItem(withTitle: "New Chat", action: #selector(newFromMenu), keyEquivalent: "n")
        new.target = self
        file.addItem(withTitle: "Close Window", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        let edit = menu("Edit")
        for (title, selector, key) in [("Undo", "undo:", "z"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"),
                                       ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")] {
            edit.addItem(withTitle: title, action: Selector(selector), keyEquivalent: key)
        }
        let windows = menu("Window")
        windows.addItem(withTitle: "Arrange Chats Side by Side", action: #selector(arrangeChats), keyEquivalent: "").target = self
        windows.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        NSApp.windowsMenu = windows
    }

    @objc private func newFromMenu() {
        let focused = NSApp.keyWindow ?? NSApp.mainWindow
        guard let current = chats.first(where: { $0.window === focused }) ?? chats.last else {
            openSessions()
            return
        }
        newChat(from: current)
    }

    private func newChat(from source: Chat) {
        guard !source.creating else { return }
        source.creating = true
        syncDashboard(source)
        openWindow(profile: source.nextProfile, destination: .new) {
            source.creating = false
            self.syncDashboard(source)
        }
    }

    private func openWindow(profile: Profile, destination: Destination, completion: @escaping () -> Void = {}) {
        var label = "Sessions"
        if destination == .new {
            let number = (chatCounts[profile] ?? 0) + 1
            chatCounts[profile] = number
            label = number == 1 ? profile.title : "\(profile.title) \(number)"
        }
        let chat = Chat(profile: profile, destination: destination, label: label)
        let window = chat.window
        window.title = "\(label) — \(appName)"
        window.tabbingMode = .disallowed
        window.delegate = self
        window.isReleasedWhenClosed = false
        chat.switcher.addItem(withTitle: "Open Chats")
        chat.switcher.setAccessibilityLabel("Open chats")
        chat.switcher.sizeToFit()
        let accessory = NSTitlebarAccessoryViewController()
        accessory.view = chat.switcher
        accessory.layoutAttribute = .right
        window.addTitlebarAccessoryViewController(accessory)
        if let previous = chats.last?.window {
            window.cascadeTopLeft(from: NSPoint(x: previous.frame.minX + 24, y: previous.frame.maxY - 24))
        } else {
            window.center()
        }
        chats.append(chat)
        window.makeKeyAndOrderFront(nil)
        updateSwitchers()
        connect(chat, completion: completion)
    }

    private func connect(_ chat: Chat, completion: @escaping () -> Void = {}) {
        showStatus("Opening \(chat.label)…", in: chat)
        let gateway = gateways[chat.profile] ?? PrivateGateway(chat.profile)
        gateways[chat.profile] = gateway
        gateway.request(chat.destination) { result in
            defer { completion() }
            guard self.chats.contains(where: { $0 === chat }) else { return }
            switch result {
            case .success(let url):
                chat.port = url.port
                self.loadDashboard(url, in: chat)
                if chat.destination == .new {
                    UserDefaults.standard.set(chat.profile.rawValue, forKey: "lastHarness")
                }
            case .failure(let error):
                self.showStatus(error.localizedDescription, in: chat, retry: true)
            }
        }
    }

    private func showStatus(_ text: String, in chat: Chat, retry: Bool = false) {
        let root = NSView()
        let label = NSTextField(wrappingLabelWithString: text)
        label.preferredMaxLayoutWidth = 440
        let stack = NSStackView(views: [label])
        stack.orientation = .vertical
        if retry {
            stack.addArrangedSubview(NSButton(title: "Try Again", target: self, action: #selector(retryConnection(_:))))
        }
        root.addSubview(stack)
        stack.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([stack.centerXAnchor.constraint(equalTo: root.centerXAnchor),
                                     stack.centerYAnchor.constraint(equalTo: root.centerYAnchor)])
        chat.window.contentView = root
    }

    @objc private func retryConnection(_ sender: NSButton) {
        if let chat = chats.first(where: { $0.window === sender.window }) { connect(chat) }
    }

    private func loadDashboard(_ url: URL, in chat: Chat) {
        let config = WKWebViewConfiguration()
        let choices = Profile.allCases.map { ["id": $0.rawValue, "title": $0.title] }
        if let asset = Bundle.main.url(forResource: "harness-picker", withExtension: "js"),
           let script = try? String(contentsOf: asset, encoding: .utf8),
           let data = try? JSONEncoder().encode(choices) {
            let options = String(decoding: data, as: UTF8.self)
            let source = "(\(script))(\(options), '\(chat.nextProfile.rawValue)')"
            config.userContentController.addUserScript(WKUserScript(source: source, injectionTime: .atDocumentStart,
                                                                    forMainFrameOnly: true, in: .defaultClient))
            for name in ["pickHarness", "newChat"] {
                config.userContentController.add(self, contentWorld: .defaultClient, name: name)
            }
        }
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        chat.window.contentView = web
        web.load(URLRequest(url: url))
    }

    private func updateSwitchers() {
        for chat in chats {
            guard let menu = chat.switcher.menu else { continue }
            menu.removeAllItems()
            menu.addItem(withTitle: "Open Chats", action: nil, keyEquivalent: "")
            for choice in chats {
                let item = menu.addItem(withTitle: choice.label, action: #selector(focusChat(_:)), keyEquivalent: "")
                item.target = self
                item.tag = choice.window.windowNumber
                item.state = choice.window === chat.window ? .on : .off
            }
            menu.addItem(.separator())
            menu.addItem(withTitle: "Arrange Chats Side by Side", action: #selector(arrangeChats), keyEquivalent: "").target = self
        }
    }

    @objc private func focusChat(_ sender: NSMenuItem) {
        guard let window = chats.first(where: { $0.window.windowNumber == sender.tag })?.window else { return }
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
    }

    private var tileableWindows: [NSWindow] {
        chats.filter { $0.destination == .new || ($0.window.contentView as? WKWebView)?.url?.path.hasPrefix("/chat") == true }
            .map(\.window).filter { !$0.styleMask.contains(.fullScreen) }
    }

    func validateMenuItem(_ menuItem: NSMenuItem) -> Bool {
        menuItem.action != #selector(arrangeChats) || tileableWindows.count >= 2
    }

    @objc private func arrangeChats() {
        let windows = tileableWindows
        guard windows.count >= 2, let screen = NSApp.keyWindow?.screen ?? NSScreen.main else { return }
        let area = screen.visibleFrame
        let columns = Int(ceil(sqrt(Double(windows.count))))
        let rows = (windows.count + columns - 1) / columns
        let height = area.height / CGFloat(rows)
        for (index, window) in windows.enumerated() {
            let row = index / columns
            let width = area.width / CGFloat(min(columns, windows.count - row * columns))
            let frame = NSRect(x: area.minX + CGFloat(index % columns) * width,
                               y: area.maxY - CGFloat(row + 1) * height, width: width, height: height)
            if window.isMiniaturized { window.deminiaturize(nil) }
            window.setFrame(frame.integral, display: true)
            window.orderFront(nil)
        }
    }

    private func syncDashboard(_ chat: Chat) {
        guard let web = chat.window.contentView as? WKWebView else { return }
        web.callAsyncJavaScript("globalThis.updateHarnessPicker?.(id, busy)",
                                arguments: ["id": chat.nextProfile.rawValue, "busy": chat.creating],
                                in: nil, in: .defaultClient, completionHandler: nil)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if let chat = chats.first(where: { $0.window === webView.window }) { syncDashboard(chat) }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, let window = message.webView?.window,
              let chat = chats.first(where: { $0.window === window }) else { return }
        let origin = message.frameInfo.securityOrigin
        guard origin.protocol == "http", origin.host == "localhost", origin.port == chat.port,
              let id = message.body as? String, let profile = Profile(rawValue: id) else { return }
        chat.nextProfile = profile
        if message.name == "newChat" { newChat(from: chat) }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard action.targetFrame?.isMainFrame != false else { decisionHandler(.allow); return }
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if let chat = chats.first(where: { $0.window === webView.window }), url.scheme == "http",
           url.host == "localhost", url.port == chat.port {
            decisionHandler(.allow)
        } else {
            if action.navigationType == .linkActivated && url.scheme == "https" {
                NSWorkspace.shared.open(url)
            }
            decisionHandler(.cancel)
        }
    }

    func windowWillClose(_ notification: Notification) {
        guard let window = notification.object as? NSWindow else { return }
        chats.removeAll { $0.window === window }
        updateSwitchers()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            if let window = chats.last?.window {
                if window.isMiniaturized { window.deminiaturize(nil) }
                window.makeKeyAndOrderFront(nil)
            } else {
                openSessions()
            }
        }
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        gateways.values.forEach { $0.stop() }
    }
}

let app = NSApplication.shared
let delegate = App()
app.setActivationPolicy(.regular)
app.delegate = delegate
app.run()
