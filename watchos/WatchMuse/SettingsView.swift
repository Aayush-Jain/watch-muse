import SwiftUI

struct SettingsView: View {
    @ObservedObject var client: MuseClient
    @State private var connectionResult: String = ""

    var body: some View {
        Form {
            Section("Mac Server") {
                TextField("http://192.168.1.x:8765", text: $client.serverURL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                TextField("API Token (optional)", text: $client.apiToken)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                Button("Connect & Test") {
                    Task {
                        connectionResult = await client.testConnection()
                        client.connectWebSocket()
                        await client.refreshAll()
                    }
                }
                if !connectionResult.isEmpty {
                    Text(connectionResult).font(.caption2).foregroundStyle(.secondary)
                }
            }

            Section("Personalize Muse") {
                TextField("Muse Name", text: $client.museName)
                Picker("Theme", selection: $client.themeRaw) {
                    ForEach(MuseTheme.allCases) { theme in
                        Text(theme.rawValue).tag(theme.rawValue)
                    }
                }
                Picker("Look", selection: $client.accessoryRaw) {
                    ForEach(MuseAccessory.allCases) { acc in
                        Text(acc.rawValue).tag(acc.rawValue)
                    }
                }
                Toggle("Spoken Replies", isOn: $client.voiceEnabled)
            }
        }
    }
}
