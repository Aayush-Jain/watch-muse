import Foundation
import SwiftUI
import WatchKit

@MainActor
final class MuseClient: ObservableObject {
    @AppStorage("serverURL") var serverURL: String = "http://192.168.1.100:8765"
    @AppStorage("apiToken") var apiToken: String = ""
    @AppStorage("museName") var museName: String = "Muse"
    @AppStorage("voiceEnabled") var voiceEnabled: Bool = true
    @AppStorage("themeRaw") var themeRaw: String = MuseTheme.nebula.rawValue
    @AppStorage("accessoryRaw") var accessoryRaw: String = MuseAccessory.halo.rawValue

    @Published var avatarState: AvatarState = .idle
    @Published var statusMessage: String = "Tap to talk"
    @Published var lastReply: String = "Hi! Tap my face and tell me what to handle."
    @Published var isConnected: Bool = false

    @Published var approvals: [ApprovalItem] = []
    @Published var alerts: [AlertItem] = []
    @Published var tasks: [TaskItem] = []
    @Published var monitors: [MonitorItem] = []
    @Published var memories: [MemoryItem] = []
    @Published var goals: [GoalItem] = []

    let audio = AudioManager()

    private var wsTask: URLSessionWebSocketTask?
    private let session: URLSession = {
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 60
        cfg.waitsForConnectivity = true
        return URLSession(configuration: cfg)
    }()

    var theme: MuseTheme {
        MuseTheme(rawValue: themeRaw) ?? .nebula
    }

    var accessory: MuseAccessory {
        MuseAccessory(rawValue: accessoryRaw) ?? .halo
    }

    var unreadBadgeCount: Int {
        approvals.count + alerts.filter { !$0.read }.count
    }

    private var cleanBaseURL: String {
        serverURL.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
    }

    private func makeRequest(_ path: String, method: String = "GET") -> URLRequest? {
        guard let url = URL(string: "\(cleanBaseURL)\(path)") else { return nil }
        var req = URLRequest(url: url)
        req.httpMethod = method
        if !apiToken.isEmpty {
            req.setValue("Bearer \(apiToken)", forHTTPHeaderField: "Authorization")
        }
        return req
    }

    // MARK: - WebSocket Real-Time Connection
    func connectWebSocket() {
        disconnectWebSocket()
        let wsBase = cleanBaseURL
            .replacingOccurrences(of: "https://", with: "wss://")
            .replacingOccurrences(of: "http://", with: "ws://")
        var full = "\(wsBase)/ws"
        if !apiToken.isEmpty {
            full += "?token=\(apiToken)"
        }
        guard let url = URL(string: full) else { return }

        let task = session.webSocketTask(with: url)
        wsTask = task
        task.resume()
        isConnected = true
        receiveNextMessage()
    }

    func disconnectWebSocket() {
        wsTask?.cancel(with: .goingAway, reason: nil)
        wsTask = nil
        isConnected = false
    }

    private func receiveNextMessage() {
        wsTask?.receive { [weak self] result in
            Task { @MainActor in
                guard let self else { return }
                switch result {
                case .success(let message):
                    if case .string(let text) = message {
                        self.handleWSMessage(text)
                    }
                    self.receiveNextMessage()
                case .failure:
                    self.isConnected = false
                    try? await Task.sleep(nanoseconds: 4_000_000_000)
                    self.connectWebSocket()
                }
            }
        }
    }

    private func handleWSMessage(_ jsonText: String) {
        guard let data = jsonText.data(using: .utf8),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let type = obj["type"] as? String else { return }

        switch type {
        case "state":
            if let stateStr = obj["avatar_state"] as? String, let st = AvatarState(rawValue: stateStr) {
                avatarState = st
            }
            if let msg = obj["status_message"] as? String {
                statusMessage = msg
            }
        case "approval_requested":
            WKInterfaceDevice.current().play(.notification)
            Task { await refreshAll() }
        case "approval_resolved", "task_updated", "monitors_updated":
            Task { await refreshAll() }
        case "alert":
            WKInterfaceDevice.current().play(.notification)
            Task { await refreshAll() }
        default:
            break
        }
    }

    // MARK: - Voice & Text Interactions
    func toggleVoiceCapture() {
        if audio.isRecording {
            guard let data = audio.stopRecording() else {
                avatarState = .idle
                statusMessage = "Tap to talk"
                return
            }
            Task { await uploadVoice(audioData: data) }
        } else {
            if audio.startRecording() {
                avatarState = .listening
                statusMessage = "Listening... tap to send"
            } else {
                statusMessage = "Mic unavailable"
            }
        }
    }

