import SwiftUI
import WatchKit

struct AvatarFaceView: View {
    @ObservedObject var client: MuseClient
    @ObservedObject var motion: MotionAndBatteryMonitor

    @State private var crownAngle: Double = 0
    @State private var isBlinking: Bool = false
    @State private var breathe: Bool = false
    @State private var showDictationSheet: Bool = false
    @State private var typedText: String = ""

    private var effectiveState: AvatarState {
        if motion.isDizzy { return .dizzy }
        if client.avatarState == .idle && motion.isCharging { return .charging }
        if !client.approvals.isEmpty && client.avatarState == .idle { return .approval }
        return client.avatarState
    }

    var body: some View {
        ZStack {
            // Ambient Muse Charm glow
            RadialGradient(
                gradient: Gradient(colors: [
                    glowColor.opacity(breathe ? 0.42 : 0.22),
                    Color.black
                ]),
                center: .center,
                startRadius: 10,
                endRadius: 95
            )
            .ignoresSafeArea()

            VStack(spacing: 6) {
                // Top compact header
                HStack(spacing: 5) {
                    Circle()
                        .fill(client.isConnected ? Color.green : Color.orange)
                        .frame(width: 6, height: 6)
                    Text(client.museName)
                        .font(.system(size: 12, weight: .semibold, design: .rounded))
                        .foregroundStyle(.secondary)
                    if client.unreadBadgeCount > 0 {
                        Text("\(client.unreadBadgeCount)")
                            .font(.system(size: 10, weight: .bold))
                            .padding(.horizontal, 5)
                            .padding(.vertical, 1)
                            .background(Color.orange)
                            .foregroundStyle(.black)
                            .clipShape(Capsule())
                    }
                }

                // Living Muse Avatar (tap to speak, spin Digital Crown to play!)
                ZStack {
                    if effectiveState == .listening {
                        Circle()
                            .stroke(client.theme.secondaryColor.opacity(0.65), lineWidth: 3)
                            .frame(width: 104, height: 104)
                            .scaleEffect(breathe ? 1.15 : 0.94)
                    }

                    if effectiveState == .thinking || effectiveState == .working {
                        Circle()
                            .trim(from: 0, to: 0.35)
                            .stroke(client.theme.secondaryColor, style: StrokeStyle(lineWidth: 3, lineCap: .round))
                            .frame(width: 102, height: 102)
                            .rotationEffect(.degrees(breathe ? 360 : 0))
                    }

                    // Avatar Body
                    Circle()
                        .fill(
                            LinearGradient(
                                colors: [client.theme.primaryColor, client.theme.secondaryColor],
                                startPoint: .topLeading,
                                endPoint: .bottomTrailing
                            )
                        )
                        .frame(width: 84, height: 84)
                        .shadow(color: glowColor.opacity(0.6), radius: 12)
                        .scaleEffect(effectiveState == .speaking && breathe ? 1.07 : 1.0)
                        .rotationEffect(.degrees(effectiveState == .dizzy ? 22 : crownAngle * 0.25))

                    // Accessory
                    accessoryOverlay
                        .offset(y: -44)

                    // Expressive Eyes & Mouth
                    VStack(spacing: 8) {
                        HStack(spacing: 18) {
                            eyeView
                            eyeView
                        }
                        .offset(x: motion.tiltX * 6, y: -motion.tiltY * 4)

                        mouthView
                    }
                    .rotationEffect(.degrees(effectiveState == .dizzy ? 22 : crownAngle * 0.15))
                }
                .frame(height: 106)
                .contentShape(Circle())
                .onTapGesture {
                    client.toggleVoiceCapture()
                }
                .onLongPressGesture {
                    showDictationSheet = true
                }

                // Status & crisp reply preview
                Text(statusLine)
                    .font(.system(size: 11, weight: .semibold, design: .rounded))
                    .foregroundStyle(effectiveState == .approval ? Color.yellow : Color.secondary)
                    .lineLimit(1)

                Text(client.lastReply)
                    .font(.system(size: 11, design: .rounded))
                    .foregroundStyle(.primary.opacity(0.9))
                    .multilineTextAlignment(.center)
                    .lineLimit(2)
                    .padding(.horizontal, 6)
            }
            .padding(.bottom, 4)
        }
        .focusable(true)
        .digitalCrownRotation(
            $crownAngle,
            from: -720,
            through: 720,
            by: 12,
            sensitivity: .medium,
            isContinuous: true,
            isHapticFeedbackEnabled: true
        )
        .sheet(isPresented: $showDictationSheet) {
            VStack(spacing: 8) {
                Text("Ask \(client.museName)")
                    .font(.headline)
                TextField("Dictate or scribble...", text: $typedText)
                Button("Send") {
                    let msg = typedText.trimmingCharacters(in: .whitespacesAndNewlines)
                    typedText = ""
                    showDictationSheet = false
                    if !msg.isEmpty {
                        Task { await client.sendText(msg) }
                    }
                }
                .buttonStyle(.borderedProminent)
            }
        }
        .onAppear {
            withAnimation(.easeInOut(duration: 1.5).repeatForever(autoreverses: true)) {
                breathe = true
            }
        }
        .task {
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 3_600_000_000)
                withAnimation(.easeInOut(duration: 0.1)) { isBlinking = true }
                try? await Task.sleep(nanoseconds: 140_000_000)
                withAnimation(.easeInOut(duration: 0.1)) { isBlinking = false }
            }
        }
    }

    private var glowColor: Color {
        switch effectiveState {
        case .approval: return .orange
        case .charging: return .green
        case .listening: return client.theme.secondaryColor
        default: return client.theme.primaryColor
        }
    }

    private var statusLine: String {
        switch effectiveState {
        case .dizzy: return "Whoa! Easy there!"
        case .charging: return "Charging up!"
        case .approval: return "Swipe right to approve"
        default: return client.statusMessage
        }
    }

    @ViewBuilder
    private var eyeView: some View {
        switch effectiveState {
        case .dizzy:
            Text("×")
                .font(.system(size: 16, weight: .black))
                .foregroundStyle(.white)
        case .charging:
            Image(systemName: "sparkle")
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(.yellow)
        default:
            Capsule()
                .fill(Color.white)
                .frame(width: 9, height: isBlinking ? 2 : (effectiveState == .listening ? 15 : 13))
        }
    }

    @ViewBuilder
    private var mouthView: some View {
        switch effectiveState {
        case .speaking:
            Capsule()
                .fill(Color.white.opacity(0.95))
                .frame(width: breathe ? 18 : 10, height: breathe ? 9 : 4)
        case .listening:
            Circle()
                .stroke(Color.white, lineWidth: 2)
                .frame(width: 10, height: 10)
        case .thinking, .working:
            Capsule()
                .fill(Color.white.opacity(0.75))
                .frame(width: 12, height: 3)
        case .dizzy:
            Text("~")
                .font(.system(size: 16, weight: .bold))
                .foregroundStyle(.white)
        default:
            // Friendly smile arc
            Circle()
                .trim(from: 0.1, to: 0.4)
                .stroke(Color.white, style: StrokeStyle(lineWidth: 2.5, lineCap: .round))
                .frame(width: 18, height: 18)
                .offset(y: -7)
        }
    }

    @ViewBuilder
    private var accessoryOverlay: some View {
        switch client.accessory {
        case .none:
            EmptyView()
        case .halo:
            Ellipse()
                .stroke(Color.yellow.opacity(0.85), lineWidth: 2)
                .frame(width: 38, height: 10)
        case .antenna:
            VStack(spacing: 0) {
                Circle().fill(Color.yellow).frame(width: 6, height: 6)
                Rectangle().fill(Color.white.opacity(0.8)).frame(width: 2, height: 8)
            }
        case .glasses:
            HStack(spacing: 4) {
                RoundedRectangle(cornerRadius: 3).fill(Color.black.opacity(0.75)).frame(width: 20, height: 11)
                RoundedRectangle(cornerRadius: 3).fill(Color.black.opacity(0.75)).frame(width: 20, height: 11)
            }
            .offset(y: 36)
        }
    }
}
