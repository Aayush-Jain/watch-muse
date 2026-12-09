import Foundation
import SwiftUI

enum AvatarState: String, Codable {
    case idle
    case listening
    case thinking
    case working
    case speaking
    case approval
    case dizzy
    case charging
}

enum MuseTheme: String, CaseIterable, Identifiable {
    case nebula = "Nebula"
    case mint = "Mint"
    case sunset = "Sunset"
    case cyber = "Cyber"

    var id: String { rawValue }

    var primaryColor: Color {
        switch self {
        case .nebula: return Color(red: 0.49, green: 0.36, blue: 1.0)
        case .mint: return Color(red: 0.18, green: 0.83, blue: 0.75)
        case .sunset: return Color(red: 1.0, green: 0.44, blue: 0.36)
        case .cyber: return Color(red: 0.22, green: 0.74, blue: 0.98)
        }
    }

    var secondaryColor: Color {
        switch self {
        case .nebula: return Color(red: 0.18, green: 0.83, blue: 0.75)
        case .mint: return Color(red: 0.42, green: 0.95, blue: 0.65)
        case .sunset: return Color(red: 1.0, green: 0.76, blue: 0.28)
        case .cyber: return Color(red: 0.75, green: 0.32, blue: 1.0)
        }
    }
}

enum MuseAccessory: String, CaseIterable, Identifiable {
    case none = "Classic"
    case halo = "Halo"
    case antenna = "Antenna"
    case glasses = "Shades"

    var id: String { rawValue }
}

struct ChatResponse: Codable {
    let transcript: String?
    let reply: String
    let audioUrl: String?

    enum CodingKeys: String, CodingKey {
        case transcript
        case reply
        case audioUrl = "audio_url"
    }
}

struct ApprovalItem: Codable, Identifiable {
    let id: String
    let toolName: String
    let summary: String
    let status: String

    enum CodingKeys: String, CodingKey {
        case id
        case toolName = "tool_name"
        case summary
        case status
    }
}

struct ApprovalsResponse: Codable {
    let approvals: [ApprovalItem]
}

struct AlertItem: Codable, Identifiable {
    let id: String
    let title: String
    let body: String
    let kind: String
    let read: Bool
}

struct AlertsResponse: Codable {
    let alerts: [AlertItem]
}

struct TaskItem: Codable, Identifiable {
    let id: String
    let title: String
    let status: String
    let result: String
}

struct TasksResponse: Codable {
    let tasks: [TaskItem]
}

struct MonitorItem: Codable, Identifiable {
    let id: String
    let name: String
    let scheduleExpr: String
    let active: Bool

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case scheduleExpr = "schedule_expr"
        case active
    }
}

struct MonitorsResponse: Codable {
    let monitors: [MonitorItem]
}

struct MemoryItem: Codable, Identifiable {
    let id: String
    let category: String
    let content: String
}

struct MemoriesResponse: Codable {
    let memories: [MemoryItem]
}

struct GoalItem: Codable, Identifiable {
    let id: String
    let title: String
    let details: String
    let status: String
}

struct GoalsResponse: Codable {
    let goals: [GoalItem]
}

struct HealthResponse: Codable {
    let status: String
    let museName: String
    let geminiConfigured: Bool

    enum CodingKeys: String, CodingKey {
        case status
        case museName = "muse_name"
        case geminiConfigured = "gemini_configured"
    }
}
