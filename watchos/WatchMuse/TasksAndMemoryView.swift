import SwiftUI

struct TasksAndMemoryView: View {
    @ObservedObject var client: MuseClient

    var body: some View {
        List {
            Section("Background Tasks") {
                if client.tasks.isEmpty {
                    Text("No active tasks").font(.caption2).foregroundStyle(.secondary)
                } else {
                    ForEach(client.tasks) { task in
                        VStack(alignment: .leading, spacing: 2) {
                            HStack {
                                Text(task.title).font(.caption.bold())
                                Spacer()
                                Text(task.status).font(.caption2).foregroundStyle(task.status == "completed" ? .green : .cyan)
                            }
                            Text(task.result).font(.caption2).foregroundStyle(.secondary).lineLimit(3)
                        }
                    }
                }
            }

            Section("Monitors") {
                if client.monitors.isEmpty {
                    Text("No scheduled monitors").font(.caption2).foregroundStyle(.secondary)
                } else {
                    ForEach(client.monitors) { mon in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(mon.name).font(.caption.bold())
                            Text(mon.scheduleExpr).font(.caption2).foregroundStyle(.secondary)
                        }
                    }
                }
            }

            Section("Goals") {
                if client.goals.isEmpty {
                    Text("No goals yet").font(.caption2).foregroundStyle(.secondary)
                } else {
                    ForEach(client.goals) { goal in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(goal.title).font(.caption.bold())
                            Text(goal.status).font(.caption2).foregroundStyle(.secondary)
                        }
                    }
                }
            }

            Section("Memory") {
                if client.memories.isEmpty {
                    Text("No saved memories").font(.caption2).foregroundStyle(.secondary)
                } else {
                    ForEach(client.memories) { mem in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(mem.category.uppercased()).font(.system(size: 9, weight: .bold)).foregroundStyle(.cyan)
                            Text(mem.content).font(.caption2)
                        }
                        .swipeActions {
                            Button(role: .destructive) {
                                Task { await client.forgetMemory(id: mem.id) }
                            } label: {
                                Label("Forget", systemImage: "trash")
                            }
                        }
                    }
                }
            }
        }
        .onAppear {
            Task { await client.refreshAll() }
        }
    }
}
