import SwiftUI
import WebKit
import AppKit

struct PanelScreen: View {
    @EnvironmentObject var m: ServiceManager
    let relayOnly: Bool
    @State private var reload = 0
    var body: some View {
        VStack(spacing: 0) {
            HStack {
                HStack(spacing: 6) { Circle().fill(m.panelReady ? Palette.green : Palette.muted).frame(width: 5, height: 5); Text(m.panelReady ? "安全连接到本机面板" : "等待本机服务") }
                    .font(.system(size: 10)).foregroundStyle(Palette.muted)
                Spacer()
                Button { reload += 1 } label: { LineLabel(title: "重新载入", icon: "arrow.clockwise") }.disabled(!m.panelReady)
                Button { m.openPanelInBrowser() } label: { LineLabel(title: "浏览器打开", icon: "arrow.up.right.square") }.disabled(!m.panelReady)
            }.buttonStyle(.borderless).font(.system(size: 10)).padding(.horizontal, 20).padding(.vertical, 12)
            Divider().overlay(Palette.line)
            if m.panelReady {
                LocalPanel(url: m.panelURL, relayOnly: relayOnly, reload: reload)
            } else {
                VStack(spacing: 18) {
                    LineIcon("rectangle.connected.to.line.below", size: 43).foregroundStyle(Palette.green.opacity(0.7))
                    Text(m.busy ? "正在准备本机服务…" : "先启动，让我们连上微信。").font(.system(size: 20, weight: .semibold))
                    Text("启动后，可以直接在这里扫码登录、选择管理员和管理会话。")
                        .font(.system(size: 12)).foregroundStyle(Palette.muted)
                    Button { Task { await m.startAll() } } label: {
                        LineLabel(title: m.busy ? "正在启动…" : "启动全部服务", icon: "play").font(.system(size: 12, weight: .medium)).padding(.horizontal, 12).padding(.vertical, 6)
                    }.buttonStyle(.borderedProminent).disabled(m.busy)
                }.frame(maxWidth: .infinity, maxHeight: .infinity).background(.white)
            }
        }.background(.white, in: RoundedRectangle(cornerRadius: 12))
            .clipShape(RoundedRectangle(cornerRadius: 12)).overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.line, lineWidth: 1))
            .padding(.horizontal, 25).padding(.bottom, 25)
    }
}

struct LocalPanel: NSViewRepresentable {
    let url: URL
    let relayOnly: Bool
    let reload: Int
    func makeCoordinator() -> Coordinator { Coordinator() }
    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        web.allowsBackForwardNavigationGestures = true
        context.coordinator.relayOnly = relayOnly
        context.coordinator.reload = reload
        web.load(URLRequest(url: url))
        return web
    }
    func updateNSView(_ web: WKWebView, context: Context) {
        let c = context.coordinator
        if c.reload != reload { c.reload = reload; web.reload() }
        if c.relayOnly != relayOnly { c.relayOnly = relayOnly; c.apply(web) }
    }
    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate {
        var relayOnly = false
        var reload = 0
        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { apply(webView) }
        func apply(_ web: WKWebView) {
            let mode = relayOnly ? "true" : "false"
            let js = """
            (() => {
              let style = document.getElementById('desktopRelayStyle');
              if (!style) {
                style = document.createElement('style'); style.id = 'desktopRelayStyle';
                style.textContent = 'html[data-desktop-relay="true"] .app > aside {display:none!important} html[data-desktop-relay="true"] .app {grid-template-columns:1fr!important} html[data-desktop-relay="true"] .sys-categories {display:none!important} html[data-desktop-relay="true"] .ios-wrap {max-width:850px}';
                document.head.appendChild(style);
              }
              document.documentElement.dataset.desktopRelay = '\(mode)';
              if (\(mode)) {
                let tries = 0;
                const show = () => {
                  if (document.documentElement.dataset.desktopRelay !== 'true') return;
                  if (typeof state !== 'undefined' && state.config && typeof selectSystem === 'function') selectSystem('relay');
                  else if (++tries < 30) setTimeout(show, 200);
                };
                show();
              }
            })();
            """
            web.evaluateJavaScript(js, completionHandler: nil)
        }
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = action.request.url else { decisionHandler(.cancel); return }
            if url.scheme == "http" && url.host == "127.0.0.1" && url.port == 18766 {
                decisionHandler(.allow)
            } else {
                if action.navigationType == .linkActivated && ["https", "http"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
                decisionHandler(.cancel)
            }
        }
    }
}
