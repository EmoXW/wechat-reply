import SwiftUI
import AppKit

#if !DESIGN_PREVIEW
@main
struct AIChatApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @StateObject private var manager = ServiceManager.shared
    @Environment(\.openWindow) private var openWindow

    var body: some Scene {
        Window("AIChat", id: "main") {
            ShellView().environmentObject(manager)
                .frame(minWidth: 1020, minHeight: 700)
                .tint(Palette.green)
                .onAppear { manager.activate() }
                .background(MainWindowLifecycle())
        }
        .defaultSize(width: 1180, height: 790)
        .windowStyle(.hiddenTitleBar)
        .windowToolbarStyle(.unifiedCompact)
        .commands {
            CommandGroup(replacing: .appSettings) {
                Button("偏好设置…") { manager.page = .settings; showWindow() }.keyboardShortcut(",")
            }
            CommandMenu("服务") {
                Button("启动全部服务") { Task { await manager.startAll() } }.disabled(manager.busy)
                Button("停止全部服务") { Task { await manager.stopAll() } }.disabled(manager.busy)
                Button("重启全部服务") { Task { await manager.restartAll() } }.disabled(manager.busy)
                Divider()
                Button("打开数据目录") { manager.openData() }
            }
        }
        MenuBarExtra("AIChat", systemImage: "bubble.left.and.bubble.right") {
            Text(manager.isRunning ? "AIChat · \(manager.runningCount)/3 服务运行中" : "AIChat · 已停止")
            Divider()
            Button("显示控制台") { showWindow() }
            Button("私聊中转设置") { manager.page = .relay; showWindow() }
            Divider()
            Button("启动全部服务") { Task { await manager.startAll() } }.disabled(manager.busy || manager.runningCount == 3)
            Button("停止全部服务") { Task { await manager.stopAll() } }.disabled(manager.busy || !manager.isRunning)
            Button("重启服务") { Task { await manager.restartAll() } }.disabled(manager.busy)
            Divider()
            Button("退出并停止服务") { NSApplication.shared.terminate(nil) }.keyboardShortcut("q")
        }
    }
    private func showWindow() {
        NSApp.setActivationPolicy(.regular)
        openWindow(id: "main")
        NSApp.activate(ignoringOtherApps: true)
    }
}

#endif

// Observe only the main SwiftUI window, leaving its existing delegate intact.
struct MainWindowLifecycle: NSViewRepresentable {
    func makeNSView(context: Context) -> WindowObserverView { WindowObserverView() }
    func updateNSView(_ view: WindowObserverView, context: Context) {}
}

@MainActor
final class WindowObserverView: NSView {
    private var closeObserver: NSObjectProtocol?
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        if let closeObserver { NotificationCenter.default.removeObserver(closeObserver) }
        closeObserver = nil
        guard let window else { return }
        closeObserver = NotificationCenter.default.addObserver(
            forName: NSWindow.willCloseNotification, object: window, queue: .main
        ) { _ in
            MainActor.assumeIsolated { NSApp.setActivationPolicy(.accessory) }
        }
    }
    deinit {
        if let closeObserver { NotificationCenter.default.removeObserver(closeObserver) }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var exiting = false
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if exiting { return .terminateNow }
        exiting = true
        Task {
            while ServiceManager.shared.busy { try? await Task.sleep(nanoseconds: 100_000_000) }
            await ServiceManager.shared.stopAll()
            sender.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }
}

