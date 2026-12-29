import SwiftUI

@main
struct WethrApp: App {
    @State private var store = WeatherStore()

    var body: some Scene {
        WindowGroup {
            TabView {
                Tab("Forecast", systemImage: "thermometer.medium") { ForecastView() }
                Tab("Scoreboard", systemImage: "list.number") { ScoreboardView() }
            }
            .environment(store)
        }
    }
}
