import SwiftUI

private struct ExplainedRule: Decodable, Identifiable {
    let id: String
    let title: String
    let description: String
}

struct RulesView: View {
    @State private var rules: [ExplainedRule] = []
    @State private var error = ""
    @State private var loaded = false
    @State private var enabled = false
    var body: some View {
        List {
            if loaded && !enabled { Text("Automatic rules are not enabled on this server.").foregroundStyle(.secondary) }
            ForEach(rules) { rule in
                Section(rule.title) { Text(rule.description) }
            }
            if !error.isEmpty { Text(error).foregroundStyle(.red) }
        }
        .navigationTitle("Rules")
        .phoneMenu()
        .task { await refresh() }
        .refreshable { await refresh() }
    }
    @MainActor private func refresh() async {
        do {
            let result = try await ServerSettings.shared.request("rules")
            rules = try JSONDecoder().decode([ExplainedRule].self, from: JSONSerialization.data(withJSONObject: result["rules"] ?? []))
            enabled = result["enabled"] as? Bool ?? false
            loaded = true
            error = ""
        } catch {
            self.error = "Could not load rules. Check the BeanKit server connection and pull to refresh."
        }
    }
}
