import SwiftUI

@main
struct WatchMuseApp: App {
    @StateObject private var client = MuseClient()
    @StateObject private var motion = MotionAndBatteryMonitor()

    var body: some Scene {
        WindowGroup {
            TabView {
                AvatarFaceView(client: client, motion: motion)
                ApprovalsView(client: client)
                TasksAndMemoryView(client: client)
                SettingsView(client: client)
            }
            .tabViewStyle(.page)
            .onAppear {
                motion.start()
                client.connectWebSocket()
                Task { await client.refreshAll() }
            }
        }
    }
}
