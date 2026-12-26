import SwiftUI
import AppKit
import WebKit

enum Palette {
    static let green = Color(hex: 0x10B981)
    static let ink = Color(hex: 0x20252B)
    static let muted = Color(hex: 0x7A8089)
    static let canvas = Color(hex: 0xFAFAFA)
    static let sidebar = Color(hex: 0xF5F6F8)
    static let line = Color(hex: 0xEBECEF)
    static let divider = Color(hex: 0xE5E7EB)
    static let selected = Color(hex: 0xE8EFEB)
    static let hairline: CGFloat = 1 / (NSScreen.main?.backingScaleFactor ?? 2)
}

extension Color {
    init(hex: UInt32) {
        self.init(.sRGB, red: Double((hex >> 16) & 255) / 255,
                  green: Double((hex >> 8) & 255) / 255, blue: Double(hex & 255) / 255, opacity: 1)
    }
}

struct NativeCard: ViewModifier {
    var interactive = true
    var subtle = false
    @State private var hovered = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    func body(content: Content) -> some View {
        content
            .background(subtle ? Palette.canvas : .white, in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(
                hovered && interactive ? Color(hex: 0xD7DFDA) : Palette.line, lineWidth: 1).allowsHitTesting(false))
            .offset(y: hovered && interactive && !reduceMotion ? -1 : 0)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: hovered)
            .onHover { hovered = $0 }
    }
}
extension View {
    func nativeCard(interactive: Bool = true, subtle: Bool = false) -> some View {
        modifier(NativeCard(interactive: interactive, subtle: subtle))
    }
}

struct HeroButtonStyle: ButtonStyle {
    var secondary = false
    func makeBody(configuration: Configuration) -> some View {
        HeroButtonBody(configuration: configuration, secondary: secondary)
    }
    private struct HeroButtonBody: View {
        let configuration: Configuration
        let secondary: Bool
        @State private var hovered = false
        @Environment(\.accessibilityReduceMotion) private var reduceMotion
        var body: some View {
            configuration.label
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(.white.opacity(secondary ? 0.82 : 0.96))
                .padding(.horizontal, 15).frame(height: 32)
                .background(.white.opacity(secondary ? (hovered ? 0.12 : 0.045) : (hovered ? 0.23 : 0.15)), in: Capsule())
                .overlay(Capsule().strokeBorder(.white.opacity(secondary ? 0.17 : 0.24), lineWidth: 0.7))
                .opacity(configuration.isPressed ? 0.7 : 1)
                .animation(reduceMotion ? nil : .easeOut(duration: 0.14), value: hovered)
                .onHover { hovered = $0 }
        }
    }
}

