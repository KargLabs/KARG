// KARG.app: a native Mac window around KARG's local backend. Starts the backend (engine built in) on a free local port
// with a one-time token, shows its page in a WKWebView, and stops it on quit.
import Cocoa
import WebKit
import Speech
import AVFoundation
import IOKit.ps
import LocalAuthentication

let token = UUID().uuidString
let bg = NSColor(name: nil) { $0.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
    ? NSColor(srgbRed: 0.067, green: 0.082, blue: 0.090, alpha: 1) : NSColor(srgbRed: 0.969, green: 0.973, blue: 0.976, alpha: 1) }

/// a question of the page as a sheet on its window. The button says what happens: Delete, Remove, Forget, or OK
func askSheet(_ text: String, over window: NSWindow, cancel: Bool = true, _ done: @escaping (Bool) -> Void) {
    let a = NSAlert(), verb = text.split(separator: " ").first.map(String.init) ?? ""
    if let q = text.firstIndex(of: "?") {                       // the question in bold, what it means below it
        a.messageText = String(text[...q]); a.informativeText = text[text.index(after: q)...].trimmingCharacters(in: .whitespaces)
    } else { a.messageText = text }
    let strong = ["Delete", "Remove", "Forget", "Deactivate"].contains(verb)
    a.addButton(withTitle: strong ? verb : "OK").hasDestructiveAction = strong
    if cancel { a.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}" }
    a.beginSheetModal(for: window) { r in done(r == .alertFirstButtonReturn) }
}

