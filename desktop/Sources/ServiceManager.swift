import AppKit
import Combine
import Foundation
import ServiceManagement

@MainActor
final class ServiceManager: ObservableObject {
    static let shared = ServiceManager()
    @Published var page: Destination = .dashboard
    @Published var states: [ServiceKind: Bool] = [:]
    @Published var panelReady = false
    @Published var authenticated = false
    @Published var accountName = "尚未登录"
    @Published var administrator = "尚未选择"
    @Published var relayEnabled = false
    @Published var busy = false
    @Published var lastError: String?
    @Published var event = "准备好，让消息开始流动。"
    @Published var logText = "暂无日志。启动服务后，运行记录将显示在这里。"
    @Published var logSource: ServiceKind = .bot
    @Published var launchAtLogin = SMAppService.mainApp.status == .enabled
    @Published var autoStart = UserDefaults.standard.bool(forKey: "autoStartServices") {
        didSet { UserDefaults.standard.set(autoStart, forKey: "autoStartServices") }
    }
    let panelURL = URL(string: "http://127.0.0.1:18766/agent")!
    let resources = Bundle.main.resourceURL!
    let dataURL: URL
    private var children: [ServiceKind: Process] = [:]
    private var logHandles: [ServiceKind: FileHandle] = [:]
    private var polling: Task<Void, Never>?
    private var refreshing = false
    private var stopping = false
    private let session: URLSession

    init() {
        let override = ProcessInfo.processInfo.environment["WECHAT_DESKTOP_DATA"]
        dataURL = override.map { URL(fileURLWithPath: $0, isDirectory: true) }
            ?? FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent("Library/Application Support/AIChat", isDirectory: true)
        let config = URLSessionConfiguration.ephemeral
        config.connectionProxyDictionary = [:]
        config.timeoutIntervalForRequest = 3
        config.timeoutIntervalForResource = 5
        session = URLSession(configuration: config)
    }
    var appVersion: String { Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "1.0.1" }
    var runningCount: Int { states.values.filter { $0 }.count }
    var isRunning: Bool { runningCount > 0 }
    var engine: URL { resources.appendingPathComponent("engine") }
    var python: URL { resources.appendingPathComponent("runtime/bin/python3") }