/// A single 1.5pt, round-ended icon language across the native shell.
struct LineIcon: View {
    let name: String
    var size: CGFloat = 18
    init(_ name: String, size: CGFloat = 18) { self.name = name; self.size = size }
    var body: some View {
        Glyph(name: name.replacingOccurrences(of: ".fill", with: ""))
            .stroke(style: StrokeStyle(lineWidth: 1.5, lineCap: .round, lineJoin: .round))
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
    private struct Glyph: Shape {
        let name: String
        func path(in rect: CGRect) -> Path {
            var p = Path()
            func line(_ points: [(CGFloat, CGFloat)]) {
                guard let first = points.first else { return }
                p.move(to: CGPoint(x: first.0, y: first.1))
                for pt in points.dropFirst() { p.addLine(to: CGPoint(x: pt.0, y: pt.1)) }
            }
            func box(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ r: CGFloat = 2) {
                p.addRoundedRect(in: CGRect(x: x, y: y, width: w, height: h), cornerSize: CGSize(width: r, height: r))
            }
            func circle(_ x: CGFloat, _ y: CGFloat, _ r: CGFloat) {
                p.addEllipse(in: CGRect(x: x-r, y: y-r, width: r*2, height: r*2))
            }
            switch name {
            case "square.grid.2x2":
                box(3,3,7,7); box(14,3,7,7); box(3,14,7,7); box(14,14,7,7)
            case "arrow.left.arrow.right":
                line([(3,8),(21,8),(17,4)]); line([(3,8),(7,12)]); line([(21,16),(3,16),(7,20)]); line([(21,16),(17,12)])
            case "bubble.left.and.bubble.right":
                box(3,3,13,11,3); line([(6,14),(6,18),(10,14)]); line([(19,8),(21,8),(21,19),(18,19),(18,22),(14,19),(11,19)])
            case "arrow.triangle.branch":
                circle(6,5,2); circle(18,5,2); circle(12,20,2); line([(6,7),(6,9),(12,13),(12,18)]); line([(18,7),(18,9),(12,13)])
            case "rectangle.3.group":
                box(3,3,18,7); box(3,14,8,7); box(15,14,6,7)
            case "text.alignleft":
                line([(4,5),(20,5)]); line([(4,10),(16,10)]); line([(4,15),(20,15)]); line([(4,20),(13,20)])
            case "slider.horizontal.3":
                line([(3,5),(8,5)]); line([(12,5),(21,5)]); circle(10,5,2)
                line([(3,12),(14,12)]); line([(18,12),(21,12)]); circle(16,12,2)
                line([(3,19),(6,19)]); line([(10,19),(21,19)]); circle(8,19,2)
            case "lock.shield":
                line([(12,2),(21,6),(20,14),(17,19),(12,22),(7,19),(4,14),(3,6),(12,2)])
                box(8,10,8,6,1); p.move(to: CGPoint(x: 9,y:10)); p.addQuadCurve(to:CGPoint(x:15,y:10),control:CGPoint(x:12,y:3))
            case "arrow.clockwise":
                p.addArc(center: CGPoint(x:12,y:12),radius:8,startAngle:.degrees(-38),endAngle:.degrees(260),clockwise:false)
                line([(19,3),(19,8),(14,8)])
            case "arrow.up.right", "arrow.up.right.square":
                if name.hasSuffix("square") { box(3,7,14,14); line([(12,3),(21,3),(21,12)]); line([(11,13),(21,3)]) }
                else { line([(5,19),(19,5),(9,5)]); line([(19,5),(19,15)]) }
            case "arrow.right": line([(4,12),(20,12),(15,7)]); line([(20,12),(15,17)])
            case "play": line([(7,4),(20,12),(7,20),(7,4)])
            case "stop": box(5,5,14,14,1)
            case "person.crop.circle", "person.crop.circle.badge.checkmark":
                circle(12,12,9); circle(12,9,3)
                p.move(to:CGPoint(x:6,y:19)); p.addQuadCurve(to:CGPoint(x:18,y:19),control:CGPoint(x:12,y:10))
                if name.contains("checkmark") { line([(15,19),(18,22),(23,16)]) }
            case "info.circle": circle(12,12,9); line([(12,11),(12,17)]); circle(12,7,0.3)
            case "checkmark": line([(5,12),(10,17),(20,6)])
            case "sparkles":
                line([(13,3),(15,9),(21,11),(15,13),(13,19),(11,13),(5,11),(11,9),(13,3)])
                line([(4,2),(4,6)]); line([(2,4),(6,4)])
            case "folder": line([(3,6),(3,20),(21,20),(21,8),(12,8),(10,5),(3,5),(3,6)])
            case "doc.on.doc": box(8,7,12,14); line([(15,3),(4,3),(4,17)])
            case "menubar.rectangle": box(2,4,20,16); line([(2,9),(22,9)]); line([(5,6.5),(8,6.5)])
            case "waveform":
                line([(3,10),(3,14)]); line([(7.5,6),(7.5,18)]); line([(12,3),(12,21)]); line([(16.5,7),(16.5,17)]); line([(21,10),(21,14)])
            case "rectangle.connected.to.line.below": box(3,3,18,13); line([(12,16),(12,21)]); line([(6,21),(18,21)])
            default: box(3,3,18,18,4)
            }
            return p.applying(CGAffineTransform(scaleX: rect.width/24, y: rect.height/24))
        }
    }
}

struct HeroSurface: View {
    var body: some View {
        GeometryReader { geometry in
            ZStack {
                LinearGradient(colors: [Color(hex: 0x0B261E), Color(hex: 0x103A2D)], startPoint: .topLeading, endPoint: .bottomTrailing)
                RadialGradient(colors: [Color(hex: 0x10B981).opacity(0.18), .clear],
                               center: UnitPoint(x:0.83,y:0.52), startRadius:5, endRadius:geometry.size.width*0.42)
                Canvas { context, size in
                    for x in stride(from: CGFloat(8), through: size.width, by: 13) {
                        for y in stride(from: CGFloat(8), through: size.height, by: 13) {
                            context.fill(Path(ellipseIn: CGRect(x:x,y:y,width:1,height:1)), with:.color(.white.opacity(0.055)))
                        }
                    }
                }.mask(LinearGradient(colors:[.clear,.white],startPoint:.leading,endPoint:.trailing))
            }
        }.allowsHitTesting(false).accessibilityHidden(true)
    }
}

/// Decorative HTML/CSS only: no JavaScript, network requests or interaction handlers.
struct RelayArtwork: NSViewRepresentable {
    func makeNSView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = false
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.setValue(false, forKey: "drawsBackground")
        view.underPageBackgroundColor = .clear
        if let url = Bundle.main.url(forResource: "MessageFlow", withExtension: "html", subdirectory: "Design") {
            view.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
        }
        return view
    }
    func updateNSView(_ view: WKWebView, context: Context) {}
}

struct SidebarButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        SidebarBody(configuration: configuration)
    }
    private struct SidebarBody: View {
        let configuration: Configuration
        @State private var hover = false
        var body: some View {
            configuration.label
                .background(Palette.ink.opacity(configuration.isPressed ? 0.055 : hover ? 0.025 : 0), in: RoundedRectangle(cornerRadius: 9))
                .onHover { hover = $0 }
        }
    }
}


struct LineLabel: View {
    let title: String
    let icon: String
    var body: some View { HStack(spacing: 6) { LineIcon(icon, size: 14); Text(title) } }
}
