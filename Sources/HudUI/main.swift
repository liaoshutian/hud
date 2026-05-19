import AppKit
import Combine
import SwiftUI

struct HudSession: Codable, Identifiable, Equatable {
    let id: String
    let name: String
    let tool: String
    let cwd: String
    let pid: Int
    let startedAt: String
    let updatedAt: String
    let originBundleId: String?
    let originAppName: String?
    let status: String
    let activityStatus: String?
    let latestText: String
    let rawSnapshotPath: String?
    var displayLatestText: String?
    var displayActivityStatus: String?

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case tool
        case cwd
        case pid
        case startedAt
        case updatedAt
        case originBundleId
        case originAppName
        case status
        case activityStatus
        case latestText
        case rawSnapshotPath
    }

    var hudLatestText: String {
        displayLatestText ?? latestText
    }

    var hudActivityStatus: String? {
        displayActivityStatus ?? activityStatus
    }

    func hydratingDisplay() -> HudSession {
        guard
            let rawSnapshotPath,
            let text = try? String(contentsOfFile: rawSnapshotPath, encoding: .utf8),
            !text.isEmpty
        else {
            return self
        }
        let summary = TerminalSummary.summarize(text: text, processStatus: status)
        var copy = self
        copy.displayLatestText = summary.latestText
        copy.displayActivityStatus = summary.activityStatus
        return copy
    }
}

struct SessionRegistryPayload: Codable {
    let sessions: [HudSession]
}

enum TerminalSummary {
    static func summarize(text: String, processStatus: String) -> (latestText: String, activityStatus: String) {
        let screenLines = renderedTerminalLines(text)
        let rawLines = cleanedLines(text)
        let lines = screenLines.isEmpty ? rawLines : screenLines
        let latest = latestHudLine(lines: rawLines)
            ?? latestHudLine(lines: lines)
            ?? latestFallback(lines: lines)
        return (latest, classify(text: text, latestText: latest, processStatus: processStatus))
    }