struct ShellView: View {
    @EnvironmentObject var m: ServiceManager
    var body: some View {
        HStack(spacing: 0) {
            sidebar
            VStack(spacing: 0) {
                header
                Group {
                    switch m.page {
                    case .dashboard: DashboardView()
                    case .relay, .panel: PanelScreen(relayOnly: m.page == .relay)
                    case .logs: LogScreen()
                    case .settings: SettingsScreen()
                    }
                }.frame(maxWidth: .infinity, maxHeight: .infinity)
            }.background(Palette.canvas)
        }
        .foregroundStyle(Palette.ink)
        .preferredColorScheme(.light)
        .alert("需要处理", isPresented: Binding(get: { m.lastError != nil }, set: { if !$0 { m.lastError = nil } })) {
            Button("查看日志") { m.page = .logs; m.lastError = nil }
            Button("知道了", role: .cancel) { m.lastError = nil }
        } message: { Text(m.lastError ?? "") }
    }
    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 36, height: 36)
                VStack(alignment: .leading, spacing: 4) {
                    Text("AIChat").font(.system(size: 17, weight: .semibold)).tracking(-0.3)
                    Text("LOCAL AI ASSISTANT").font(.system(size: 7, weight: .medium, design: .monospaced))
                        .tracking(0.9).foregroundStyle(Palette.muted.opacity(0.7))
                }
            }.padding(.top, 40).padding(.bottom, 30).padding(.horizontal, 23)
            Text("工作空间").font(.system(size: 10, weight: .medium)).foregroundStyle(Palette.muted.opacity(0.8))
                .padding(.horizontal, 25).padding(.bottom, 11)
            ForEach(Destination.allCases) { page in
                Button {
                    withAnimation(.easeInOut(duration: 0.16)) { m.page = page }
                } label: {
                    HStack(spacing: 11) {
                        LineIcon(page.symbol, size: 17).foregroundStyle(m.page == page ? Palette.ink : Palette.muted)
                            .frame(width: 22)
                        Text(page.title).font(.system(size: 12, weight: m.page == page ? .medium : .regular))
                        Spacer()
                    }
                    .foregroundStyle(m.page == page ? Palette.ink : Color(hex: 0x636B74))
                    .padding(.horizontal, 13).padding(.vertical, 11)
                    .background(m.page == page ? Palette.selected : .clear, in: RoundedRectangle(cornerRadius: 9))
                }.buttonStyle(SidebarButtonStyle()).padding(.horizontal, 13).padding(.bottom, 4)
            }
            Spacer()
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 7) {
                    Circle().fill(m.isRunning ? Palette.green : Palette.muted.opacity(0.6)).frame(width: 5, height: 5)
                    Text(m.isRunning ? "\(m.runningCount) 个服务运行中" : "服务尚未启动").font(.system(size: 10))
                }.foregroundStyle(Color(hex: 0x626B73))
                Text("本地运行 · 数据由你掌握").font(.system(size: 9)).foregroundStyle(Palette.muted)
                HStack { Text("v\(m.appVersion)"); Spacer(); Text("APPLE SILICON") }
                    .font(.system(size: 7, design: .monospaced)).tracking(0.8).foregroundStyle(Palette.muted.opacity(0.6))
            }.padding(15).frame(maxWidth:.infinity, alignment:.leading)
                .background(.white.opacity(0.6), in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.line, lineWidth: 1))
                .padding(15).padding(.bottom, 11)
        }
        .frame(width: 222)
        .background { ZStack { Rectangle().fill(.ultraThinMaterial); Palette.sidebar.opacity(0.9) } }
        .overlay(alignment: .trailing) { Rectangle().fill(Palette.divider).frame(width: Palette.hairline) }
    }
    private var header: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 6) {
                Text("工作台  /  \(m.page.title)").font(.system(size: 10, weight: .medium)).foregroundStyle(Palette.muted)
                Text(m.page.title).font(.system(size: 22, weight: .medium)).tracking(-0.4)
            }
            Spacer()
            LineLabel(title: "仅在本机运行", icon: "lock.shield").font(.system(size: 11)).foregroundStyle(Palette.muted)
            Button { Task { await m.refresh() } } label: { LineIcon("arrow.clockwise", size: 15).frame(width: 30, height: 30) }
                .buttonStyle(.plain).background(.white, in: RoundedRectangle(cornerRadius: 9)).overlay(RoundedRectangle(cornerRadius: 9).stroke(Palette.line))
                .help("刷新运行状态").accessibilityLabel("刷新运行状态").padding(.leading, 13)
        }.padding(.horizontal, 28).padding(.top, 27).padding(.bottom, 21)
    }
}