    func uploadVoice(audioData: Data) async {
        guard var req = makeRequest("/api/voice", method: "POST") else {
            statusMessage = "Invalid server URL"
            return
        }
        avatarState = .thinking
        statusMessage = "Thinking..."

        let boundary = "WatchMuse-\(UUID().uuidString)"
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")

        var body = Data()
        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append("Content-Disposition: form-data; name=\"audio\"; filename=\"voice.m4a\"\r\n".data(using: .utf8)!)
        body.append("Content-Type: audio/mp4\r\n\r\n".data(using: .utf8)!)
        body.append(audioData)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)
        req.httpBody = body

        do {
            let (data, _) = try await session.data(for: req)
            let decoded = try JSONDecoder().decode(ChatResponse.self, from: data)
            await handleChatResponse(decoded)
        } catch {
            avatarState = .idle
            statusMessage = "Connection failed"
            lastReply = "Couldn't reach Mac server at \(cleanBaseURL)."
        }
    }

    func sendText(_ text: String) async {
        guard var req = makeRequest("/api/chat", method: "POST") else { return }
        avatarState = .thinking
        statusMessage = "Thinking..."
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let payload: [String: Any] = [
            "text": text,
            "source": "watch",
            "generate_audio": voiceEnabled,
        ]
        req.httpBody = try? JSONSerialization.data(withJSONObject: payload)

        do {
            let (data, _) = try await session.data(for: req)
            let decoded = try JSONDecoder().decode(ChatResponse.self, from: data)
            await handleChatResponse(decoded)
        } catch {
            avatarState = .idle
            statusMessage = "Offline"
            lastReply = "Could not reach \(cleanBaseURL)."
        }
    }

    private func handleChatResponse(_ resp: ChatResponse) async {
        lastReply = resp.reply
        WKInterfaceDevice.current().play(.success)

        if voiceEnabled {
            if let audioPath = resp.audioUrl, let audioURL = URL(string: "\(cleanBaseURL)\(audioPath)") {
                avatarState = .speaking
                statusMessage = "Speaking..."
                if let (wavData, _) = try? await session.data(from: audioURL) {
                    audio.playAudioData(wavData) { [weak self] in
                        self?.avatarState = .idle
                        self?.statusMessage = "Tap to talk"
                    }
                    await refreshAll()
                    return
                }
            }
            // Fallback to on-device watchOS speech synthesis
            avatarState = .speaking
            audio.speakFallback(resp.reply)
        }

        avatarState = .idle
        statusMessage = "Tap to talk"
        await refreshAll()
    }

    // MARK: - Sentinel Approvals & Data Sync
    func resolveApproval(id: String, approved: Bool) async {
        guard var req = makeRequest("/api/approvals/\(id)", method: "POST") else { return }
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["approved": approved])
        _ = try? await session.data(for: req)
        WKInterfaceDevice.current().play(approved ? .success : .failure)
        await refreshAll()
    }

    func forgetMemory(id: String) async {
        guard let req = makeRequest("/api/memories/\(id)", method: "DELETE") else { return }
        _ = try? await session.data(for: req)
        await refreshAll()
    }

    func markAlertRead(id: String) async {
        guard let req = makeRequest("/api/alerts/\(id)/read", method: "POST") else { return }
        _ = try? await session.data(for: req)
        await refreshAll()
    }

    func testConnection() async -> String {
        guard let req = makeRequest("/api/health") else { return "Invalid URL" }
        do {
            let (data, _) = try await session.data(for: req)
            let health = try JSONDecoder().decode(HealthResponse.self, from: data)
            isConnected = true
            museName = health.museName
            return health.geminiConfigured ? "Connected to \(health.museName)!" : "Connected (add GEMINI_API_KEY)"
        } catch {
            isConnected = false
            return "Failed: \(error.localizedDescription)"
        }
    }

    func refreshAll() async {
        async let ap: ApprovalsResponse? = fetchJSON("/api/approvals")
        async let al: AlertsResponse? = fetchJSON("/api/alerts")
        async let tk: TasksResponse? = fetchJSON("/api/tasks")
        async let mo: MonitorsResponse? = fetchJSON("/api/monitors")
        async let me: MemoriesResponse? = fetchJSON("/api/memories")
        async let go: GoalsResponse? = fetchJSON("/api/goals")

        if let r = await ap { approvals = r.approvals }
        if let r = await al { alerts = r.alerts }
        if let r = await tk { tasks = r.tasks }
        if let r = await mo { monitors = r.monitors }
        if let r = await me { memories = r.memories }
        if let r = await go { goals = r.goals }
    }

    private func fetchJSON<T: Decodable>(_ path: String) async -> T? {
        guard let req = makeRequest(path) else { return nil }
        guard let (data, _) = try? await session.data(for: req) else { return nil }
        return try? JSONDecoder().decode(T.self, from: data)
    }
}
