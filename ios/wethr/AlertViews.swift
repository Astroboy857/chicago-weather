import SwiftUI

struct AlertsSection: View {
    @Environment(WeatherStore.self) private var store
    let airport: Airport
    let now: Date

    var body: some View {
        let alerts = store.activeAlerts(for: airport, now: now)
        Section("National Weather Service alerts") {
            ForEach(alerts) { alert in
                NavigationLink { AlertDetailView(alert: alert) } label: {
                    Label {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(verbatim: alert.event).font(.headline)
                            if let headline = alert.headline {
                                Text(verbatim: headline).font(.subheadline).foregroundStyle(.secondary)
                            }
                        }
                    } icon: {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.red)
                    }
                }
            }
            switch store.alertStatus(for: airport) {
            case .failed:
                // Never let a failed check look like "no alerts".
                VStack(alignment: .leading, spacing: 4) {
                    Label("Couldn't check for alerts", systemImage: "exclamationmark.icloud")
                    Link("Check weather.gov", destination: URL(string: "https://www.weather.gov/lot/")!).font(.subheadline)
                }
            case .checking:
                Text("Checking for alerts").foregroundStyle(.secondary)
            case .checked:
                if alerts.isEmpty { Text("No active alerts for \(airport.name)").foregroundStyle(.secondary) }
            }
        }
    }
}

/// The full official text, exactly as issued.
struct AlertDetailView: View {
    let alert: WeatherAlert

    var body: some View {
        List {
            Section {
                Text(verbatim: alert.event).font(.title2.bold())
                if let headline = alert.headline { Text(verbatim: headline) }
            }
            Section("Description") { Text(verbatim: alert.description) }
            if let instruction = alert.instruction { Section("Instructions") { Text(verbatim: instruction) } }
            Section {
                Link("Open weather.gov", destination: URL(string: "https://www.weather.gov/lot/")!)
            } footer: {
                Text("Issued by \(alert.senderName). Shown exactly as received.")
            }
        }
        .textSelection(.enabled)
        .navigationTitle("Alert")
        .navigationBarTitleDisplayMode(.inline)
    }
}
