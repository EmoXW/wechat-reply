// Offscreen render test for the app's own views. No screen recording or live account access.
import AppKit
import SwiftUI
import WebKit

@main
struct DesignPreview {
    @MainActor static func main() async {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        if let iconPath = ProcessInfo.processInfo.environment["AICHAT_PREVIEW_ICON"] {
            app.applicationIconImage = NSImage(contentsOfFile: iconPath)
        }
        let manager = ServiceManager()
        if CommandLine.arguments.contains("--complete") {
            manager.states = [.wechat:true,.bot:true,.panel:true]
            manager.panelReady = true; manager.authenticated = true
            manager.accountName = "助手已登录"; manager.administrator = "管理员"
            manager.relayEnabled = true
        }
        if CommandLine.arguments.contains("--settings") { manager.page = .settings }
        if CommandLine.arguments.contains("--logs") { manager.page = .logs }
        let compact = CommandLine.arguments.contains("--compact")
        let size = compact ? NSSize(width:1020,height:700) : NSSize(width:1180,height:790)
        let window = NSWindow(contentRect:NSRect(origin:.zero,size:size), styleMask:[.borderless],backing:.buffered,defer:false)
        let host = NSHostingView(rootView: ShellView().environmentObject(manager).frame(width:size.width,height:size.height))
        host.frame = NSRect(origin:.zero,size:size)
        window.contentView = host
        host.layoutSubtreeIfNeeded()
        // Let SwiftUI layout and the decorative local HTML finish their own render passes.
        func finishLayout() {
            for _ in 0..<20 { RunLoop.main.run(until:Date(timeIntervalSinceNow:0.1)) }
        }
        finishLayout()
        func webViews(_ view:NSView) -> [WKWebView] {
            (view as? WKWebView).map { [$0] } ?? view.subviews.flatMap { webViews($0) }
        }
        var overlays:[(NSImage,NSRect)] = []
        for web in webViews(host) {
            let frame = web.convert(web.bounds,to:host)
            if let image = try? await web.takeSnapshot(configuration:nil) { overlays.append((image,frame)) }
        }
        host.layoutSubtreeIfNeeded()
        guard let rep = host.bitmapImageRepForCachingDisplay(in:host.bounds) else { fatalError("No view bitmap") }
        host.cacheDisplay(in:host.bounds,to:rep)
        if let context = NSGraphicsContext(bitmapImageRep:rep) {
            NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = context
            let scale = CGFloat(rep.pixelsWide)/size.width
            context.cgContext.scaleBy(x:scale,y:scale)
            for (image, rect) in overlays {
                let target = host.isFlipped ? NSRect(x:rect.minX,y:size.height-rect.maxY,width:rect.width,height:rect.height) : rect
                image.draw(in:target)
            }
            NSGraphicsContext.restoreGraphicsState()
        }
        let output = URL(fileURLWithPath: CommandLine.arguments[1])
        try! rep.representation(using:.png,properties:[:])!.write(to:output)
        print("Rendered native design preview: \(output.path), HTML card layers: \(overlays.count)")
        window.contentView = nil
        Foundation.exit(0)
    }
}
