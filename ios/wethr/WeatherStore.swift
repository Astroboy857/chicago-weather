import Foundation
import Observation

@MainActor @Observable
final class WeatherStore {
    private(set) var feed: Feed?
    private(set) var feedFailed = false
    private(set) var isOffline = false
    private var alerts: [Airport: [WeatherAlert]] = [:]
    private var alertsFailed: Set<Airport> = []
    private var reports: [Airport: AirportReport] = [:]

    private let savedFeed: URL

    init(folder: URL = .cachesDirectory) {
        savedFeed = folder.appending(path: "latest.json")
        // Show the last good forecast at once, then refresh.
        if let data = try? Data(contentsOf: savedFeed) { feed = try? Feed.decode(data) }
    }

    enum AlertStatus { case checking, checked, failed }

    func alertStatus(for airport: Airport) -> AlertStatus {
        if alertsFailed.contains(airport) { return .failed }
        return alerts[airport] == nil ? .checking : .checked
    }

    /// After a failed check we keep showing earlier alerts until they end.
    func activeAlerts(for airport: Airport, now: Date) -> [WeatherAlert] {
        (alerts[airport] ?? []).filter { $0.isActive(now: now) }
    }

    func current(for airport: Airport) -> AirportReport? {
        AirportReport.newest(reports[airport], feed?.stations[airport.rawValue]?.current)
    }

    func refresh(_ airport: Airport) async {
        async let feed: Void = refreshFeed()
        async let alerts: Void = refreshAlerts(airport)
        async let report: Void = refreshReport(airport)
        _ = await (feed, alerts, report)
    }

    private func refreshFeed() async {
        do {
            let data = try await WeatherService.feed()
            accept(data: data, feed: try Feed.decode(data))
        } catch where !error.isCancellation {
            feedFailed = true
            isOffline = (error as? URLError)?.code == .notConnectedToInternet
        } catch {}
    }

    private func accept(data: Data, feed new: Feed) {
        feedFailed = false
        isOffline = false
        // A slow server copy can be older than what we already have.
        guard new.updatedAt >= feed?.updatedAt ?? .distantPast else { return }
        feed = new
        try? data.write(to: savedFeed, options: .atomic)
    }

    private func refreshAlerts(_ airport: Airport) async {
        do {
            alerts[airport] = try await WeatherService.alerts(for: airport)
            alertsFailed.remove(airport)
        } catch where !error.isCancellation {
            alertsFailed.insert(airport)
        } catch {}
    }

    private func refreshReport(_ airport: Airport) async {
        if let report = try? await WeatherService.currentReport(for: airport) { reports[airport] = report }
    }
}

private extension Error {
    var isCancellation: Bool { self is CancellationError || (self as? URLError)?.code == .cancelled }
}