struct DashboardView: View {
    @EnvironmentObject var m: ServiceManager
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                hero
                HStack(spacing: 12) {
                    ForEach(ServiceKind.allCases) { kind in serviceCard(kind) }
                }
                HStack(alignment: .top, spacing: 16) {
                    relayCard.frame(maxWidth: .infinity, alignment: .leading)
                    quickStart.frame(width: 300, alignment: .leading)
                }
                HStack(spacing: 8) {
                    LineIcon("info.circle", size: 13).foregroundStyle(Palette.green)
                    Text(m.event).foregroundStyle(Palette.muted)
                    Spacer()
                    Text("ON YOUR MAC").font(.system(size: 8, weight: .medium, design: .monospaced)).tracking(1.5).foregroundStyle(Palette.muted.opacity(0.6))
                }.font(.system(size: 11)).padding(.top, 2)
            }.padding(.horizontal, 28).padding(.bottom, 25)
        }
    }
    private var hero: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 6) {
                    Circle().fill(Palette.green).frame(width: 4, height: 4)
                    Text("CONNECTED CONVERSATIONS").tracking(1.4)
                }.font(.system(size: 7, weight: .medium, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.68)).padding(.horizontal, 8).padding(.vertical, 4)
                    .background(.white.opacity(0.055), in: Capsule())
                    .overlay(Capsule().strokeBorder(.white.opacity(0.12), lineWidth: 0.5))
                Text("让消息，自然抵达。").font(.system(size: 27, weight: .medium)).tracking(-0.85).foregroundStyle(.white)
                Text("一个助手，连接两端。\n收消息、转给你，再把回复送回对方。")
                    .font(.system(size: 11)).lineSpacing(4).foregroundStyle(.white.opacity(0.63))
                HStack(spacing: 10) {
                    Button { Task { if m.runningCount == 3 { await m.stopAll() } else { await m.startAll() } } } label: {
                        HStack(spacing: 7) {
                            if m.busy { ProgressView().controlSize(.small) }
                            else { LineIcon(m.runningCount == 3 ? "stop" : "play", size: 11) }
                            Text(m.busy ? "正在处理…" : m.runningCount == 3 ? "停止服务" : "一键启动")
                        }
                    }.buttonStyle(HeroButtonStyle()).disabled(m.busy)
                    Button { m.page = .relay } label: {
                        HStack(spacing: 6) { Text("中转设置"); LineIcon("arrow.up.right", size: 11) }
                    }.buttonStyle(HeroButtonStyle(secondary: true))
                }
            }.layoutPriority(1)
            Spacer(minLength: 12)
            RelayArtwork().frame(width: 298, height: 158).allowsHitTesting(false).accessibilityHidden(true)
        }.frame(height: 154).padding(.horizontal, 26).padding(.vertical, 18)
            .frame(maxWidth: .infinity)
            .background { HeroSurface() }
            .clipShape(RoundedRectangle(cornerRadius: 16))
            .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(.white.opacity(0.12), lineWidth: 1).allowsHitTesting(false))
    }
    private func serviceCard(_ kind: ServiceKind) -> some View {
        let running = m.states[kind] == true
        let ready = kind == .wechat ? m.authenticated : kind == .panel ? m.panelReady : running && m.authenticated
        return HStack(alignment: .top, spacing: 11) {
            LineIcon(kind.symbol, size: 17).foregroundStyle(Color(hex: 0x68766F))
                .frame(width: 29, height: 29).background(Palette.canvas, in: RoundedRectangle(cornerRadius: 8))
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 6) {
                    Text(kind.title).font(.system(size: 12, weight: .medium))
                    Spacer(minLength: 2)
                    statusPill(ready ? "运行中" : running ? "准备中" : "已停止", color: ready ? Palette.green : running ? .orange : Palette.muted)
                }
                Text(kind == .wechat && running ? m.accountName : kind.subtitle)
                    .font(.system(size: 10)).foregroundStyle(Palette.muted).lineLimit(1)
            }
        }.padding(15).frame(maxWidth: .infinity, minHeight: 77, alignment: .leading).nativeCard()
    }
    private var relayCard: some View {
        VStack(alignment: .leading, spacing: 17) {
            HStack { Text("私聊中转").font(.system(size: 14, weight: .semibold)); Spacer(); statusPill(m.relayEnabled ? "全局已开启" : "尚未开启", color: m.relayEnabled ? Palette.green : Palette.muted) }
            HStack(spacing: 0) {
                endpoint("person.crop.circle", "所有好友")
                Spacer(); LineIcon("arrow.right", size: 13).foregroundStyle(Palette.muted.opacity(0.6)); Spacer()
                endpoint("bubble.left.and.bubble.right", "助手")
                Spacer(); LineIcon("arrow.right", size: 13).foregroundStyle(Palette.muted.opacity(0.6)); Spacer()
                endpoint("person.crop.circle.badge.checkmark", "管理员")
            }.padding(.vertical, 3)
            HStack { Text("管理员").foregroundStyle(Palette.muted); Spacer(); Text(m.administrator).fontWeight(.medium).lineLimit(1) }.font(.system(size: 11))
            Divider().overlay(Palette.line)
            Button { m.page = .relay } label: { HStack { Text("选择管理员与中转设置"); Spacer(); LineIcon("arrow.up.right", size: 12) }.font(.system(size: 11)).foregroundStyle(Palette.green) }.buttonStyle(.plain)
        }.padding(20).nativeCard()
    }
    private var setupComplete: Bool { m.runningCount == 3 && m.authenticated && m.relayEnabled && m.administrator != "尚未选择" }
    private var quickStart: some View {
        VStack(alignment: .leading, spacing: setupComplete ? 10 : 14) {
            HStack { Text("三步，即可开始").font(.system(size: 12, weight: .medium)).foregroundStyle(Color(hex: 0x68716D)); Spacer(); LineIcon("sparkles", size: 14).foregroundStyle(Palette.muted) }
            step(1, "启动本机服务", "Python 和微信接入组件已包含在 App 中", done: m.runningCount == 3)
            step(2, "扫码登录助手微信", "在AI回复里完成登录", done: m.authenticated)
            step(3, "选择管理员，全局开启", "无需逐个勾选好友；引用消息即可回复", done: m.relayEnabled && m.administrator != "尚未选择")
        }.padding(18).frame(maxWidth: .infinity, alignment: .leading).nativeCard(subtle: setupComplete)
    }
    private func step(_ n: Int, _ title: String, _ detail: String, done: Bool) -> some View {
        HStack(alignment: .top, spacing: 11) {
            ZStack { Circle().fill(done ? Palette.green.opacity(0.12) : Palette.canvas); if done { LineIcon("checkmark", size: 10).foregroundStyle(Palette.green) } else { Text("\(n)").font(.system(size: 10, weight: .medium)).foregroundStyle(Palette.muted) } }.frame(width: 23, height: 23)
            VStack(alignment: .leading, spacing: 4) { Text(title).font(.system(size: 11, weight: .medium)); Text(detail).font(.system(size: 9)).foregroundStyle(Palette.muted) }
        }
    }
    private func endpoint(_ icon: String, _ text: String) -> some View {
        VStack(spacing: 8) { LineIcon(icon, size: 22).foregroundStyle(Color(hex: 0x7C9186)).frame(height: 28); Text(text).font(.system(size: 10)).foregroundStyle(Palette.muted) }
    }
}

