import CoreMotion
import Foundation
import WatchKit

@MainActor
final class MotionAndBatteryMonitor: ObservableObject {
    @Published var isCharging: Bool = false
    @Published var isDizzy: Bool = false
    @Published var tiltX: Double = 0
    @Published var tiltY: Double = 0

    private let motionManager = CMMotionManager()
    private var batteryTimer: Timer?
    private var lastShakeTime: Date = .distantPast

    func start() {
        WKInterfaceDevice.current().isBatteryMonitoringEnabled = true
        updateBattery()
        batteryTimer?.invalidate()
        batteryTimer = Timer.scheduledTimer(withTimeInterval: 5.0, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.updateBattery() }
        }

        guard motionManager.isAccelerometerAvailable else { return }
        motionManager.accelerometerUpdateInterval = 0.12
        motionManager.startAccelerometerUpdates(to: .main) { [weak self] data, _ in
            guard let self, let acc = data?.acceleration else { return }
            Task { @MainActor in
                self.tiltX = max(-1, min(1, acc.x))
                self.tiltY = max(-1, min(1, acc.y))

                let magnitude = sqrt(acc.x * acc.x + acc.y * acc.y + acc.z * acc.z)
                // Detect flip or vigorous shake (Muse Charm tumble reaction!)
                if magnitude > 2.25 && Date().timeIntervalSince(self.lastShakeTime) > 3.5 {
                    self.lastShakeTime = Date()
                    self.triggerDizzyReaction()
                }
            }
        }
    }

    func stop() {
        motionManager.stopAccelerometerUpdates()
        batteryTimer?.invalidate()
        batteryTimer = nil
    }

    private func updateBattery() {
        let state = WKInterfaceDevice.current().batteryState
        let nowCharging = (state == .charging || state == .full)
        if nowCharging && !isCharging {
            WKInterfaceDevice.current().play(.success)
        }
        isCharging = nowCharging
    }

    private func triggerDizzyReaction() {
        isDizzy = true
        WKInterfaceDevice.current().play(.directionUp)
        Task {
            try? await Task.sleep(nanoseconds: 2_600_000_000)
            self.isDizzy = false
        }
    }
}
