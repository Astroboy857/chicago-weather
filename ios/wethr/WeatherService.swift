import Foundation

/// An official National Weather Service alert. Every string is shown exactly as
/// received: never edit, shorten or reword these.
struct WeatherAlert: Decodable, Identifiable, Sendable {
    var id: String
    var event: String
    var headline: String?
    var description: String
    var instruction: String?
    var senderName: String
    var expires: Date
    var ends: Date?

    func isActive(now: Date) -> Bool { (ends ?? expires) > now }

    static func decode(_ data: Data) throws -> [WeatherAlert] {
        struct Collection: Decodable { var features: [Feature] }
        struct Feature: Decodable { var properties: WeatherAlert }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode(Collection.self, from: data).features.map(\.properties)
    }
}

enum WeatherService {
    private static let feedURL = "https://raw.githubusercontent.com/Astroboy857/chicago-weather/data/latest.json"

    static func feed() async throws -> Data { try await get(override("WETHR_FEED") ?? feedURL) }

    static func alerts(for airport: Airport) async throws -> [WeatherAlert] {
        let url = "https://api.weather.gov/alerts/active?status=actual&point=\(airport.point)"
        return try WeatherAlert.decode(await get(override("WETHR_ALERTS") ?? url))
    }

    /// The newest airport reading. The NWS sends Celsius, or nothing if a check failed.
    static func currentReport(for airport: Airport) async throws -> AirportReport? {
        try decodeReport(await get("https://api.weather.gov/stations/K\(airport.rawValue)/observations/latest"))
    }

    static func decodeReport(_ data: Data) throws -> AirportReport? {
        struct Observation: Decodable {
            struct Properties: Decodable { var timestamp: Date; var temperature: Reading }
            struct Reading: Decodable { var unitCode: String; var value: Double? }
            var properties: Properties
        }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        let latest = try decoder.decode(Observation.self, from: data).properties
        guard latest.temperature.unitCode == "wmoUnit:degC", let celsius = latest.temperature.value else { return nil }
        return AirportReport(temp: celsius * 9 / 5 + 32, reportedAt: latest.timestamp)
    }

    private static func get(_ address: String) async throws -> Data {
        guard let url = URL(string: address) else { throw URLError(.badURL) }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
        request.setValue("wethr iOS app", forHTTPHeaderField: "User-Agent")  // the NWS requires one
        let (data, response) = try await URLSession.shared.data(for: request)
        if let http = response as? HTTPURLResponse, http.statusCode != 200 { throw URLError(.badServerResponse) }
        return data
    }

    /// Debug builds can load a saved file instead, to check rare states like offline.
    private static func override(_ name: String) -> String? {
        #if DEBUG
        ProcessInfo.processInfo.environment[name]
        #else
        nil
        #endif
    }
}