func statusPill(_ text: String, color: Color) -> some View {
    HStack(spacing: 4) { Circle().fill(color).frame(width: 4, height: 4); Text(text).font(.system(size: 9, weight: .medium)) }
        .foregroundStyle(color).padding(.horizontal, 8).padding(.vertical, 5).background(color.opacity(0.08), in: Capsule())
}

struct LogScreen: View {
    @EnvironmentObject var m: ServiceManager
    var body: some View {
        VStack(alignment: .leading, spacing: 17) {
            HStack {
                Picker("日志来源", selection: $m.logSource) { ForEach(ServiceKind.allCases) { Text($0.title).tag($0) } }.pickerStyle(.segmented).frame(width: 330)
                Spacer()
                Button { m.copyLogs() } label: { LineLabel(title: "复制日志", icon: "doc.on.doc") }.buttonStyle(.bordered)
                Button { m.openData() } label: { LineIcon("folder", size: 15) }.buttonStyle(.bordered).help("打开日志所在目录").accessibilityLabel("打开日志所在目录")
            }
            ScrollView([.vertical, .horizontal]) {
                Text(m.logText).font(.system(size: 11, design: .monospaced)).lineSpacing(5).textSelection(.enabled)
                    .foregroundStyle(Color(hex: 0x49525C)).padding(23).frame(maxWidth: .infinity, alignment: .topLeading)
            }.background(Color(hex: 0xF8F9FA), in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.line, lineWidth: 1))
            HStack { Circle().fill(Palette.green).frame(width: 5, height: 5); Text("每 2.5 秒刷新 · 显示最近 160 KB"); Spacer(); Text("日志仅保存在本机") }.font(.system(size: 10)).foregroundStyle(Palette.muted)
        }.padding(.horizontal, 31).padding(.bottom, 27).onChange(of: m.logSource) { _, _ in m.refreshLog() }
    }
}

