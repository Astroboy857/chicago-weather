import SwiftUI

struct ScoreboardView: View {
    @Environment(WeatherStore.self) private var store
    @AppStorage("airport") private var airport = Airport.ord
    @State private var days = 7

    var body: some View {
        NavigationStack {
            List {
                if let board = store.feed?.scoreboard {
                    content(board, days == 7 ? board.last7Days : board.last30Days)
                } else {
                    ContentUnavailableView("No scores yet", systemImage: "list.number",
                                           description: Text("Pull down to try again."))
                }
            }
            .navigationTitle("Scoreboard")
            .refreshable { await store.refresh(airport) }
        }
    }

    @ViewBuilder
    private func content(_ board: Scoreboard, _ period: Scoreboard.Period) -> some View {
        Section {
            Picker("Period", selection: $days) {
                Text("7 days").tag(7)
                Text("30 days").tag(30)
            }
            .pickerStyle(.segmented)
            .listRowBackground(Color.clear)
            .listRowInsets(EdgeInsets())
        }
        .listSectionSpacing(.compact)

        if let ours = period.ours {
            Section {
                LabeledContent {
                    Text(ours.error).font(.title2.bold()).monospacedDigit().foregroundStyle(.primary)
                } label: {
                    Text("wethr's average miss")
                    Text("\(period.hours) scored hours, both airports")
                }
                if period.hours < 336 {
                    Label("Too few hours to draw conclusions yet", systemImage: "hourglass")
                        .font(.subheadline).foregroundStyle(.secondary)
                }
            }
            Section {
                ForEach(period.ranked, id: \.name) { ComparisonRow(name: $0.name, score: $0.score) }
            } header: {
                Text("Average miss by model")
            } footer: {
                Text("How far off each forecast was, on average. Lower is better. Except for “NBM, newest run”, models are scored on runs at least 24 hours old, the same ones wethr uses. Corrected average is all six models with their recent bias removed.")
            }

            let recent = Array(board.days.suffix(days).reversed())
            let lost = recent.filter { !$0.beatenBy.isEmpty }.count
            Section {
                ForEach(recent) { DayRow(day: $0) }
            } header: {
                Text("Day by day")
            } footer: {
                Text("At least one model beat us on \(lost) of \(recent.count) \(recent.count == 1 ? "day" : "days").")
            }
        } else {
            ContentUnavailableView("No scores yet", systemImage: "hourglass",
                                   description: Text("Forecasts are scored once the actual temperatures are in."))
        }
    }
}

private struct ComparisonRow: View {
    let name: String
    let score: Scoreboard.Comparison

    private var gap: Double { score.theirs - score.ours }
    private var verdict: String {
        abs(gap) < 0.005 ? "Tied" : gap > 0 ? "We were \(gap.error) closer" : "They were \((-gap).error) closer"
    }

    var body: some View {
        LabeledContent {
            Text(score.theirs.error).monospacedDigit().foregroundStyle(.primary)
        } label: {
            Text(name)
            Text("\(Image(systemName: abs(gap) < 0.005 ? "equal" : gap > 0 ? "checkmark" : "xmark")) \(verdict)")
                .foregroundStyle(gap < -0.005 ? Color.red : Color.secondary)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(name), average miss \(score.theirs.formatted(.number.precision(.fractionLength(2)))) degrees. \(verdict)")
    }
}

private struct DayRow: View {
    let day: Scoreboard.Day

    var body: some View {
        LabeledContent {
            Text(day.ours?.error ?? "--").monospacedDigit().foregroundStyle(.primary)
        } label: {
            Text(day.label)
            if day.beatenBy.isEmpty {
                Text("\(Image(systemName: "checkmark")) Beat every model")
                    .foregroundStyle(Color.secondary)
            } else {
                Text("\(Image(systemName: "xmark")) Lost to \(day.beatenBy.map { $0.uppercased() }.formatted(.list(type: .and)))")
                    .foregroundStyle(.red)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(day.label), average miss \(day.ours?.formatted(.number.precision(.fractionLength(2))) ?? "unknown") degrees. "
            + (day.beatenBy.isEmpty ? "Beat every model" : "Lost to \(day.beatenBy.map(Method.name).formatted(.list(type: .and)))"))
    }
}

private extension Double {
    var error: String { formatted(.number.precision(.fractionLength(2))) + "°" }
}
