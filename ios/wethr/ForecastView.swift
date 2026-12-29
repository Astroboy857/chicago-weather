import SwiftUI

struct ForecastView: View {
    @Environment(WeatherStore.self) private var store
    @Environment(\.scenePhase) private var scenePhase
    @AppStorage("airport") private var airport = Airport.ord

    var body: some View {
        NavigationStack {
            // Redraw each minute so passed hours drop off and ages stay right.
            TimelineView(.everyMinute) { timeline in
                list(now: timeline.date)
            }
            .navigationTitle("wethr")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                NavigationLink { AboutView() } label: { Label("About", systemImage: "info.circle") }
            }
        }
        .task(id: Refresh(airport: airport, active: scenePhase == .active)) {
            guard scenePhase == .active else { return }
            while !Task.isCancelled {
                await store.refresh(airport)
                try? await Task.sleep(for: .seconds(300))
            }
        }
    }

    private struct Refresh: Equatable { var airport: Airport; var active: Bool }

    private func list(now: Date) -> some View {
        let hours = store.feed?.hoursAhead(for: airport, now: now) ?? []
        return List {
            Section {
                Picker("Airport", selection: $airport) {
                    ForEach(Airport.allCases) { Text("\($0.name) (\($0.rawValue))").tag($0) }
                }
                .pickerStyle(.segmented)
                CurrentView(airport: airport, report: store.current(for: airport), now: now)
            }
            .listRowSeparator(.hidden)
            .listRowBackground(Color.clear)
            .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 0))

            StatusSection(now: now)
            AlertsSection(airport: airport, now: now)

            if !hours.isEmpty {
                HoursSection(hours: hours)
            } else if store.feed != nil {
                ContentUnavailableView("No forecast right now", systemImage: "clock.badge.exclamationmark",
                                       description: Text("The last forecast we have has run out. Pull down to try again."))
            } else if store.feedFailed {
                ContentUnavailableView("Couldn't load the forecast", systemImage: "wifi.slash",
                                       description: Text("Check your connection, then pull down to try again."))
            } else {
                ProgressView("Loading forecast").frame(maxWidth: .infinity)
            }
        }
        .contentMargins(.top, 8, for: .scrollContent)
        .refreshable { await store.refresh(airport) }
    }
}

private struct CurrentView: View {
    let airport: Airport
    let report: AirportReport?
    let now: Date
    @ScaledMetric(relativeTo: .largeTitle) private var size = 72

    var body: some View {
        VStack(spacing: 2) {
            Text(report?.temp.degrees ?? "--")
                .font(.system(size: size, weight: .light))
                .monospacedDigit()
                .minimumScaleFactor(0.5)
            Text(caption).font(.subheadline).foregroundStyle(.secondary)
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
        .padding(.vertical, 8)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(report.map { "\(airport.name), \(Int($0.temp.rounded())) degrees. \(caption)" }
            ?? "\(airport.name). \(caption)")
    }

    private var caption: String {
        guard let report else { return "No recent airport report" }
        let old = now.timeIntervalSince(report.reportedAt) > 2 * 3600
        return old ? "Older reading, from \(report.reportedAt.dayTimeLabel)" : "Measured at \(report.reportedAt.timeLabel)"
    }
}

/// Offline and out-of-date messages. Shows nothing when all is well.
private struct StatusSection: View {
    @Environment(WeatherStore.self) private var store
    let now: Date

    var body: some View {
        if let feed = store.feed, store.feedFailed || feed.isStale(now: now) {
            Section {
                Label {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(store.isOffline ? "You're offline" : store.feedFailed ? "Couldn't refresh" : "Forecast may be out of date")
                            .font(.headline)
                        Text("Showing the forecast from \(feed.updatedAt.dayTimeLabel).")
                            .font(.subheadline).foregroundStyle(.secondary)
                    }
                } icon: {
                    Image(systemName: store.isOffline ? "wifi.slash" : "clock.badge.exclamationmark").foregroundStyle(.orange)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }
}

private struct HoursSection: View {
    let hours: [HourForecast]
    @Environment(WeatherStore.self) private var store

    var body: some View {
        let lows = hours.map { $0.low ?? $0.temp }, highs = hours.map { $0.high ?? $0.temp }
        let scale = (lows.min() ?? 0)...max(highs.max() ?? 1, (lows.min() ?? 0) + 1)
        Section {
            ForEach(hours) { HourRow(hour: $0, scale: scale) }
        } header: {
            Text("Next \(hours.count) hours")
        } footer: {
            VStack(alignment: .leading, spacing: 6) {
                Text("The bar is the likely range: about 8 in 10 actual temperatures should fall inside it. Times are Chicago time.")
                if hours.contains(where: \.isBackup) {
                    Text("Backup: a data source was down, so this is a simple average with no likely range.")
                }
                if let updated = store.feed?.updatedAt { Text("Updated \(updated.dayTimeLabel)") }
            }
        }
    }
}

private struct HourRow: View {
    let hour: HourForecast
    let scale: ClosedRange<Double>
    @Environment(\.dynamicTypeSize) private var typeSize
    @ScaledMetric private var timeWidth = 62
    @ScaledMetric private var tempWidth = 42

    var body: some View {
        Group {
            if typeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: 8) {
                    HStack { Text(hour.time.hourLabel); Spacer(); temperature }
                    range
                }
            } else {
                HStack(spacing: 10) {
                    Text(hour.time.hourLabel).frame(width: timeWidth, alignment: .leading)
                    temperature.frame(width: tempWidth, alignment: .trailing)
                    range
                }
            }
        }
        .monospacedDigit()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }

    private var temperature: some View { Text(hour.temp.degrees).fontWeight(.semibold) }

    @ViewBuilder private var range: some View {
        if let low = hour.low, let high = hour.high {
            HStack(spacing: 8) {
                Text(low.degrees).foregroundStyle(.secondary)
                RangeBar(low: low, high: high, value: hour.temp, scale: scale)
                Text(high.degrees).foregroundStyle(.secondary)
            }
            .font(.subheadline)
        } else {
            Label("Backup", systemImage: "exclamationmark.triangle")
                .font(.subheadline).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var spoken: String {
        let start = "\(hour.time.hourLabel), \(Int(hour.temp.rounded())) degrees"
        guard let low = hour.low, let high = hour.high else { return start + ", backup forecast, no likely range" }
        return start + ", likely between \(Int(low.rounded())) and \(Int(high.rounded()))"
    }
}

struct RangeBar: View {
    let low, high, value: Double
    let scale: ClosedRange<Double>

    var body: some View {
        GeometryReader { box in
            let dot = 10.0
            let x = { (t: Double) in
                dot / 2 + (t - scale.lowerBound) / (scale.upperBound - scale.lowerBound) * (box.size.width - dot)
            }
            ZStack(alignment: .leading) {
                Capsule().fill(.quaternary).frame(height: 4)
                Capsule().fill(.tint.opacity(0.45)).frame(width: max(x(high) - x(low), 4), height: 6).offset(x: x(low))
                Circle().fill(.tint).frame(width: dot, height: dot).offset(x: x(value) - dot / 2)
            }
            .frame(maxHeight: .infinity)
        }
        .frame(height: 12)
        .accessibilityHidden(true)
    }
}