    private static func cleanText(_ text: String) -> String {
        var result = replacingCursorForward(in: text)
        result = replacingRegex("\u{001B}\\].*?(?:\u{0007}|\u{001B}\\\\)", in: result, with: "")
        result = replacingRegex("\u{001B}\\[[0-?]*[ -/]*[@-~]", in: result, with: "")
        result = replacingRegex(#"\[(?:\?\d+|\d+(?:;\d+)*)[A-Za-z]"#, in: result, with: "")
        result = result.replacingOccurrences(of: "\r", with: "\n")
        result = replacingRegex(#"[ \t]+"#, in: result, with: " ")
        return result.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private static func replacingCursorForward(in text: String) -> String {
        let pattern = "\u{001B}\\[(\\d*)C"
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return text }
        let nsText = text as NSString
        let matches = regex.matches(in: text, range: NSRange(location: 0, length: nsText.length)).reversed()
        var result = text
        for match in matches {
            let countText = match.range(at: 1).location == NSNotFound ? "" : nsText.substring(with: match.range(at: 1))
            let count = Int(countText.isEmpty ? "1" : countText) ?? 1
            if let range = Range(match.range, in: result) {
                result.replaceSubrange(range, with: String(repeating: " ", count: count))
            }
        }
        return result
    }

    private static func replacingRegex(_ pattern: String, in text: String, with replacement: String) -> String {
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return text }
        let range = NSRange(location: 0, length: (text as NSString).length)
        return regex.stringByReplacingMatches(in: text, range: range, withTemplate: replacement)
    }

    private static func cleanedLines(_ text: String) -> [String] {
        text.split(whereSeparator: \.isNewline)
            .map { cleanText(String($0)) }
            .filter { !$0.isEmpty }
    }

    private static func renderedTerminalLines(_ text: String, maxRows: Int = 120, maxCols: Int = 240) -> [String] {
        var screen = Array(repeating: Array(repeating: Character(" "), count: maxCols), count: 1)
        var row = 0
        var col = 0
        let chars = Array(text)
        var index = 0

        func ensureRow(_ target: Int) {
            if target >= maxRows {
                let overflow = min(target - maxRows + 1, screen.count)
                if overflow > 0 {
                    screen.removeFirst(overflow)
                }
                while screen.count < maxRows {
                    screen.append(Array(repeating: Character(" "), count: maxCols))
                }
                row = maxRows - 1
                return
            }
            while target >= screen.count {
                screen.append(Array(repeating: Character(" "), count: maxCols))
            }
        }

        func newLine() {
            row += 1
            col = 0
            ensureRow(row)
        }

        func parseParams(_ sequence: String) -> [Int] {
            guard !sequence.isEmpty else { return [0] }
            var body = String(sequence.dropLast())
            if body.hasPrefix("?") {
                body.removeFirst()
            }
            let values = body.split(separator: ";", omittingEmptySubsequences: false).map { Int($0) ?? 0 }
            return values.isEmpty ? [0] : values
        }

        func applyCSI(_ sequence: String) {
            guard let final = sequence.last else { return }
            let params = parseParams(sequence)
            let count = params.first == 0 ? 1 : (params.first ?? 1)
            switch final {
            case "A":
                row = max(0, row - count)
            case "B":
                row = min(maxRows - 1, row + count)
                ensureRow(row)
            case "C":
                col = min(maxCols - 1, col + count)
            case "D":
                col = max(0, col - count)
            case "G":
                col = min(maxCols - 1, max(0, count - 1))
            case "H", "f":
                row = min(maxRows - 1, max(0, (params.first == 0 ? 1 : (params.first ?? 1)) - 1))
                let column = params.count > 1 ? (params[1] == 0 ? 1 : params[1]) : 1
                col = min(maxCols - 1, max(0, column - 1))
                ensureRow(row)
            case "K":
                ensureRow(row)
                let mode = params.first ?? 0
                if mode == 1 {
                    for cursor in 0...col {
                        screen[row][cursor] = " "
                    }
                } else if mode == 2 {
                    screen[row] = Array(repeating: Character(" "), count: maxCols)
                } else {
                    for cursor in col..<maxCols {
                        screen[row][cursor] = " "
                    }
                }
            case "J":
                if params.first == 2 {
                    screen = Array(repeating: Array(repeating: Character(" "), count: maxCols), count: 1)
                    row = 0
                    col = 0
                }
            default:
                break
            }
        }

        while index < chars.count {
            let char = chars[index]
            if char == "\u{001B}" {
                if index + 1 < chars.count && chars[index + 1] == "[" {
                    var end = index + 2
                    while end < chars.count {
                        let scalar = String(chars[end]).unicodeScalars.first?.value ?? 0
                        if scalar >= 64 && scalar <= 126 {
                            break
                        }
                        end += 1
                    }
                    if end < chars.count {
                        applyCSI(String(chars[(index + 2)...end]))
                        index = end + 1
                        continue
                    }
                }
                if index + 1 < chars.count && chars[index + 1] == "]" {
                    var end = index + 2
                    while end < chars.count {
                        if chars[end] == "\u{0007}" {
                            end += 1
                            break
                        }
                        if chars[end] == "\u{001B}" && end + 1 < chars.count && chars[end + 1] == "\\" {
                            end += 2
                            break
                        }
                        end += 1
                    }
                    index = end
                    continue
                }
                index += 1
                continue
            }

            if char == "\r" {
                col = 0
            } else if char == "\n" {
                newLine()
            } else if char == "\u{0008}" {
                col = max(0, col - 1)
            } else if String(char).unicodeScalars.allSatisfy({ $0.value >= 32 }) {
                ensureRow(row)
                screen[row][col] = char
                if col < maxCols - 1 {
                    col += 1
                } else {
                    newLine()
                }
            }
            index += 1
        }

        return screen
            .map { cleanText(String($0).trimmingCharacters(in: .whitespaces)) }
            .filter { !$0.isEmpty }
    }

    private static func latestHudLine(lines: [String]) -> String? {
        for index in stride(from: lines.count - 1, through: 0, by: -1) {
            let candidate = cleanText(lines[index])
            guard isMeaningful(candidate), !isOptionLine(candidate) else { continue }
            if isQuestion(candidate) {
                if let context = promptContext(lines: lines, promptIndex: index) {
                    return "\(candidate) \(context)"
                }
                return candidate
            }
            if let error = errorText(candidate) {
                return error
            }
            if let assistant = assistantText(candidate) {
                return assistant
            }
        }
        return nil
    }

    private static func latestFallback(lines: [String]) -> String {
        let meaningful = lines
            .map(stripTerminalPrefix)
            .filter { isMeaningful($0) && !isOptionLine($0) && !isInputPrompt($0) && !$0.hasPrefix("claude --resume ") }
        return meaningful.suffix(3).joined(separator: " / ")
    }

    private static func assistantText(_ line: String) -> String? {
        let cleaned = cleanText(line)
        if cleaned.lowercased().hasPrefix("※ recap:") {
            let text = cleaned.dropFirst("※ recap:".count).trimmingCharacters(in: .whitespacesAndNewlines)
            return text.isEmpty ? nil : text
        }
        guard let first = cleaned.first, "●⏺⚫•◉◦".contains(first) else { return nil }
        let text = cleaned.dropFirst().trimmingCharacters(in: .whitespacesAndNewlines)
        return isMeaningful(text) ? text : nil
    }

    private static func errorText(_ line: String) -> String? {
        let candidate = stripTerminalPrefix(line)
        let lowered = candidate.lowercased()
        if lowered.contains("api error:") || lowered.hasPrefix("error:") || lowered.contains("permission denied") {
            return candidate
        }
        return nil
    }

    private static func promptContext(lines: [String], promptIndex: Int) -> String? {
        let lowerBound = max(0, promptIndex - 10)
        for index in stride(from: promptIndex - 1, through: lowerBound, by: -1) {
            if cleanText(lines[index]) == "Bash command" {
                for commandIndex in (index + 1)..<promptIndex {
                    let candidate = cleanText(lines[commandIndex])
                    if isShellCommand(candidate) {
                        return candidate
                    }
                }
                return nil
            }
        }

        let contextLowerBound = max(0, promptIndex - 8)
        for index in stride(from: promptIndex - 1, through: contextLowerBound, by: -1) {
            let candidate = cleanText(lines[index])
            if isMeaningful(candidate) && isShellCommand(candidate) {
                return candidate
            }
        }
        return nil
    }

    private static func stripTerminalPrefix(_ line: String) -> String {
        replacingRegex(#"^[\s│┃║⎿└├─✓✗•●⏺◐·✢-✿*›>❯-]+"#, in: cleanText(line), with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private static func isMeaningful(_ line: String) -> Bool {
        let prefixes = [
            "Bash(", "Read(", "Edit(", "Write(", "Update(", "Grep(", "Glob(", "LS(", "Task(", "TodoWrite(",
            "Searched for ", "Read ", "Listed ", "Opened changes in ", "Save file to continue", "Esc to cancel",
            "Interrupted · What should Claude do instead?", "Press Ctrl-C again", "Resume this session with:",
            "Thinking", "Processing", "Deciphering", "Moseying", "Baked for ", "Churned for ", "Sautéed for "
        ]
        let contains = [
            "[Sonnet ", "Context ", "Usage ", "MCPs", "bypass permissions on", "accept edits on",
            "skill descriptions dropped", "git:(", " thought for ", " tokens", "/effort", "/eff",
            "Checking for updates", "Bash ×", "Read ×", "AskUserQuestion ×", "ctrl+r to search"
        ]
        let cleaned = cleanText(line)
        if cleaned.isEmpty { return false }
        if cleaned == "·" { return false }
        if prefixes.contains(where: { cleaned.hasPrefix($0) }) { return false }
        if isActivityStatusLine(cleaned) { return false }
        if cleaned.range(of: #"^\d{1,3}$"#, options: .regularExpression) != nil { return false }
        if cleaned.range(of: #"^(\d+;){2,}\d+m\d*$"#, options: .regularExpression) != nil { return false }
        if cleaned.range(of: #"^\??\d+[A-Za-z]$"#, options: .regularExpression) != nil { return false }
        if cleaned.range(of: #"^\d+\s*\d*s\s*·\s*timeout\s+\d+m\)?$"#, options: .regularExpression) != nil { return false }
        if cleaned.range(of: #"^\d+\s*\d*s\s*·\s*[↑↓]\s*[\d.]+[kKmM]?\s*tokens\s*·\s*thought for .*$"#, options: .regularExpression) != nil { return false }
        if isSplitActivityFragment(cleaned) { return false }
        if contains.contains(where: { cleaned.contains($0) }) { return false }
        let ruleCharacters = CharacterSet(charactersIn: "─╌━═- ")
        if cleaned.unicodeScalars.allSatisfy({ ruleCharacters.contains($0) }) { return false }
        return true
    }

    private static func isSplitActivityFragment(_ line: String) -> Bool {
        let compact = line.replacingOccurrences(of: #"\s+"#, with: "", options: .regularExpression).lowercased()
        if compact.isEmpty { return false }
        if compact.count <= "waddling".count + 3 && compact.allSatisfy({ "waddling…↓0123456789".contains($0) }) {
            return true
        }
        if compact.count <= "deciphering".count && compact.allSatisfy({ "deciphering…".contains($0) }) {
            return true
        }
        return line.count <= 5 && line.range(of: #"^[A-Za-z ]+$"#, options: .regularExpression) != nil
    }

    private static func isActivityStatusLine(_ line: String) -> Bool {
        let stripped = stripTerminalPrefix(line)
        return stripped.range(
            of: #"^([A-Za-z]+ing|Churned|Baked|Sautéed|Sauteed)(\.\.\.| for\b|…|\b).*$"#,
            options: [.regularExpression, .caseInsensitive]
        ) != nil
    }

    private static func isQuestion(_ line: String) -> Bool {
        let lowered = line.lowercased()
        return lowered.hasPrefix("do you want ") && line.hasSuffix("?")
            || lowered.hasPrefix("would you like ") && line.hasSuffix("?")
            || line.hasSuffix("?")
    }

    private static func isOptionLine(_ line: String) -> Bool {
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        return trimmed.range(of: #"^[›>❯]?\s*\d+[.)]\s+.+"#, options: .regularExpression) != nil
    }

    private static func isInputPrompt(_ line: String) -> Bool {
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        return trimmed == "❯" || trimmed == ">"
    }

    private static func isShellCommand(_ line: String) -> Bool {
        let tools = ["npm", "pnpm", "yarn", "node", "python", "python3", "uv", "swift", "git", "make", "cargo", "fornax-cli"]
        return tools.contains(where: { line.contains($0) })
            || line.contains(" > ")
            || line.contains(" 2>&1")
            || line.contains(" && ")
            || line.contains(" | ")
            || line.contains("$!")
    }

    private static func classify(text: String, latestText: String, processStatus: String) -> String {
        let lowered = cleanText(latestText).lowercased()
        let needsAttention = [
            "do you want", "allow this", "permission denied", "permission", "approval", "approve",
            "error:", "traceback", "failed", "failure", "blocked", "需要", "确认", "允许", "权限", "失败", "错误", "报错", "阻塞"
        ]
        if needsAttention.contains(where: { lowered.contains($0) }) { return "needs_attention" }
        if processStatus == "starting" { return "new" }
        if ["exited", "stale", "stopped"].contains(processStatus) { return "stopped" }

        let completed = ["completed", "complete", "done", "success", "succeeded", "passed", "build complete", "已完成", "完成", "成功", "通过"]
        if completed.contains(where: { lowered.contains($0) }) { return "completed" }

        let tail = cleanedLines(text).suffix(12).joined(separator: " ").lowercased()
        let active = ["thinking", "processing", "wandering", "reading ", "running ", "writing ", "editing ", "searching", "读取", "处理中", "正在"]
        if active.contains(where: { tail.contains($0) }) { return "working" }
        if !latestText.isEmpty && cleanedLines(text).suffix(8).contains(where: isInputPrompt) { return "completed" }
        return "working"
    }
}

enum HudAppearanceMode {
    var label: String {
        switch self {
        case .system:
            return "跟随系统"
        case .light:
            return "亮色"
        case .dark:
            return "暗色"
        }
    }

    case system
    case light
    case dark
}

@MainActor
final class HudSettings: ObservableObject {
    private static let translucentKey = "hud.translucentMode"
    private static let opacityKey = "hud.panelOpacity"
    private static let appearanceKey = "hud.appearanceMode"

    @Published var appearanceMode: HudAppearanceMode {
        didSet {
            UserDefaults.standard.set(appearanceMode.storageValue, forKey: Self.appearanceKey)
        }
    }
    @Published var translucentMode: Bool {
        didSet {
            UserDefaults.standard.set(translucentMode, forKey: Self.translucentKey)
        }
    }
    @Published var panelOpacity: Double {
        didSet {
            let clamped = min(0.96, max(0.35, panelOpacity))
            if clamped != panelOpacity {
                panelOpacity = clamped
                return
            }
            UserDefaults.standard.set(panelOpacity, forKey: Self.opacityKey)
        }
    }

    init() {
        if UserDefaults.standard.object(forKey: Self.translucentKey) == nil {
            translucentMode = true
        } else {
            translucentMode = UserDefaults.standard.bool(forKey: Self.translucentKey)
        }
        let savedOpacity = UserDefaults.standard.double(forKey: Self.opacityKey)
        panelOpacity = savedOpacity == 0 ? 0.70 : min(0.96, max(0.35, savedOpacity))
        let savedAppearance = UserDefaults.standard.string(forKey: Self.appearanceKey)
        appearanceMode = HudAppearanceMode(storageValue: savedAppearance) ?? .system
    }
}

extension HudAppearanceMode: CaseIterable, Identifiable {
    var id: String { storageValue }

    var storageValue: String {
        switch self {
        case .system:
            return "system"
        case .light:
            return "light"
        case .dark:
            return "dark"
        }
    }

    init?(storageValue: String?) {
        switch storageValue {
        case "system":
            self = .system
        case "light":
            self = .light
        case "dark":
            self = .dark
        default:
            return nil
        }
    }
}

@MainActor
final class SessionStore: ObservableObject {
    @Published var sessions: [HudSession] = []

    private let registryURL: URL
    private let displayRegistryURL: URL
    private var timer: Timer?

    init() {
        let runtime = ProcessInfo.processInfo.environment["HUD_RUNTIME_DIR"] ?? "/tmp/hud"
        self.registryURL = URL(fileURLWithPath: runtime).appendingPathComponent("registry.json")
        self.displayRegistryURL = URL(fileURLWithPath: runtime).appendingPathComponent("display_registry.json")
    }

    func start() {
        refresh()
        timer = Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { [weak self] _ in
            Task { @MainActor in
                self?.refresh()
            }
        }
    }

    func refresh() {
        let sourceURL = FileManager.default.fileExists(atPath: displayRegistryURL.path) ? displayRegistryURL : registryURL
        guard let data = try? Data(contentsOf: sourceURL) else {
            sessions = []
            return
        }
        do {
            let payload = try JSONDecoder().decode(SessionRegistryPayload.self, from: data)
            sessions = payload.sessions
                .filter { $0.status != "stale" }
                .sorted { $0.startedAt < $1.startedAt }
        } catch {
            sessions = []
        }
    }

    func activateOrigin(for session: HudSession) {
        guard
            let bundleId = session.originBundleId,
            let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleId)
        else {
            NSSound.beep()
            return
        }
        NSWorkspace.shared.openApplication(
            at: url,
            configuration: NSWorkspace.OpenConfiguration()
        )
    }

    func deleteExited(_ session: HudSession) {
        guard session.status == "exited" else { return }
        sessions.removeAll { $0.id == session.id }
        let payload = SessionRegistryPayload(sessions: sessions)
        do {
            let data = try JSONEncoder().encode(payload)
            try data.write(to: registryURL, options: [.atomic])
        } catch {
            refresh()
        }
    }
}

struct HudRootView: View {
    @ObservedObject var store: SessionStore
    @ObservedObject var settings: HudSettings
    let showSettings: () -> Void
    let quit: () -> Void
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if store.sessions.isEmpty {
                EmptyRow()
            } else {
                ForEach(store.sessions) { session in
                    HStack(spacing: 6) {
                        SessionRow(session: session) {
                            store.activateOrigin(for: session)
                        }
                            .frame(maxWidth: .infinity)

                        if session.status == "exited" {
                            Button {
                                store.deleteExited(session)
                            } label: {
                                Image(systemName: "xmark")
                                    .font(.system(size: 10, weight: .bold))
                                    .foregroundStyle(.secondary)
                                    .frame(width: 18, height: 18)
                            }
                            .buttonStyle(.plain)
                            .help("删除会话")
                        }
                    }
                    .padding(.trailing, 10)
                    if session.id != store.sessions.last?.id {
                        Divider().opacity(0.22)
                    }
                }
            }
        }
        .frame(minWidth: 360, idealWidth: 620, maxWidth: .infinity, alignment: .leading)
        .fixedSize(horizontal: false, vertical: true)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(panelBackground)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(panelBorder, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
        .shadow(color: panelShadow, radius: 18, x: 0, y: 8)
        .contextMenu {
            Button("设置") {
                showSettings()
            }
            Button("退出") {
                quit()
            }
        }
    }

    private var panelBackground: Color {
        if settings.translucentMode {
            return colorScheme == .dark
                ? Color(nsColor: .windowBackgroundColor).opacity(max(0.35, settings.panelOpacity - 0.10))
                : Color(nsColor: .windowBackgroundColor).opacity(settings.panelOpacity)
        }
        return colorScheme == .dark
            ? Color(nsColor: .windowBackgroundColor).opacity(0.92)
            : Color(nsColor: .windowBackgroundColor).opacity(0.96)
    }

    private var panelBorder: Color {
        if settings.translucentMode {
            return colorScheme == .dark ? Color.white.opacity(0.18) : Color.black.opacity(0.13)
        }
        return colorScheme == .dark ? Color.white.opacity(0.12) : Color.black.opacity(0.10)
    }

    private var panelShadow: Color {
        if settings.translucentMode {
            return colorScheme == .dark ? Color.black.opacity(0.45) : Color.black.opacity(0.22)
        }
        return colorScheme == .dark ? Color.black.opacity(0.38) : Color.black.opacity(0.18)
    }
}

struct EmptyRow: View {
    var body: some View {
        Text("暂无 HUD 会话。使用 hud claude 或 hud traecli 启动。")
            .font(.system(size: 11))
            .foregroundStyle(.secondary)
            .lineLimit(1)
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct SessionRow: View {
    let session: HudSession
    let activate: () -> Void
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        HStack(alignment: .center, spacing: 8) {
            toolIcon
            Text(session.hudLatestText.isEmpty ? "等待输出..." : session.hudLatestText)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(.primary)
                .lineLimit(2)
                .layoutPriority(1)
                .onTapGesture(perform: activate)
                .background(CursorTrackingView(cursor: .pointingHand))
            Spacer(minLength: 0)
            Text(displayStatus)
                .font(.system(size: 9, weight: .bold))
                .foregroundStyle(statusForeground)
                .padding(.horizontal, 5)
                .padding(.vertical, 2)
                .background(statusBackground)
                .clipShape(Capsule())
                .lineLimit(1)
        }
        .padding(.leading, 10)
        .padding(.vertical, 5)
        .frame(maxWidth: .infinity)
    }

    private var toolIcon: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .fill(iconColor)
            Text(session.tool.prefix(1).uppercased())
                .font(.system(size: 11, weight: .bold, design: .monospaced))
                .foregroundStyle(.white)
        }
        .frame(width: 22, height: 22)
    }

    private var iconColor: Color {
        session.tool == "claude" ? Color(red: 0.78, green: 0.35, blue: 0.18) : Color(red: 0.1, green: 0.45, blue: 0.62)
    }

    private var displayStatus: String {
        if session.status == "exited" {
            return "停止"
        }
        switch session.hudActivityStatus {
        case "new":
            return "新"
        case "completed":
            return "已完成"
        case "needs_attention":
            return "需处理问题"
        case "stopped":
            return "停止"
        default:
            return "工作中"
        }
    }

    private var statusForeground: Color {
        if session.status == "exited" {
            return colorScheme == .dark ? Color(red: 0.82, green: 0.84, blue: 0.86) : Color(red: 0.35, green: 0.36, blue: 0.38)
        }
        switch session.hudActivityStatus {
        case "new":
            return colorScheme == .dark ? Color(red: 1.00, green: 0.88, blue: 0.48) : Color(red: 0.28, green: 0.24, blue: 0.08)
        case "completed":
            return colorScheme == .dark ? Color(red: 0.68, green: 0.82, blue: 1.00) : Color(red: 0.05, green: 0.27, blue: 0.57)
        case "needs_attention":
            return colorScheme == .dark ? Color(red: 1.00, green: 0.74, blue: 0.44) : Color(red: 0.48, green: 0.20, blue: 0.02)
        case "stopped":
            return colorScheme == .dark ? Color(red: 0.82, green: 0.84, blue: 0.86) : Color(red: 0.35, green: 0.36, blue: 0.38)
        default:
            return colorScheme == .dark ? Color(red: 0.58, green: 0.92, blue: 0.68) : Color(red: 0.03, green: 0.33, blue: 0.18)
        }
    }

    private var statusBackground: Color {
        if session.status == "exited" {
            return colorScheme == .dark ? Color.white.opacity(0.12) : Color.black.opacity(0.07)
        }
        switch session.hudActivityStatus {
        case "new":
            return colorScheme == .dark ? Color(red: 0.30, green: 0.24, blue: 0.06).opacity(0.95) : Color(red: 0.96, green: 0.88, blue: 0.48).opacity(0.95)
        case "completed":
            return colorScheme == .dark ? Color(red: 0.08, green: 0.20, blue: 0.38).opacity(0.95) : Color(red: 0.74, green: 0.84, blue: 1.00).opacity(0.95)
        case "needs_attention":
            return colorScheme == .dark ? Color(red: 0.38, green: 0.16, blue: 0.04).opacity(0.95) : Color(red: 1.00, green: 0.79, blue: 0.50).opacity(0.95)
        case "stopped":
            return colorScheme == .dark ? Color.white.opacity(0.12) : Color.black.opacity(0.07)
        default:
            return colorScheme == .dark ? Color(red: 0.04, green: 0.26, blue: 0.14).opacity(0.95) : Color(red: 0.68, green: 0.90, blue: 0.76).opacity(0.95)
        }
    }

    private func shortPath(_ path: String) -> String {
        let url = URL(fileURLWithPath: path)
        return url.lastPathComponent.isEmpty ? path : url.lastPathComponent
    }
}

struct CursorTrackingView: NSViewRepresentable {
    let cursor: NSCursor

    func makeNSView(context: Context) -> TrackingCursorView {
        let view = TrackingCursorView()
        view.cursor = cursor
        return view
    }

    func updateNSView(_ nsView: TrackingCursorView, context: Context) {
        nsView.cursor = cursor
        nsView.refreshTrackingArea()
    }
}

final class TrackingCursorView: NSView {
    var cursor: NSCursor = .arrow
    private var trackingArea: NSTrackingArea?

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        refreshTrackingArea()
    }

    func refreshTrackingArea() {
        if let trackingArea {
            removeTrackingArea(trackingArea)
        }
        let area = NSTrackingArea(
            rect: bounds,
            options: [.mouseEnteredAndExited, .cursorUpdate, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        trackingArea = area
        addTrackingArea(area)
    }

    override func resetCursorRects() {
        addCursorRect(bounds, cursor: cursor)
    }

    override func cursorUpdate(with event: NSEvent) {
        cursor.set()
    }

    override func mouseEntered(with event: NSEvent) {
        cursor.set()
    }
}

enum CliInstallStatus {
    case bundledCliMissing
    case installed
    case notInstalled
    case pointsElsewhere(String)

    var menuTitle: String {
        switch self {
        case .bundledCliMissing:
            return "命令行工具：当前 App 未内置"
        case .installed:
            return "命令行工具：已安装"
        case .notInstalled:
            return "命令行工具：未安装"
        case .pointsElsewhere:
            return "命令行工具：指向其他位置"
        }
    }
}

@MainActor
final class CliInstaller {
    private let linkPath = "/usr/local/bin/hud"
    private let promptedKey = "hud.cliInstallPrompted"

    var bundledCliPath: String? {
        guard let resourceURL = Bundle.main.resourceURL else { return nil }
        let url = resourceURL.appendingPathComponent("hud")
        return FileManager.default.isExecutableFile(atPath: url.path) ? url.path : nil
    }

    func status() -> CliInstallStatus {
        guard let bundledCliPath else {
            return .bundledCliMissing
        }
        guard FileManager.default.fileExists(atPath: linkPath) else {
            return .notInstalled
        }
        do {
            let destination = try FileManager.default.destinationOfSymbolicLink(atPath: linkPath)
            let resolved = URL(fileURLWithPath: destination, relativeTo: URL(fileURLWithPath: linkPath).deletingLastPathComponent())
                .standardizedFileURL
                .path
            let bundled = URL(fileURLWithPath: bundledCliPath).standardizedFileURL.path
            return resolved == bundled ? .installed : .pointsElsewhere(resolved)
        } catch {
            return .pointsElsewhere(linkPath)
        }
    }

    func promptInstallIfNeeded() {
        guard bundledCliPath != nil else { return }
        guard case .installed = status() else {
            if !UserDefaults.standard.bool(forKey: promptedKey) {
                UserDefaults.standard.set(true, forKey: promptedKey)
                let alert = NSAlert()
                alert.messageText = "安装 HUD 命令行工具？"
                alert.informativeText = "这会创建 /usr/local/bin/hud，指向当前 HUD.app 内置的 CLI。之后你可以在终端直接运行 hud claude。"
                alert.addButton(withTitle: "安装")
                alert.addButton(withTitle: "稍后")
                if alert.runModal() == .alertFirstButtonReturn {
                    install()
                }
            }
            return
        }
    }

    @discardableResult
    func install() -> Bool {
        guard let bundledCliPath else {
            showResult(title: "无法安装", message: "当前 App bundle 没有内置 hud CLI。请使用 release 版本的 HUD.app。")
            return false
        }
        let success = runPrivilegedShell(
            script: "mkdir -p /usr/local/bin && ln -sf ",
            arguments: [bundledCliPath, linkPath]
        )
        showResult(
            title: success ? "命令行工具已安装" : "安装失败",
            message: success ? "/usr/local/bin/hud 已指向当前 HUD.app。" : "没有完成 /usr/local/bin/hud 的创建。"
        )
        return success
    }

    @discardableResult
    func uninstall() -> Bool {
        let success = runPrivilegedShell(script: "rm -f ", arguments: [linkPath])
        showResult(
            title: success ? "命令行工具已卸载" : "卸载失败",
            message: success ? "已删除 /usr/local/bin/hud。" : "没有完成 /usr/local/bin/hud 的删除。"
        )
        return success
    }

    private func runPrivilegedShell(script: String, arguments: [String]) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        process.arguments = [
            "-e", "on run argv",
            "-e", "set commandText to \"\(script)\"",
            "-e", "repeat with arg in argv",
            "-e", "set commandText to commandText & quoted form of (arg as text) & \" \"",
            "-e", "end repeat",
            "-e", "do shell script commandText with administrator privileges",
            "-e", "end run"
        ] + arguments
        do {
            try process.run()
            process.waitUntilExit()
            return process.terminationStatus == 0
        } catch {
            return false
        }
    }

    private func showResult(title: String, message: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = message
        alert.addButton(withTitle: "好")
        alert.runModal()
    }
}

struct SettingsView: View {
    @ObservedObject var settings: HudSettings

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Text("设置")
                .font(.system(size: 18, weight: .semibold))

            Toggle("透明模式", isOn: $settings.translucentMode)
                .toggleStyle(.switch)

            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("透明度")
                    Spacer()
                    Text("\(Int(settings.panelOpacity * 100))%")
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
                ProgressView(value: settings.panelOpacity, total: 1.0)
                Slider(value: $settings.panelOpacity, in: 0.35...0.96, step: 0.01)
                    .disabled(!settings.translucentMode)
            }

            Picker("配色模式", selection: $settings.appearanceMode) {
                ForEach(HudAppearanceMode.allCases) { mode in
                    Text(mode.label).tag(mode)
                }
            }
            .pickerStyle(.segmented)

            Spacer(minLength: 0)
        }
        .padding(18)
        .frame(width: 380, height: 230, alignment: .topLeading)
    }
}

@MainActor
final class SettingsWindowController {
    private let window: NSWindow
    private let panelController: HudPanelController
    private let settings: HudSettings

    init(settings: HudSettings, panelController: HudPanelController) {
        self.settings = settings
        self.panelController = panelController
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 380, height: 230),
            styleMask: [.titled, .closable, .miniaturizable],
            backing: .buffered,
            defer: false
        )
        window.title = "HUD 设置"
        window.isReleasedWhenClosed = false
        window.center()
        window.contentView = NSHostingView(rootView: SettingsView(settings: settings))
        settings.$appearanceMode.sink { [weak panelController] mode in
            Task { @MainActor in
                panelController?.applyAppearance(mode)
            }
        }.store(in: &cancellables)
    }

    func show() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private var cancellables: Set<AnyCancellable> = []
}

@MainActor
final class HudPanelController {
    private let panel: NSPanel
    private let hostingView: NSHostingView<HudRootView>
    private let store: SessionStore
    private let settings: HudSettings

    init(store: SessionStore, settings: HudSettings, showSettings: @escaping () -> Void, quit: @escaping () -> Void) {
        self.store = store
        self.settings = settings
        panel = NSPanel(
            contentRect: NSRect(x: 80, y: 500, width: 620, height: 48),
            styleMask: [.nonactivatingPanel, .borderless, .resizable],
            backing: .buffered,
            defer: false
        )
        panel.title = "hud-ui"
        panel.isFloatingPanel = true
        panel.level = .floating
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.isMovableByWindowBackground = true
        panel.hidesOnDeactivate = false
        panel.minSize = NSSize(width: 360, height: 36)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        hostingView = NSHostingView(rootView: HudRootView(store: store, settings: settings, showSettings: showSettings, quit: quit))
        panel.contentView = hostingView
        applyAppearance(settings.appearanceMode)
    }

    func applyAppearance(_ mode: HudAppearanceMode) {
        settings.appearanceMode = mode
        switch mode {
        case .system:
            panel.appearance = nil
            hostingView.appearance = nil
        case .light:
            let appearance = NSAppearance(named: .aqua)
            panel.appearance = appearance
            hostingView.appearance = appearance
        case .dark:
            let appearance = NSAppearance(named: .darkAqua)
            panel.appearance = appearance
            hostingView.appearance = appearance
        }
    }

    func toggle() {
        if panel.isVisible {
            panel.orderOut(nil)
        } else {
            show()
        }
    }

    func show() {
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private let store = SessionStore()
    private let settings = HudSettings()
    private let cliInstaller = CliInstaller()
    private var panelController: HudPanelController?
    private var settingsWindowController: SettingsWindowController?
    private var statusItem: NSStatusItem?
    private var cliStatusItem: NSMenuItem?
    private var installCliItem: NSMenuItem?
    private var uninstallCliItem: NSMenuItem?
    private var systemAppearanceItem: NSMenuItem?
    private var lightAppearanceItem: NSMenuItem?
    private var darkAppearanceItem: NSMenuItem?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        let panelController = HudPanelController(
            store: store,
            settings: settings,
            showSettings: { [weak self] in
                self?.settingsWindowController?.show()
            },
            quit: {
                NSApp.terminate(nil)
            }
        )
        self.panelController = panelController
        settingsWindowController = SettingsWindowController(settings: settings, panelController: panelController)
        configureMenuBar()
        store.start()
        panelController.show()
        cliInstaller.promptInstallIfNeeded()
    }

    private func configureMenuBar() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.title = "HUD"
        let menu = NSMenu()
        menu.addItem(menuItem(title: "显示 HUD", action: #selector(showHud), keyEquivalent: "h"))
        menu.addItem(menuItem(title: "刷新", action: #selector(refresh), keyEquivalent: "r"))
        menu.addItem(menuItem(title: "设置…", action: #selector(showSettings), keyEquivalent: ","))
        menu.addItem(.separator())
        cliStatusItem = NSMenuItem(title: "命令行工具：检查中", action: nil, keyEquivalent: "")
        cliStatusItem?.isEnabled = false
        menu.addItem(cliStatusItem!)
        installCliItem = menuItem(title: "安装命令行工具", action: #selector(installCli))
        uninstallCliItem = menuItem(title: "卸载命令行工具", action: #selector(uninstallCli))
        menu.addItem(installCliItem!)
        menu.addItem(uninstallCliItem!)
        menu.addItem(.separator())
        menu.addItem(appearanceMenuItem())
        menu.addItem(.separator())
        menu.addItem(menuItem(title: "退出", action: #selector(quit), keyEquivalent: "q"))
        item.menu = menu
        statusItem = item
        updateAppearanceMenuState()
        updateCliMenuState()
    }

    private func menuItem(title: String, action: Selector, keyEquivalent: String = "") -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: keyEquivalent)
        item.target = self
        return item
    }

    private func appearanceMenuItem() -> NSMenuItem {
        let root = NSMenuItem(title: "配色模式", action: nil, keyEquivalent: "")
        let submenu = NSMenu()
        systemAppearanceItem = menuItem(title: "跟随系统", action: #selector(useSystemAppearance))
        lightAppearanceItem = menuItem(title: "亮色", action: #selector(useLightAppearance))
        darkAppearanceItem = menuItem(title: "暗色", action: #selector(useDarkAppearance))
        submenu.addItem(systemAppearanceItem!)
        submenu.addItem(lightAppearanceItem!)
        submenu.addItem(darkAppearanceItem!)
        root.submenu = submenu
        return root
    }

    private func setAppearance(_ mode: HudAppearanceMode) {
        settings.appearanceMode = mode
        panelController?.applyAppearance(mode)
        updateAppearanceMenuState()
    }

    private func updateAppearanceMenuState() {
        systemAppearanceItem?.state = settings.appearanceMode == .system ? .on : .off
        lightAppearanceItem?.state = settings.appearanceMode == .light ? .on : .off
        darkAppearanceItem?.state = settings.appearanceMode == .dark ? .on : .off
    }

    private func updateCliMenuState() {
        let status = cliInstaller.status()
        cliStatusItem?.title = status.menuTitle
        switch status {
        case .bundledCliMissing:
            installCliItem?.isEnabled = false
            uninstallCliItem?.isEnabled = false
        case .installed:
            installCliItem?.isEnabled = false
            uninstallCliItem?.isEnabled = true
        case .notInstalled:
            installCliItem?.isEnabled = true
            uninstallCliItem?.isEnabled = false
        case .pointsElsewhere:
            installCliItem?.isEnabled = true
            uninstallCliItem?.isEnabled = false
        }
    }

    @objc private func showHud() {
        panelController?.show()
    }

    @objc private func refresh() {
        store.refresh()
    }

    @objc private func showSettings() {
        settingsWindowController?.show()
    }

    @objc private func useSystemAppearance() {
        setAppearance(.system)
    }

    @objc private func useLightAppearance() {
        setAppearance(.light)
    }

    @objc private func useDarkAppearance() {
        setAppearance(.dark)
    }

    @objc private func installCli() {
        _ = cliInstaller.install()
        updateCliMenuState()
    }

    @objc private func uninstallCli() {
        _ = cliInstaller.uninstall()
        updateCliMenuState()
    }

    @objc private func quit() {
        NSApp.terminate(nil)
    }
}

var retainedDelegate: AppDelegate?

MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    retainedDelegate = delegate
    app.delegate = delegate
    app.run()
}
