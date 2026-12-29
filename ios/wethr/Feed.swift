import Foundation

/// The one small file our server publishes (latest.json on the `data` branch).
struct Feed: Codable, Sendable {
    var updatedAt: Date
    var stations: [String: StationFeed]
    var problems: [String]
    var scoreboard: Scoreboard

    enum CodingKeys: String, CodingKey {
        case updatedAt = "updated_at", stations, problems, scoreboard
    }

    static func decode(_ data: Data) throws -> Feed {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode(Feed.self, from: data)
    }

    /// Hours still ahead of us. Past hours are history, not a forecast.
    func hoursAhead(for airport: Airport, now: Date) -> [HourForecast] {
        (stations[airport.rawValue]?.hours ?? []).filter { $0.time > now }
    }

    /// The server normally updates every hour or so.
    func isStale(now: Date) -> Bool { now.timeIntervalSince(updatedAt) > 6 * 3600 }
}

struct StationFeed: Codable, Sendable {
    var current: AirportReport?
    var hours: [HourForecast]
}

struct AirportReport: Codable, Sendable, Equatable {
    var temp: Double
    var reportedAt: Date

    enum CodingKeys: String, CodingKey { case temp, reportedAt = "reported_at" }

    static func newest(_ reports: AirportReport?...) -> AirportReport? {
        reports.compactMap { $0 }.max { $0.reportedAt < $1.reportedAt }
    }
}

struct HourForecast: Codable, Sendable, Identifiable {
    var time: Date
    var temp: Double
    var low: Double?
    var high: Double?
    var method: String
    var missing: [String]

    var id: Date { time }
    /// True when a source was down and we published a simple average instead.
    var isBackup: Bool { method != "ai" }
}

struct Scoreboard: Codable, Sendable {
    var last7Days: Period
    var last30Days: Period
    var days: [Day]

    enum CodingKeys: String, CodingKey {
        case last7Days = "last_7_days", last30Days = "last_30_days", days
    }

    struct Period: Codable, Sendable {
        var hours: Int
        var ours: Double?
        var methods: [String: Comparison]

        /// Closest rival first.
        var ranked: [(name: String, score: Comparison)] {
            methods.map { (Method.name($0.key), $0.value) }
                .sorted { ($0.1.theirs, $0.0) < ($1.1.theirs, $1.0) }
        }
    }

    /// Both errors cover exactly the same hours.
    struct Comparison: Codable, Sendable {
        var theirs: Double
        var ours: Double
        var hours: Int
    }

    struct Day: Codable, Sendable, Identifiable {
        var date: String
        var hours: Int
        var ours: Double?
        var beatenBy: [String]

        enum CodingKeys: String, CodingKey { case date, hours, ours, beatenBy = "beaten_by" }

        var id: String { date }
        var label: String {
            guard let day = try? Date(date, strategy: .iso8601.year().month().day()) else { return date }
            var style = Date.FormatStyle.dateTime.weekday(.abbreviated).month(.abbreviated).day()
            style.timeZone = .gmt  // the date is already a Chicago calendar day
            return day.formatted(style)
        }
    }
}

enum Method {
    static func name(_ key: String) -> String {
        switch key {
        case "average_fixed": "Corrected average"
        case "nbm_latest": "NBM, newest run"
        case "ecmwf": "ECMWF (Europe)"
        case "gem": "GEM (Canada)"
        case "gfs": "GFS (US)"
        case "hrrr": "HRRR (US)"
        case "icon": "ICON (Germany)"
        case "nbm": "NBM (US blend)"
        default: key.uppercased()
        }
    }
}

enum Airport: String, CaseIterable, Identifiable, Sendable {
    case ord = "ORD", mdw = "MDW"

    var id: String { rawValue }
    var name: String { self == .ord ? "O'Hare" : "Midway" }
    var point: String { self == .ord ? "41.9602,-87.9316" : "41.7860,-87.7524" }
}

extension Date {
    /// Airport hours are always shown in Chicago time, wherever the phone is.
    static let chicago = TimeZone(identifier: "America/Chicago")!

    private func chicago(_ style: Date.FormatStyle) -> String {
        var style = style
        style.timeZone = Self.chicago
        return formatted(style)
    }

    var hourLabel: String { chicago(.dateTime.hour()) }
    var timeLabel: String { chicago(.dateTime.hour().minute()) }
    var dayTimeLabel: String { chicago(.dateTime.weekday(.abbreviated).hour().minute()) }
}

extension Double {
    var degrees: String { "\(Int(rounded()))°" }
}
