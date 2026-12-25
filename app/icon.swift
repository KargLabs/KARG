// Draws KARG's app icon (the red helmet on a near-black rounded square) at 1024 px: swift icon.swift ../ui/karg-helmet.svg out.png [helmet size, 620]
// Same tile size and corner as the K icon it replaces, so it sits level with other Mac icons in the Dock.
import Cocoa

let svg = NSImage(contentsOfFile: CommandLine.arguments[1])!
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                           colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
let tile = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 185, yRadius: 185)
NSColor(srgbRed: 0x11 / 255, green: 0x15 / 255, blue: 0x17 / 255, alpha: 1).setFill(); tile.fill()
let s = CommandLine.arguments.count > 3 ? CGFloat(Double(CommandLine.arguments[3])!) : 620
svg.draw(in: NSRect(x: 512 - s / 2, y: 512 - s / 2, width: s, height: s))
NSGraphicsContext.restoreGraphicsState()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[2]))
