import AppKit
let folder = URL(fileURLWithPath: CommandLine.arguments[1])
try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
for size in [16,32,128,256,512] {
    for scale in [1,2] {
        let px = size * scale
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        let t = CGFloat(px)/512; let transform = NSAffineTransform(); transform.scale(by: t); transform.concat()
        NSColor(calibratedRed: 0.08, green: 0.37, blue: 0.32, alpha: 1).setFill()
        NSBezierPath(roundedRect: NSRect(x: 16, y: 16, width: 480, height: 480), xRadius: 106, yRadius: 106).fill()
        NSColor.white.setFill(); NSBezierPath(roundedRect: NSRect(x: 132, y: 86, width: 248, height: 340), xRadius: 18, yRadius: 18).fill()
        NSColor(calibratedRed: 0.70, green: 0.82, blue: 0.78, alpha: 1).setStroke()
        for y in [350,302,254] { let p = NSBezierPath(); p.lineWidth = 16; p.lineCapStyle = .round; p.move(to: NSPoint(x: 178,y: y));p.line(to: NSPoint(x: 328,y: y));p.stroke() }
        NSColor(calibratedRed: 0.08, green: 0.52, blue: 0.37, alpha: 1).setStroke()
        let p = NSBezierPath();p.lineWidth = 23;p.lineCapStyle = .round;p.lineJoinStyle = .round;p.move(to: NSPoint(x: 207,y: 176));p.line(to: NSPoint(x: 241,y: 141));p.line(to: NSPoint(x: 310,y: 208));p.stroke()
        NSGraphicsContext.restoreGraphicsState()
        let suffix = scale == 2 ? "@2x" : ""
        try rep.representation(using: .png, properties: [:])!.write(to: folder.appendingPathComponent("icon_\(size)x\(size)\(suffix).png"))
    }
}