final class App: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var backend: Process?
    var loading: NSTextField!
    let awake = Awake()
    lazy var map = HistoryMap(over: web, in: window) { [weak self] state, text in
        guard let js = try? String(data: JSONSerialization.data(withJSONObject: [state, text]), encoding: .utf8) else { return }
        self?.web.evaluateJavaScript("window.kernMap && window.kernMap(...\(js))")
    }
    lazy var voice = Voice { [weak self] text, final, err in
        guard let self = self,
              let js = try? String(data: JSONSerialization.data(withJSONObject: [text, final, err ?? NSNull()]), encoding: .utf8) else { return }
        self.web.evaluateJavaScript("window.kernDictation(...\(js))")
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        buildMenu()
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "kern")
        web = WKWebView(frame: .zero, configuration: cfg)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        web.isHidden = true

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 980, height: 760),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: false)
        window.title = "KARG"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.backgroundColor = bg
        window.minSize = NSSize(width: 560, height: 460)
        window.setFrameAutosaveName("KARGMain")
        if !window.setFrameUsingName("KARGMain") { window.center() }

        let root = NSView(); window.contentView = root
        web.translatesAutoresizingMaskIntoConstraints = false
        root.addSubview(web)
        loading = NSTextField(labelWithString: "Starting KARG…")
        loading.textColor = .secondaryLabelColor; loading.font = .systemFont(ofSize: 13)
        loading.translatesAutoresizingMaskIntoConstraints = false
        root.addSubview(loading)
        NSLayoutConstraint.activate([
            web.leadingAnchor.constraint(equalTo: root.leadingAnchor), web.trailingAnchor.constraint(equalTo: root.trailingAnchor),
            web.topAnchor.constraint(equalTo: root.topAnchor), web.bottomAnchor.constraint(equalTo: root.bottomAnchor),
            loading.centerXAnchor.constraint(equalTo: root.centerXAnchor), loading.centerYAnchor.constraint(equalTo: root.centerYAnchor)])
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        awake.changed = { [weak self] in self?.sendAwake() }
        startBackend()
        // phones see "asleep" at once instead of "offline" after a while (ui/phone.js)
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.willSleepNotification, object: nil, queue: .main) { [weak self] _ in
            self?.web.evaluateJavaScript("window.kernSleep && window.kernSleep()")
        }
    }

    // a friend's invite was clicked (karg://join#...): the page opens with the link filled in, and joining still takes a press (ui/friends.js)
    var invite: String?, pageReady = false
    func application(_ a: NSApplication, open urls: [URL]) {
        guard let u = urls.first(where: { $0.scheme == "karg" && $0.host == "join" }), u.absoluteString.count < 600 else { return }
        invite = u.absoluteString; showInvite(); NSApp.activate(ignoringOtherApps: true)
    }
    func showInvite() {
        guard pageReady, let i = invite, let d = try? JSONSerialization.data(withJSONObject: [i]), let js = String(data: d, encoding: .utf8) else { return }
        invite = nil; web.evaluateJavaScript("window.kernJoin && window.kernJoin(\(js)[0])")
    }

    // letting a phone or a friend in: Touch ID, or the Mac's password where there is none
    func confirmOwner(_ why: String) {
        let c = LAContext(); var err: NSError?
        let answer: (Bool) -> Void = { ok in DispatchQueue.main.async { self.web.evaluateJavaScript("window.kernOwner && window.kernOwner(\(ok))") } }
        guard c.canEvaluatePolicy(.deviceOwnerAuthentication, error: &err) else { answer(false); return }
        c.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: why) { ok, _ in answer(ok) }
    }

    func sendAwake() {
        guard let js = try? String(data: JSONSerialization.data(withJSONObject: awake.state), encoding: .utf8) else { return }
        web.evaluateJavaScript("window.kernAwake && window.kernAwake(\(js))")
    }

    // ---- backend ----
    func resources() -> URL { Bundle.main.resourceURL! }

    func config() -> [String: String] {
        // kern.conf: KEY=VALUE lines written by the build (python path, engine folder). A shipped build bundles both.
        var c: [String: String] = [:]
        if let s = try? String(contentsOf: resources().appendingPathComponent("kern.conf"), encoding: .utf8) {
            for line in s.split(separator: "\n") where line.contains("=") {
                let kv = line.split(separator: "=", maxSplits: 1).map(String.init); c[kv[0]] = kv[1]
            }
        }
        return c
    }

    func startBackend() {
        // rebrand: carry everything (chats, settings, license, models) over from the old Kern folders, once
        let fm = FileManager.default, home = fm.homeDirectoryForCurrentUser
        for (old, new) in [("Library/Application Support/Kern", "Library/Application Support/KARG"), ("Library/Logs/Kern", "Library/Logs/KARG")] {
            let o = home.appendingPathComponent(old), n = home.appendingPathComponent(new)
            if fm.fileExists(atPath: o.path) && !fm.fileExists(atPath: n.path) { try? fm.moveItem(at: o, to: n) }
        }
        let c = config()
        let p = Process()
        // release build: the backend is a compiled program inside the app; dev build: Python runs backend/server.py
        let compiled = resources().appendingPathComponent("kern-backend/kern-backend")
        var args: [String]
        if FileManager.default.isExecutableFile(atPath: compiled.path) {
            p.executableURL = compiled; args = ["--port", "0", "--token", token]
        } else {
            p.executableURL = URL(fileURLWithPath: c["PYTHON"] ?? "/usr/bin/python3")
            args = ["-u", resources().appendingPathComponent("backend/server.py").path, "--port", "0", "--token", token]
        }
        if c["MOCK"] == "1" { args.append("--mock") }
        p.arguments = args
        var env = ProcessInfo.processInfo.environment
        env["KERN_UI_DIR"] = resources().appendingPathComponent("ui").path
        if let e = c["ENGINE_DIR"] { env["KERN_ENGINE_DIR"] = e }
        env["TOKENIZERS_PARALLELISM"] = "false"; env["TRANSFORMERS_VERBOSITY"] = "error"
        p.environment = env
        let logs = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/KARG")
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        let logURL = logs.appendingPathComponent("backend.log")
        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        p.standardError = try? FileHandle(forWritingTo: logURL)
        let out = Pipe(); p.standardOutput = out
        var buffer = ""
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            guard !d.isEmpty, let s = String(data: d, encoding: .utf8) else { h.readabilityHandler = nil; return }
            buffer += s
            if let r = buffer.range(of: "KERN_READY "), let end = buffer[r.upperBound...].firstIndex(of: "\n") {
                let base = String(buffer[r.upperBound..<end])
                buffer = String(buffer[buffer.index(after: end)...])       // keep listening: a model switch restarts the engine, maybe on a new port
                DispatchQueue.main.async { self?.web.load(URLRequest(url: URL(string: base + "?token=" + token)!)) }
            }
        }
        p.terminationHandler = { [weak self] proc in
            DispatchQueue.main.async {
                guard let self = self, !self.quitting else { return }
                self.loading.stringValue = "KARG's engine stopped (code \(proc.terminationStatus)). Details: ~/Library/Logs/KARG/backend.log"
                self.loading.isHidden = false; self.web.isHidden = true; self.map.close()
            }
        }
        do { try p.run(); backend = p } catch {
            loading.stringValue = "Could not start KARG: \(error.localizedDescription)"
        }
    }

    var quitting = false
    func applicationWillTerminate(_ n: Notification) {
        quitting = true
        backend?.terminate()
        map.quit()
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { true }

    // ---- file pickers: WKWebView shows nothing for <input type=file> unless the app opens the panel itself ----
    func webView(_ w: WKWebView, runOpenPanelWith p: WKOpenPanelParameters, initiatedByFrame f: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = p.allowsMultipleSelection
        panel.canChooseFiles = true; panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { r in completionHandler(r == .OK ? panel.urls : nil) }
    }

    // ---- questions and messages of the page: without these, WKWebView shows nothing and answers "no" ----
    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo,
                 completionHandler: @escaping (Bool) -> Void) { askSheet(m, over: window, completionHandler) }
    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo,
                 completionHandler: @escaping () -> Void) { askSheet(m, over: window, cancel: false) { _ in completionHandler() } }

    // ---- web view ----
    func webView(_ w: WKWebView, didStartProvisionalNavigation nav: WKNavigation!) { map.close() }      // a model switch loads the page anew, without the Trace tab

    func webView(_ w: WKWebView, didFinish nav: WKNavigation!) {
        loading.isHidden = true; web.isHidden = false
        sendAwake()
    }

    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = a.request.url, u.host != "127.0.0.1" {          // links open in the user's browser, never in KARG
            NSWorkspace.shared.open(u); decisionHandler(.cancel); return
        }
        decisionHandler(.allow)
    }

    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) {
        guard let body = m.body as? [String: Any], let action = body["action"] as? String else { return }
        if action == "openFile" || action == "revealFile" || action == "saveCopy", let path = body["path"] as? String, FileManager.default.fileExists(atPath: path) {
            let u = URL(fileURLWithPath: path)
            if action == "openFile" { NSWorkspace.shared.open(u) }
            else if action == "revealFile" { NSWorkspace.shared.activateFileViewerSelecting([u]) }
            else {
                let sp = NSSavePanel(); sp.nameFieldStringValue = u.lastPathComponent; sp.canCreateDirectories = true
                sp.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
                sp.beginSheetModal(for: window) { r in
                    guard r == .OK, let dest = sp.url else { return }
                    try? FileManager.default.removeItem(at: dest); try? FileManager.default.copyItem(at: u, to: dest)
                }
            }
            return
        }
        if action == "pickFolder" {
            let panel = NSOpenPanel()
            panel.canChooseDirectories = true; panel.canChooseFiles = false; panel.canCreateDirectories = true
            panel.prompt = "Use This Folder"; panel.message = "Choose the folder KARG works in"
            panel.beginSheetModal(for: window) { r in
                guard r == .OK, let u = panel.url,
                      let js = try? String(data: JSONSerialization.data(withJSONObject: [u.path]), encoding: .utf8) else { return }
                self.web.evaluateJavaScript("window.kernSetWorkspace(\(js)[0])")
            }
        } else if action == "keepAwake" {
            awake.on = body["on"] as? Bool ?? false
        } else if action == "mapPlace" {
            func n(_ k: String) -> CGFloat { CGFloat((body[k] as? NSNumber)?.doubleValue ?? 0) }
            map.place(tile: body["tile"] as? Bool ?? false, NSRect(x: n("x"), y: n("y"), width: n("w"), height: n("h")), hide: body["hide"] as? Bool ?? false)
        } else if action == "mapRetry" {
            map.retry()
        } else if action == "mapClose" {
            map.close()
        } else if action == "awakeIntroSeen" {
            awake.seen = true
        } else if action == "confirmOwner" {
            confirmOwner(String((body["why"] as? String ?? "let this phone control KARG").prefix(80)))
        } else if action == "joinReady" {
            pageReady = true; showInvite()
        } else if action == "dictate" {
            (body["on"] as? Bool ?? false) ? voice.start() : voice.stop()
        } else if action == "open", let s = body["url"] as? String, let u = URL(string: s), ["http", "https"].contains(u.scheme ?? "") {
            NSWorkspace.shared.open(u)
        }
    }

    // ---- menus (the Edit menu also makes copy, paste and undo work in the text box) ----
    @objc func newChat() { web.evaluateJavaScript("document.getElementById('new').click()") }

    func buildMenu() {
        let main = NSMenu()
        func sub(_ title: String, _ items: [NSMenuItem]) {
            let it = NSMenuItem(); let m = NSMenu(title: title); items.forEach(m.addItem); it.submenu = m; main.addItem(it)
        }
        func item(_ t: String, _ a: Selector?, _ k: String, _ mods: NSEvent.ModifierFlags = .command, target: AnyObject? = nil) -> NSMenuItem {
            let i = NSMenuItem(title: t, action: a, keyEquivalent: k); i.keyEquivalentModifierMask = mods; i.target = target; return i
        }
        sub("KARG", [item("About KARG", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), ""), .separator(),
                     item("Hide KARG", #selector(NSApplication.hide(_:)), "h"), .separator(),
                     item("Quit KARG", #selector(NSApplication.terminate(_:)), "q")])
        sub("File", [item("New Chat", #selector(newChat), "n", target: self), item("Close Window", #selector(NSWindow.performClose(_:)), "w")])
        sub("Edit", [item("Undo", Selector(("undo:")), "z"), item("Redo", Selector(("redo:")), "z", [.command, .shift]), .separator(),
                     item("Cut", #selector(NSText.cut(_:)), "x"), item("Copy", #selector(NSText.copy(_:)), "c"),
                     item("Paste", #selector(NSText.paste(_:)), "v"), item("Select All", #selector(NSText.selectAll(_:)), "a")])
        sub("Window", [item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"), item("Zoom", #selector(NSWindow.performZoom(_:)), "")])
        NSApp.mainMenu = main
    }
}

// ---- keep awake: while the switch is on, macOS does not idle-sleep and does not slow KARG down in the background. The
// screen may still turn off and lock. It is a request tied to this process: macOS drops it when KARG quits or crashes, no
// system setting is changed, and no password is needed. On battery it pauses at 20% until the Mac is plugged in. ----
final class Awake: NSObject {
    static let key = "keepAwake", floor = 20
    var changed: () -> Void = {}
    private var activity: NSObjectProtocol?
    private var paused = false
    private var battery: Int?                       // percent while running on battery, nil when plugged in or no battery

    override init() {
        super.init()
        let me = Unmanaged.passUnretained(self).toOpaque()
        if let src = IOPSNotificationCreateRunLoopSource({ p in
            Unmanaged<Awake>.fromOpaque(p!).takeUnretainedValue().update()
        }, me)?.takeRetainedValue() { CFRunLoopAddSource(CFRunLoopGetMain(), src, .commonModes) }
        update()
    }

    var on: Bool {
        get { UserDefaults.standard.bool(forKey: Awake.key) }
        set { UserDefaults.standard.set(newValue, forKey: Awake.key); update() }
    }
    var seen: Bool {                                // the notice on the first visit to Agent Tasks; kept here because the page's own storage starts empty at each launch
        get { UserDefaults.standard.bool(forKey: "awakeIntroSeen") }
        set { UserDefaults.standard.set(newValue, forKey: "awakeIntroSeen"); changed() }
    }
    var state: [String: Any] { ["on": on, "seen": seen, "paused": on && paused, "battery": battery ?? NSNull()] }

    /// paused at 20% or less on battery; once paused, only the charger ends it, so it can't flip back and forth
    static func pause(battery: Int?, was: Bool) -> Bool {
        guard let b = battery else { return false }
        return was || b <= floor
    }

    static func readBattery() -> Int? {
        guard let info = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
              let list = IOPSCopyPowerSourcesList(info)?.takeRetainedValue() as? [CFTypeRef] else { return nil }
        for s in list {
            guard let d = IOPSGetPowerSourceDescription(info, s)?.takeUnretainedValue() as? [String: Any],
                  d[kIOPSTypeKey] as? String == kIOPSInternalBatteryType,
                  d[kIOPSPowerSourceStateKey] as? String == kIOPSBatteryPowerValue,
                  let now = d[kIOPSCurrentCapacityKey] as? Int, let top = d[kIOPSMaxCapacityKey] as? Int, top > 0 else { continue }
            return now * 100 / top
        }
        return nil
    }

    private func update() {
        battery = Awake.readBattery()
        paused = Awake.pause(battery: battery, was: paused)
        let want = on && !paused
        if want, activity == nil {
            activity = ProcessInfo.processInfo.beginActivity(options: .userInitiated, reason: "KARG is keeping this Mac awake")
        } else if !want, let a = activity {
            ProcessInfo.processInfo.endActivity(a); activity = nil
        }
        changed()
    }
}

// ---- the full history map in the Trace tab: the page of KARG Trace, a separate app on this Mac that keeps the person's chats from
// every AI tool. It gets a web view of its own above KARG's page (its page refuses to be framed), which exists only while the tab shows
// it. KARG starts KARG Trace when it is not running, and on quit stops it only then. The person signs in on its page themselves: KARG
// never sees the password, and the sign-in cookie stays in this app's own web storage, so it is still there after a restart. ----
/// On Home the map is a picture in a square: a click goes to the square under it, which opens the Trace tab.
final class MapView: WKWebView {
    var tile = false
    override func hitTest(_ p: NSPoint) -> NSView? { tile ? nil : super.hitTest(p) }
    override var acceptsFirstResponder: Bool { !tile && super.acceptsFirstResponder }
}

final class HistoryMap: NSObject, WKNavigationDelegate, WKUIDelegate {
    static let home = "http://localhost:4747"           // never 127.0.0.1: the sign-in cookie belongs to the name "localhost"
    static let inside = Bundle.main.resourceURL!.appendingPathComponent("trace")       // KARG Trace with a Node of its own, so nothing else has to be installed
    static let bundled = FileManager.default.fileExists(atPath: inside.appendingPathComponent("src/server.mjs").path)
    static let folder = bundled ? inside : FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications/KARG Trace")
    static let note = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/KARG/start-note.json")
    enum Answer { case trace, other, none }             // what is on the port: KARG Trace, some other program, nothing

    let under: WKWebView, window: NSWindow, tell: (String, String) -> Void
    private var view: MapView?, server: Process?, rect = NSRect.zero, hide = false, ready = false, tile = false
    private var old = false                             // shown in the square, but this KARG Trace cannot be small
    private var turn = 0                                // goes up when the view closes or tries again, so late answers are dropped

    init(over: WKWebView, in w: NSWindow, tell: @escaping (String, String) -> Void) { under = over; window = w; self.tell = tell }

    func place(tile t: Bool, _ r: NSRect, hide h: Bool) {
        let other = t != tile; rect = r; hide = h; tile = t
        guard let v = view else { open(); return }
        v.tile = t; v.layer?.cornerRadius = t ? 14 : 18
        if t, let f = window.firstResponder as? NSView, f.isDescendant(of: v) { window.makeFirstResponder(under) }
        layout()
        if other { look() }
    }

    /// The page changes between the whole tab and the small square on Home. Its script may start a moment after the page counts as loaded, so
    /// this waits for it. An older KARG Trace has no small one: Home then says so.
    private func look() {
        guard ready, let v = view else { return }
        let t = turn, small = tile
        if !small { old = false; layout(); tell("ready", "") }          // the whole tab works with any KARG Trace
        v.callAsyncJavaScript("const end = Date.now() + 4000; while (!window.kargMode && Date.now() < end) await new Promise((r) => setTimeout(r, 40)); return window.kargMode ? (kargMode(small), 1) : 0",
                              arguments: ["small": small], in: nil, in: .page) { [weak self] a in
            guard small, let self = self, t == self.turn, self.tile else { return }
            self.old = (try? a.get()) as? Int != 1; self.layout(); self.tell(self.old ? "old" : "ready", "")
        }
    }

    private func layout() {
        guard let v = view, let root = under.superview else { return }
        var r = rect; if !under.isFlipped { r.origin.y = under.bounds.height - r.maxY }
        v.frame = root.convert(r, from: under); v.isHidden = hide || !ready || old
    }

    private func open() {
        let c = WKWebViewConfiguration(); c.websiteDataStore = .default()       // kept on disk: the sign-in lasts
        let v = MapView(frame: .zero, configuration: c); v.tile = tile
        v.navigationDelegate = self; v.uiDelegate = self
        v.setValue(false, forKey: "drawsBackground"); v.underPageBackgroundColor = .clear       // KARG's dark glass shows behind the map
        v.wantsLayer = true; v.layer?.cornerRadius = tile ? 14 : 18; v.layer?.masksToBounds = true
        v.autoresizingMask = [.width, .height]          // follows the window's edge until the page sends the new place
        view = v; ready = false; old = false
        under.superview?.addSubview(v, positioned: .above, relativeTo: under); layout()
        start()
    }

    func close() {
        turn += 1
        guard let v = view else { return }
        if let f = window.firstResponder as? NSView, f.isDescendant(of: v) { window.makeFirstResponder(under) }
        view = nil; ready = false
        v.navigationDelegate = nil; v.uiDelegate = nil; v.stopLoading(); v.removeFromSuperview()        // its page process ends with it
    }

    func retry() { if view == nil { open() } else { ready = false; layout(); start() } }

    func quit() { if let s = server, s.isRunning { s.terminate() } }

    private func fail(_ text: String) { ready = false; layout(); tell("failed", text) }

    private func start() {
        turn += 1; let t = turn
        tell("starting", "")
        ask { [weak self] a in
            guard let self = self, t == self.turn else { return }
            switch a {
            case .trace: self.load()
            case .other: self.fail("Another program is using KARG Trace's address, localhost:4747. Close it, then try again.")
            case .none: self.launch(t)
            }
        }
    }

    private func load() { view?.load(URLRequest(url: URL(string: HistoryMap.home + "/?in=karg" + (tile ? "&tile=1" : ""))!)) }

    private func ask(_ done: @escaping (Answer) -> Void) {
        var q = URLRequest(url: URL(string: HistoryMap.home + "/api/me")!, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 4)
        q.httpShouldHandleCookies = false
        URLSession.shared.dataTask(with: q) { d, _, e in
            let j = d.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            let a: Answer = j?["setup"] is Bool && j?["signedIn"] is Bool ? .trace : (e as? URLError)?.code == .cannotConnectToHost ? .none : .other
            DispatchQueue.main.async { done(a) }
        }.resume()
    }

    private func launch(_ t: Int) {
        if let s = server, s.isRunning { wait(t, 60); return }      // ours, still starting
        guard FileManager.default.fileExists(atPath: HistoryMap.folder.appendingPathComponent("src/server.mjs").path) else {
            fail("KARG Trace is not in your Applications folder (~/Applications/KARG Trace)."); return
        }
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let node = HistoryMap.node()
            DispatchQueue.main.async {
                guard let self = self, t == self.turn else { return }
                guard let node = node else { self.fail("KARG Trace needs Node.js 22.15 or newer. Install it from nodejs.org, then try again."); return }
                let p = Process()
                p.executableURL = URL(fileURLWithPath: node); p.arguments = ["--no-warnings", "src/server.mjs"]
                p.currentDirectoryURL = HistoryMap.folder
                p.standardInput = FileHandle.nullDevice; p.standardOutput = FileHandle.nullDevice
                let log = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/KARG/trace.log")
                FileManager.default.createFile(atPath: log.path, contents: nil)
                p.standardError = (try? FileHandle(forWritingTo: log)) ?? FileHandle.nullDevice
                do { try p.run(); self.server = p } catch { self.fail("KARG could not start KARG Trace: \(error.localizedDescription)"); return }
                self.wait(t, 60)
            }
        }
    }

    private func wait(_ t: Int, _ left: Int) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
            guard let self = self, t == self.turn else { return }
            self.ask { a in
                guard t == self.turn else { return }
                if a == .trace { self.load() }
                else if left > 0, self.server?.isRunning == true { self.wait(t, left - 1) }
                else { self.fail("KARG Trace did not start. Details: ~/Library/Logs/KARG/trace.log") }
            }
        }
    }

    /// a Mac app does not get the Terminal's PATH: first the node KARG Trace itself wrote down, then the places its own starter looks
    static func node() -> String? {
        if bundled { return inside.appendingPathComponent("bin/karg-trace").path }
        var list: [String] = []
        if let d = try? Data(contentsOf: note), let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
           let c = j["command"] as? [String], let n = c.first { list.append(n) }
        for d in (ProcessInfo.processInfo.environment["PATH"] ?? "").split(separator: ":") { list.append("\(d)/node") }
        list += ["/opt/homebrew/opt/node@24/bin/node", "/opt/homebrew/bin/node", "/usr/local/bin/node", "/usr/local/opt/node@24/bin/node"]
        return list.first(where: fits)
    }

    static func fits(_ path: String) -> Bool {          // the same version test as "KARG Trace.command"
        guard path.hasPrefix("/"), FileManager.default.isExecutableFile(atPath: path) else { return false }
        let p = Process(); p.executableURL = URL(fileURLWithPath: path)
        p.arguments = ["-e", "const [a,b]=process.versions.node.split('.').map(Number);process.exit(a>22&&!(a===23&&b<8)||a===22&&b>=15?0:1)"]
        p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return false }
        p.waitUntilExit(); return p.terminationStatus == 0
    }

    // ---- its page ----
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let u = a.request.url else { decisionHandler(.cancel); return }
        if u.scheme == "http", u.host == "localhost", u.port == 4747 { decisionHandler(.allow); return }
        if a.navigationType == .linkActivated, ["http", "https"].contains(u.scheme ?? "") { NSWorkspace.shared.open(u) }     // other links: the person's own browser
        decisionHandler(.cancel)
    }
    func webView(_ w: WKWebView, didFinish nav: WKNavigation!) { ready = true; look() }
    func webView(_ w: WKWebView, didFailProvisionalNavigation nav: WKNavigation!, withError e: Error) {
        if (e as NSError).code != NSURLErrorCancelled { fail("The map did not open: \(e.localizedDescription)") }
    }
    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo,
                 completionHandler: @escaping (Bool) -> Void) { askSheet(m, over: window, completionHandler) }
    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo,
                 completionHandler: @escaping () -> Void) { askSheet(m, over: window, cancel: false) { _ in completionHandler() } }
    func webViewWebContentProcessDidTerminate(_ w: WKWebView) { fail("The map closed because it ran out of memory or stopped working.") }
    func webView(_ w: WKWebView, runOpenPanelWith p: WKOpenPanelParameters, initiatedByFrame f: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {                  // Connections: adding an export .zip
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = p.allowsMultipleSelection; panel.canChooseFiles = true; panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { r in completionHandler(r == .OK ? panel.urls : nil) }
    }
}

// ---- voice: macOS speech recognition turns what the person says into text in the message box. It runs on this Mac
// when the Mac supports it (no audio leaves the Mac then) and needs no model of KARG's own, so it costs no memory. ----
final class Voice {
    let send: (String, Bool, String?) -> Void
    let engine = AVAudioEngine()
    var req: SFSpeechAudioBufferRecognitionRequest?
    var task: SFSpeechRecognitionTask?
    var done = ""                                   // text from earlier pauses: macOS ends a recognition after a long pause
    init(_ send: @escaping (String, Bool, String?) -> Void) { self.send = send }

    func start() {
        SFSpeechRecognizer.requestAuthorization { st in
            DispatchQueue.main.async {
                guard st == .authorized else {
                    self.send("", false, "KARG needs Speech Recognition turned on: System Settings > Privacy & Security > Speech Recognition."); return
                }
                AVCaptureDevice.requestAccess(for: .audio) { ok in
                    DispatchQueue.main.async {
                        if ok { self.begin() } else {
                            self.send("", false, "KARG needs the microphone: System Settings > Privacy & Security > Microphone.")
                        }
                    }
                }
            }
        }
    }

    func begin() {
        stop(); done = ""
        guard let rec = SFSpeechRecognizer(), rec.isAvailable else { send("", false, "Speech recognition isn't available right now."); return }
        let r = SFSpeechAudioBufferRecognitionRequest()
        r.shouldReportPartialResults = true
        if rec.supportsOnDeviceRecognition { r.requiresOnDeviceRecognition = true }
        r.addsPunctuation = true
        req = r
        let input = engine.inputNode
        input.installTap(onBus: 0, bufferSize: 1024, format: input.outputFormat(forBus: 0)) { b, _ in r.append(b) }
        engine.prepare()
        do { try engine.start() } catch { send("", false, "KARG could not use the microphone."); return }
        task = rec.recognitionTask(with: r) { [weak self] res, err in
            guard let self = self else { return }
            if let res = res {
                let t = res.bestTranscription.formattedString
                DispatchQueue.main.async { self.send(t, res.isFinal, nil) }
            }
            if err != nil || res?.isFinal == true {
                DispatchQueue.main.async { if self.engine.isRunning { self.begin() } }   // keep listening after a pause
            }
        }
    }

    func stop() {
        if engine.isRunning { engine.stop(); engine.inputNode.removeTap(onBus: 0) }
        req?.endAudio(); task?.finish(); req = nil; task = nil
    }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
