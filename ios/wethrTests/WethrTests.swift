import Foundation
import Testing
@testable import wethr

private final class Here {}

private func fixture(_ name: String) throws -> Data {
    let url = try #require(Bundle(for: Here.self).url(forResource: name, withExtension: "json"))
    return try Data(contentsOf: url)
}

@Test func readsTheRealPublishedFile() throws {
    let feed = try Feed.decode(fixture("latest"))
    #expect(Set(feed.stations.keys) == ["ORD", "MDW"])
    let hours = feed.hoursAhead(for: .ord, now: feed.updatedAt)
    #expect(!hours.isEmpty)
    #expect(hours.allSatisfy { $0.isBackup || ($0.low! <= $0.temp && $0.temp <= $0.high!) })
    #expect(feed.scoreboard.last7Days.methods["average_fixed"] != nil)
}

@Test func pastHoursAreNotShownAsForecast() throws {
    let feed = try Feed.decode(fixture("latest"))
    #expect(feed.hoursAhead(for: .ord, now: feed.updatedAt + 48 * 3600).isEmpty)
}

@Test func forecastGoesStaleAfterSixHours() throws {
    let feed = try Feed.decode(fixture("latest"))
    #expect(!feed.isStale(now: feed.updatedAt + 5 * 3600))
    #expect(feed.isStale(now: feed.updatedAt + 7 * 3600))
}

@Test func alertTextIsNotChanged() throws {
    let data = try fixture("alerts")
    let json = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
    let features = try #require(json["features"] as? [[String: Any]])
    let alerts = try WeatherAlert.decode(data)
    #expect(alerts.count == features.count && !alerts.isEmpty)
    for (alert, feature) in zip(alerts, features) {
        let official = try #require(feature["properties"] as? [String: Any])
        #expect(alert.event == official["event"] as? String)
        #expect(alert.headline == official["headline"] as? String)
        #expect(alert.description == official["description"] as? String)
        #expect(alert.instruction == official["instruction"] as? String)
    }
}

@Test func celsiusReadingsBecomeFahrenheitAndBlanksStayBlank() throws {
    func report(_ value: String) throws -> AirportReport? {
        try WeatherService.decodeReport(Data(#"{"properties":{"timestamp":"2026-12-29T22:00:00+00:00","temperature":{"unitCode":"wmoUnit:degC","value":\#(value)}}}"#.utf8))
    }
    #expect(try report("10")?.temp == 50)
    #expect(try report("null") == nil)
}

@Test func newestReadingWins() {
    let old = AirportReport(temp: 30, reportedAt: .init(timeIntervalSince1970: 0))
    let new = AirportReport(temp: 40, reportedAt: .init(timeIntervalSince1970: 60))
    #expect(AirportReport.newest(new, nil, old) == new)
}

@Test func timesAndDaysAreChicago() throws {
    let autumnChange = try Date("2025-11-02T07:00:00Z", strategy: .iso8601)
    #expect(autumnChange.hourLabel.hasPrefix("1"))
    #expect(Scoreboard.Day(date: "2026-12-29", hours: 1, ours: 1, beatenBy: []).label.contains("29"))
}
