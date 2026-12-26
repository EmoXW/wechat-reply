import AppKit
func color(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat) -> NSColor { NSColor(srgbRed: r, green: g, blue: b, alpha: 1) }
if CommandLine.arguments.count > 1 {
    let out = URL(fileURLWithPath: CommandLine.arguments[1])
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil,pixelsWide: 1480,pixelsHigh: 960,bitsPerSample: 8,samplesPerPixel: 4,hasAlpha: true,isPlanar: false,colorSpaceName: .deviceRGB,bytesPerRow: 0,bitsPerPixel: 0)!
    rep.size = NSSize(width: 740, height: 480)
    NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    NSGraphicsContext.current!.cgContext.scaleBy(x: 2, y: 2)
    color(0.96,0.98,0.96).setFill(); NSRect(x:0,y:0,width:740,height:480).fill()
    NSGradient(starting: color(0.90,0.96,0.92),ending: color(0.98,0.99,0.98))!.draw(in: NSRect(x:0,y:0,width:740,height:480),angle: 90)
    func text(_ value:String,_ x:CGFloat,_ y:CGFloat,_ size:CGFloat,_ ink:NSColor,_ weight:NSFont.Weight = .regular) {
        (value as NSString).draw(at:NSPoint(x:x,y:y),withAttributes:[.font:NSFont.systemFont(ofSize:size,weight:weight),.foregroundColor:ink])
    }
    text("AIChat",322,388,28,color(0.10,0.22,0.17),.semibold)
    text("LOCAL AI ASSISTANT",311,365,10,color(0.36,0.50,0.42),.medium)
    text("把 App 拖到「应用程序」，即可开始。",240,318,13,color(0.36,0.48,0.41))
    let p = NSBezierPath();p.lineWidth=2;p.lineCapStyle = .round
    p.move(to:NSPoint(x:315,y:223));p.line(to:NSPoint(x:422,y:223));p.line(to:NSPoint(x:410,y:235));p.move(to:NSPoint(x:422,y:223));p.line(to:NSPoint(x:410,y:211));color(0.44,0.65,0.52).setStroke();p.stroke()
    text("让消息，自然抵达。",302,88,14,color(0.22,0.41,0.31),.medium)
    text("本地运行  ·  Apple Silicon  ·  macOS 14+",258,62,10,color(0.49,0.59,0.53))
    NSGraphicsContext.restoreGraphicsState()
    try rep.representation(using:.png,properties:[:])!.write(to:out)
}
