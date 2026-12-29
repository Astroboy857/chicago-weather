import SwiftUI

struct AboutView: View {
    var body: some View {
        List {
            Section("How it works") {
                Text("wethr combines six weather models, learns from their recent mistakes, and predicts the temperature about 15 hours ahead at O'Hare and Midway. Each forecast is saved before the outcome is known and is never edited.")
            }
            Section("Data sources") {
                Link("Weather data by Open-Meteo.com", destination: URL(string: "https://open-meteo.com/")!)
                Link("CC BY 4.0 licence (we combine and correct the data)",
                     destination: URL(string: "https://creativecommons.org/licenses/by/4.0/")!)
                Link("Iowa Environmental Mesonet: airport reports", destination: URL(string: "https://mesonet.agron.iastate.edu/")!)
                Link("National Weather Service: alerts and current temperature", destination: URL(string: "https://www.weather.gov/")!)
            }
            Section {
                Text("The models come from NOAA, ECMWF, the German Weather Service (DWD) and the Canadian Weather Service.")
                Link("Code and saved forecasts", destination: URL(string: "https://github.com/Astroboy857/chicago-weather")!)
            } footer: {
                Text("wethr is not affiliated with the National Weather Service. For safety decisions, follow official alerts and local authorities.")
            }
        }
        .navigationTitle("About")
        .navigationBarTitleDisplayMode(.inline)
    }
}