    func activate() {
        guard polling == nil else { return }
        do { try prepareData() } catch { lastError = error.localizedDescription }
        polling = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh()
                try? await Task.sleep(nanoseconds: 2_500_000_000)
            }
        }
        if autoStart { Task { await startAll() } }
    }
    private func prepareData() throws {
        let fm = FileManager.default
        for folder in [dataURL, dataURL.appendingPathComponent("secrets"), dataURL.appendingPathComponent("data"),
                       dataURL.appendingPathComponent("agent-wechat")] {
            try fm.createDirectory(at: folder, withIntermediateDirectories: true,
                                   attributes: [.posixPermissions: 0o700])
        }
        let config = dataURL.appendingPathComponent("config.local.toml")
        if !fm.fileExists(atPath: config.path) {
            try """
            # WeChat Relay Desktop. Managed locally; never stored inside the app bundle.
            [wechat]
            transport = "agent-wechat"
            agent_wechat_url = "http://127.0.0.1:18774"

            [relay]
            enabled = false
            owner = ""

            """.write(to: config, atomically: true, encoding: .utf8)
            try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: config.path)
        }
        let keys = dataURL.appendingPathComponent("secrets/keys.toml")
        if !fm.fileExists(atPath: keys.path) {
            try fm.copyItem(at: engine.appendingPathComponent("wxbot/shipped/examples/keys.toml"), to: keys)
            try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: keys.path)
        }
    }
    private var environment: [String: String] {
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = resources.appendingPathComponent("tools").path + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["WECHAT_REPLY_DIR"] = dataURL.path
        env["AGENT_WECHAT_DATA_DIR"] = dataURL.appendingPathComponent("agent-wechat").path
        env["PYTHONPATH"] = resources.appendingPathComponent("dependencies").path + ":" + engine.path
        env["PYTHONNOUSERSITE"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        env["LANG"] = "zh_CN.UTF-8"
        env["SSL_CERT_FILE"] = resources.appendingPathComponent("dependencies/certifi/cacert.pem").path
        env.removeValue(forKey: "PYTHONHOME")
        return env
    }
    private func launch(_ kind: ServiceKind) throws {
        if children[kind]?.isRunning == true { return }
        let p = Process()
        p.currentDirectoryURL = dataURL
        p.environment = environment
        switch kind {
        case .wechat:
            p.executableURL = resources.appendingPathComponent("tools/wx")
            p.arguments = ["serve", "--data-dir", dataURL.appendingPathComponent("agent-wechat").path,
                           "--listen", "127.0.0.1:18774"]
        case .panel:
            p.executableURL = python
            p.arguments = ["-s", engine.appendingPathComponent("panel/server.py").path, "serve", "--port", "18766"]
        case .bot:
            p.executableURL = python
            p.arguments = ["-s", engine.appendingPathComponent("monitor.py").path, "run"]
        }
        let log = dataURL.appendingPathComponent("data/" + kind.logFile)
        if !FileManager.default.fileExists(atPath: log.path) {
            FileManager.default.createFile(atPath: log.path, contents: nil, attributes: [.posixPermissions: 0o600])
        }
        let output = try FileHandle(forWritingTo: log)
        try output.seekToEnd()
        p.standardOutput = output
        p.standardError = output
        p.terminationHandler = { [weak self] process in
            Task { @MainActor in
                guard let self, self.children[kind] === process else { return }
                self.states[kind] = false
                if !self.stopping && process.terminationStatus != 0 {
                    self.event = "\(kind.title)已退出，请查看运行日志。"
                    self.lastError = "\(kind.title)启动或运行失败（退出码 \(process.terminationStatus)）。请在「运行日志」中查看详情。"
                }
            }
        }
        do { try p.run() } catch { try? output.close(); throw error }
        try? logHandles[kind]?.close()
        children[kind] = p
        logHandles[kind] = output
        states[kind] = true
    }
    func startAll() async {
        guard !busy else { return }
        busy = true; stopping = false
        defer { busy = false }
        do {
            try prepareData()
            // Refuse occupied ports instead of attaching to or stopping another installation.
            if children[.panel]?.isRunning != true, await portAnswers(18766) {
                throw ManagerError.message("端口 18766 已被其他程序占用。请停止占用程序后重试。")
            }
            if children[.wechat]?.isRunning != true, await portAnswers(18774) {
                throw ManagerError.message("端口 18774 已被其他程序占用。请停止占用程序后重试。")
            }
            try launch(.wechat)
            try launch(.panel)
            try launch(.bot)
            event = "服务已启动。首次使用请先扫码登录，再选择管理员。"
            await refresh()
        } catch { lastError = error.localizedDescription; event = "启动未完成，请查看提示或运行日志。" }
    }
    func stopAll() async {
        guard !busy else { return }
        busy = true; stopping = true
        defer { busy = false; stopping = false }
        let owned = Array(children.values)
        for p in owned where p.isRunning { p.terminate() }
        for _ in 0..<50 {
            if owned.allSatisfy({ !$0.isRunning }) { break }
            try? await Task.sleep(nanoseconds: 100_000_000)
        }
        for p in owned where p.isRunning { kill(p.processIdentifier, SIGKILL) }
        for handle in logHandles.values { try? handle.close() }
        children.removeAll(); logHandles.removeAll()
        states = [:]; panelReady = false; authenticated = false
        accountName = "尚未登录"; event = "服务已停止，配置和聊天记录已保留。"
        refreshLog()
    }
    func restartAll() async { guard !busy else { return }; await stopAll(); await startAll() }
    private func portAnswers(_ port: Int) async -> Bool {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/")!)
        request.timeoutInterval = 0.7
        return (try? await session.data(for: request)) != nil
    }
    private func json(_ path: String) async -> [String: Any]? {
        guard let url = URL(string: "http://127.0.0.1:18766" + path),
              let (data, response) = try? await session.data(from: url),
              (response as? HTTPURLResponse)?.statusCode == 200 else { return nil }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }
    func refresh() async {
        guard !refreshing else { return }
        refreshing = true
        defer { refreshing = false }
        for kind in ServiceKind.allCases { states[kind] = children[kind]?.isRunning == true }
        if states[.panel] == true, let c = await json("/api/agent/config") {
            panelReady = true
            let r = ((c["shared"] as? [String: Any])?["relay"] as? [String: Any]) ?? [:]
            relayEnabled = (c["private_mode"] as? [String: Any])?["effective"] as? Bool ?? (r["enabled"] as? Bool ?? false)
            let owner = r["owner"] as? String ?? ""
            administrator = owner.isEmpty ? "尚未选择" : (c["chat_names"] as? [String: String])?[owner] ?? owner
            if let wx = await json("/api/agent/wechat/status") {
                authenticated = wx["authenticated"] as? Bool ?? false
                accountName = authenticated ? (wx["nickname"] as? String).flatMap { $0.isEmpty ? nil : $0 }
                    ?? (wx["username"] as? String) ?? "助手已登录" : "等待扫码登录"
            }
        } else { panelReady = false }
        refreshLog()
    }
    func refreshLog() {
        let url = dataURL.appendingPathComponent("data/" + logSource.logFile)
        guard let file = try? FileHandle(forReadingFrom: url) else {
            logText = "暂无日志。启动服务后，运行记录将显示在这里。"; return
        }
        defer { try? file.close() }
        let size = (try? file.seekToEnd()) ?? 0
        try? file.seek(toOffset: size > 160_000 ? size - 160_000 : 0)
        let data = (try? file.readToEnd()) ?? Data()
        logText = data.isEmpty ? "当前还没有新的日志。" : String(decoding: data, as: UTF8.self)
    }
    func openData() { NSWorkspace.shared.open(dataURL) }
    func openPanelInBrowser() {
        var url = URLComponents(url: panelURL, resolvingAgainstBaseURL: false)!
        url.queryItems = [URLQueryItem(name: "workspace", value: page == .relay ? "relay" : "ai")]
        NSWorkspace.shared.open(url.url!)
    }
    func copyLogs() { NSPasteboard.general.clearContents(); NSPasteboard.general.setString(logText, forType: .string) }
    func setLogin(_ enabled: Bool) {
        do {
            if enabled { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
            launchAtLogin = SMAppService.mainApp.status == .enabled
            if enabled && SMAppService.mainApp.status == .requiresApproval { SMAppService.openSystemSettingsLoginItems() }
        } catch { launchAtLogin = SMAppService.mainApp.status == .enabled; lastError = error.localizedDescription }
    }
}

enum ManagerError: LocalizedError {
    case message(String)
    var errorDescription: String? { if case .message(let text) = self { return text }; return nil }
}
enum ServiceKind: String, CaseIterable, Identifiable {
    case wechat, bot, panel
    var id: String { rawValue }
    var title: String { switch self { case .wechat: return "微信连接"; case .bot: return "消息助手"; case .panel: return "AI回复" } }
    var subtitle: String { switch self { case .wechat: return "连接与扫码登录"; case .bot: return "双向中转与智能回复"; case .panel: return "配置、会话与管理员" } }
    var symbol: String { switch self { case .wechat: return "bubble.left.and.bubble.right"; case .bot: return "arrow.triangle.branch"; case .panel: return "rectangle.3.group" } }
    var logFile: String { switch self { case .wechat: return "wechat.log"; case .bot: return "monitor.log"; case .panel: return "panel.log" } }
}
enum Destination: String, CaseIterable, Identifiable {
    case dashboard, relay, panel, logs, settings
    var id: String { rawValue }
    var title: String { switch self { case .dashboard: return "运行概览"; case .relay: return "私聊中转"; case .panel: return "AI回复"; case .logs: return "运行日志"; case .settings: return "偏好设置" } }
    var symbol: String { switch self { case .dashboard: return "square.grid.2x2"; case .relay: return "arrow.left.arrow.right"; case .panel: return "bubble.left.and.bubble.right"; case .logs: return "text.alignleft"; case .settings: return "slider.horizontal.3" } }
    var detail: String { switch self { case .dashboard: return "所有服务，一目了然。"; case .relay: return "选一个管理员，接住每一条私聊。"; case .panel: return "扫码登录、管理会话与配置助手。"; case .logs: return "查看本机服务的实时运行记录。"; case .settings: return "把工作方式调整成你喜欢的样子。" } }
}
