// kern-render: turns a design KARG wrote (a local HTML page) into pictures, with macOS's own web view. No window is ever
// shown, pages can't reach the internet, and the program ends when the pictures are saved, so it holds no memory afterwards.
//   kern-render cards PAGE.html OUTDIR PREFIX [pdf]     every [data-shot] at its exact size -> OUTDIR/PREFIX-1.png ... (and PREFIX.pdf)
//   kern-render page PAGE.html OUT.png WIDTH MAXHEIGHT   a website's preview
//   kern-render photo IN OUT.jpg MAXSIDE                 a smaller copy of a photo, without its location or other hidden details
// prints one line of JSON
import Cocoa
import WebKit
import ImageIO
import UniformTypeIdentifiers

func out(_ o: [String: Any], _ code: Int32 = 0) -> Never {
    print(String(data: (try? JSONSerialization.data(withJSONObject: o)) ?? Data("{}".utf8), encoding: .utf8)!); exit(code)
}
let A = CommandLine.arguments
guard A.count >= 5 else { out(["error": "usage"], 2) }

/// the up to 3 main colors of a picture (a logo), most used first, without see-through parts
func mainColors(_ img: CGImage) -> [String] {
    let n = 72; var px = [UInt8](repeating: 0, count: n * n * 4)
    guard let g = CGContext(data: &px, width: n, height: n, bitsPerComponent: 8, bytesPerRow: n * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return [] }
    g.interpolationQuality = .none; g.draw(img, in: CGRect(x: 0, y: 0, width: n, height: n))
    var box: [Int: (n: Int, r: Int, g: Int, b: Int)] = [:], all = 0
    for i in stride(from: 0, to: px.count, by: 4) where px[i + 3] > 200 {
        let r = Int(px[i]), g = Int(px[i + 1]), b = Int(px[i + 2]), k = (r / 32) << 10 | (g / 32) << 5 | (b / 32), o = box[k] ?? (0, 0, 0, 0)
        box[k] = (o.n + 1, o.r + r, o.g + g, o.b + b); all += 1
    }
    var got: [(Int, Int, Int)] = []
    for v in box.values.sorted(by: { $0.n > $1.n }) where v.n * 25 > all {
        let c = (v.r / v.n, v.g / v.n, v.b / v.n)
        if got.allSatisfy({ abs($0.0 - c.0) + abs($0.1 - c.1) + abs($0.2 - c.2) > 110 }) { got.append(c) }
        if got.count == 3 { break }
    }
    return got.map { String(format: "#%02X%02X%02X", $0.0, $0.1, $0.2) }
}

if A[1] == "photo" {
    guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: A[2]) as CFURL, nil),
          let img = CGImageSourceCreateThumbnailAtIndex(src, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                                                                kCGImageSourceThumbnailMaxPixelSize: Int(A[4]) ?? 2200] as CFDictionary) else { out(["error": "not a picture"], 1) }
    let png = A[3].hasSuffix(".png")
    guard let d = CGImageDestinationCreateWithURL(URL(fileURLWithPath: A[3]) as CFURL, (png ? UTType.png : UTType.jpeg).identifier as CFString, 1, nil) else { out(["error": "can't save"], 1) }
    CGImageDestinationAddImage(d, img, [kCGImageDestinationLossyCompressionQuality: 0.84] as CFDictionary)
    CGImageDestinationFinalize(d) ? out(["w": img.width, "h": img.height, "colors": mainColors(img)]) : out(["error": "can't save"], 1)
}

