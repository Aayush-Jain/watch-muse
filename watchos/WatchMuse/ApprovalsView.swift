import SwiftUI

struct ApprovalsView: View {
    @ObservedObject var client: MuseClient

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                Text("Sentinel & Alerts")
                    .font(.headline)

                if !client.approvals.isEmpty {
                    ForEach(client.approvals) { item in
                        VStack(alignment: .leading, spacing: 6) {
                            Label(item.toolName, systemImage: "shield.lefthalf.filled")
                                .font(.caption2.bold())
                                .foregroundStyle(.yellow)
                            Text(item.summary)
                                .font(.caption)
                            HStack(spacing: 6) {
                                Button("Approve") {
                                    Task { await client.resolveApproval(id: item.id, approved: true) }
                                }
                                .buttonStyle(.borderedProminent)
                                .tint(.green)

                                Button("Deny") {
                                    Task { await client.resolveApproval(id: item.id, approved: false) }
                                }
                                .buttonStyle(.borderedProminent)
                                .tint(.red)
                            }
                        }
                        .padding(8)
                        .background(Color.orange.opacity(0.18))
                        .clipShape(RoundedRectangle(cornerRadius: 12))
                    }
                } else {
                    Text("No pending approvals.")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }

                Divider()

                Text("Proactive Alerts")
                    .font(.caption.bold())
                    .foregroundStyle(.secondary)

                if client.alerts.isEmpty {
                    Text("Background monitors will notify you here.")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(client.alerts) { alert in
                        VStack(alignment: .leading, spacing: 3) {
                            HStack {
                                Text(alert.title)
                                    .font(.caption.bold())
                                Spacer()
                                if !alert.read {
                                    Circle().fill(Color.cyan).frame(width: 6, height: 6)
                                }
                            }
                            Text(alert.body)
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                                .lineLimit(4)
                        }
                        .padding(8)
                        .background(Color.white.opacity(0.08))
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                        .onTapGesture {
                            Task { await client.markAlertRead(id: alert.id) }
                        }
                    }
                }
            }
            .padding(.horizontal, 4)
        }
        .onAppear {
            Task { await client.refreshAll() }
        }
    }
}