struct SettingsScreen: View {
    @EnvironmentObject var m: ServiceManager
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 23) {
                Text("启动与后台").font(.system(size: 11, weight: .medium)).foregroundStyle(Palette.muted)
                VStack(spacing: 0) {
                    settingRow("打开 App 时启动服务", detail: "下次打开 App 时自动启动三个本机服务") { Toggle("", isOn: $m.autoStart).labelsHidden().toggleStyle(.switch) }
                    Divider().padding(.horizontal, 20)
                    settingRow("登录 Mac 后打开 App", detail: "由 macOS 登录项管理，可随时关闭") {
                        Toggle("", isOn: Binding(get: { m.launchAtLogin }, set: { m.setLogin($0) })).labelsHidden().toggleStyle(.switch)
                    }
                    Divider().padding(.horizontal, 20)
                    settingRow("关闭窗口后继续运行", detail: "在菜单栏重新打开；退出 App 会停止它启动的服务") { LineIcon("menubar.rectangle", size: 18).foregroundStyle(Palette.green) }
                }.nativeCard(interactive: false)
                Text("本地数据").font(.system(size: 11, weight: .medium)).foregroundStyle(Palette.muted)
                VStack(spacing: 0) {
                    settingRow("配置、登录状态与聊天记录", detail: m.dataURL.path) { Button("在 Finder 中打开") { m.openData() }.buttonStyle(.bordered) }
                    Divider().padding(.horizontal, 20)
                    settingRow("独立运行环境", detail: "内置 Python 3.14 与微信接入组件，无需系统 Python 或 Docker") { statusPill("已包含", color: Palette.green) }
                    Divider().padding(.horizontal, 20)
                    settingRow("AI回复", detail: m.panelURL.absoluteString) { Button("浏览器打开") { m.openPanelInBrowser() }.buttonStyle(.bordered).disabled(!m.panelReady) }
                }.nativeCard(interactive: false)
                HStack(alignment: .top, spacing: 13) {
                    LineIcon("waveform", size: 20).foregroundStyle(Palette.green)
                    VStack(alignment: .leading, spacing: 7) {
                        Text("关于媒体功能").font(.system(size: 12, weight: .medium))
                        Text("文字中转可直接使用。语音、视频等扩展功能可能需要另装 ffmpeg 与 yt-dlp；AI 功能还需要在面板配置模型密钥。")
                            .font(.system(size: 11)).foregroundStyle(Palette.muted).lineSpacing(4)
                    }
                }.padding(20).frame(maxWidth: .infinity, alignment: .leading).nativeCard(interactive: false, subtle: true)
                HStack { Text("AIChat \(m.appVersion)").fontWeight(.medium); Spacer(); Text("Based on wechat-reply · GPL-3.0-or-later") }.font(.system(size: 10)).foregroundStyle(Palette.muted)
            }.padding(.horizontal, 31).padding(.bottom, 30)
        }
    }
    private func settingRow<C: View>(_ title: String, detail: String, @ViewBuilder control: () -> C) -> some View {
        HStack(spacing: 20) {
            VStack(alignment: .leading, spacing: 6) { Text(title).font(.system(size: 12, weight: .medium)); Text(detail).font(.system(size: 10)).foregroundStyle(Palette.muted).textSelection(.enabled).lineSpacing(3) }
            Spacer(); control()
        }.padding(18)
    }
}