final class Job: NSObject, WKNavigationDelegate {
    var web: WKWebView!
    let cards = A[1] == "cards"
    func start() {
        let url = URL(fileURLWithPath: A[2]), c = WKWebViewConfiguration()
        c.websiteDataStore = .nonPersistent()
        c.preferences.setValue(true, forKey: "allowFileAccessFromFileURLs")
        // nothing from outside this Mac: only the page's own files load
        let rules = #"[{"trigger":{"url-filter":"^https?://"},"action":{"type":"block"}},{"trigger":{"url-filter":"^wss?://"},"action":{"type":"block"}}]"#
        WKContentRuleListStore.default().compileContentRuleList(forIdentifier: "karg-offline", encodedContentRuleList: rules) { r, e in
            guard let r = r else { out(["error": "rules: \(e?.localizedDescription ?? "")"], 1) }
            c.userContentController.add(r)
            let w = self.cards ? 2000 : (Int(A[4]) ?? 1440)
            self.web = WKWebView(frame: NSRect(x: 0, y: 0, width: w, height: self.cards ? 2000 : 900), configuration: c)
            self.web.navigationDelegate = self
            self.web.loadFileURL(url, allowingReadAccessTo: URL(fileURLWithPath: "/"))
        }
    }
    func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { out(["error": e.localizedDescription], 1) }
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { out(["error": e.localizedDescription], 1) }
    func webView(_ w: WKWebView, didFinish n: WKNavigation!) {
        let js = """
        await document.fonts.ready; await Promise.all([...document.images].map(i => i.complete ? 0 : new Promise(r => { i.onload = i.onerror = r })));
        document.documentElement.style.scrollBehavior = 'auto';
        const st = document.createElement('style'); st.textContent = '*{animation:none!important;transition:none!important}'; document.head.append(st);
        const bad = window.kargFit ? JSON.parse(window.kargFit()) : [];
        const e = document.documentElement;
        return {bad, wide: e.scrollWidth, tall: e.scrollHeight, broken: [...document.images].filter(i => !i.naturalWidth).length,
                rects: [...document.querySelectorAll('[data-shot]')].map(x => { const r = x.getBoundingClientRect(); return [r.x + scrollX, r.y + scrollY, r.width, r.height] })};
        """
        w.callAsyncJavaScript(js, arguments: [:], in: nil, in: .page) { r in
            guard case .success(let v) = r, let d = v as? [String: Any] else { out(["error": "the page did not load"], 1) }
            self.cards ? self.shoot(d) : self.page(d)
        }
    }
    func save(_ img: NSImage, _ w: Int, _ h: Int, _ path: String) -> Bool {
        guard let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil),
              let x = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return false }
        x.interpolationQuality = .high; x.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
        guard let o = x.makeImage(), let t = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, UTType.png.identifier as CFString, 1, nil) else { return false }
        CGImageDestinationAddImage(t, o, nil); return CGImageDestinationFinalize(t)
    }
    func page(_ d: [String: Any]) {
        let w = Int(A[4]) ?? 1440, h = min((d["tall"] as? NSNumber)?.intValue ?? 900, A.count > 5 ? Int(A[5]) ?? 2400 : 2400)
        web.frame = NSRect(x: 0, y: 0, width: w, height: h)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
            let c = WKSnapshotConfiguration(); c.rect = NSRect(x: 0, y: 0, width: w, height: h); c.afterScreenUpdates = true
            self.web.takeSnapshot(with: c) { i, e in
                guard let i = i, self.save(i, w, h, A[3]) else { out(["error": "no picture"], 1) }
                out(["wide": d["wide"] ?? 0, "tall": d["tall"] ?? 0, "broken": d["broken"] ?? 0, "h": h])
            }
        }
    }
    func shoot(_ d: [String: Any]) {
        let rects = (d["rects"] as? [[NSNumber]] ?? []).map { NSRect(x: $0[0].doubleValue, y: $0[1].doubleValue, width: $0[2].doubleValue, height: $0[3].doubleValue) }
        guard !rects.isEmpty else { out(["error": "nothing to draw"], 1) }
        let pdf = A.count > 5 && A[5] == "pdf"; var files: [String] = []
        web.frame = NSRect(x: 0, y: 0, width: 2000, height: rects.map { $0.maxY }.max()!)
        func next(_ n: Int) {
            if n == rects.count {
                if pdf { doc(0); return }
                out(["files": files, "bad": d["bad"] ?? [], "broken": d["broken"] ?? 0])
            }
            let c = WKSnapshotConfiguration(); c.rect = rects[n]; c.afterScreenUpdates = true
            let p = "\(A[3])/\(A[4])-\(n + 1).png"
            web.takeSnapshot(with: c) { i, e in
                guard let i = i, self.save(i, Int(rects[n].width.rounded()), Int(rects[n].height.rounded()), p) else { out(["error": "no picture \(n + 1)"], 1) }
                files.append(p); next(n + 1)
            }
        }
        var pages: [Data] = []
        func doc(_ n: Int) {                                  // one PDF page for each picture, with real text and shapes
            if n == rects.count {
                let p = "\(A[3])/\(A[4]).pdf", o = CGContext(URL(fileURLWithPath: p) as CFURL, mediaBox: nil, nil)
                for x in pages {
                    guard let pr = CGDataProvider(data: x as CFData), let g = CGPDFDocument(pr)?.page(at: 1) else { continue }
                    var b = g.getBoxRect(.mediaBox); o?.beginPage(mediaBox: &b); o?.drawPDFPage(g); o?.endPage()
                }
                o?.closePDF(); files.append(p); out(["files": files, "bad": d["bad"] ?? [], "broken": d["broken"] ?? 0])
            }
            let c = WKPDFConfiguration(); c.rect = rects[n]
            web.createPDF(configuration: c) { r in if case .success(let x) = r { pages.append(x) }; doc(n + 1) }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { next(0) }
    }
}
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)                 // no Dock icon, no window, never in front
let job = Job(); job.start()
DispatchQueue.main.asyncAfter(deadline: .now() + 60) { out(["error": "took too long"], 1) }
app.run()
