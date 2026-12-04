import SwiftUI
import BeanKitCore

@MainActor final class PhoneNavigation: ObservableObject {
    static let shared = PhoneNavigation()
    @Published var selection = PhonePageSelection()
    @Published var menuID: UUID?
    @Published var pending: PhonePage?
    @Published var visited: Set<PhonePage> = [.messages]
    @Published var resets = Dictionary(uniqueKeysWithValues: PhonePage.allCases.map { ($0, UUID()) })
    @Published var sectionChange = UUID()
    @Published var sheets = Set<UUID>()
    @Published private(set) var edits: [UUID: () -> Void] = [:]
    var onSelect: (() -> Void)?
    var page: PhonePage {
        get { selection.page }
        set { selection.page = newValue; visited.insert(newValue) }
    }
    func request(_ destination: PhonePage) {
        guard destination != page else { menuID = nil; return }
        if !edits.isEmpty { pending = destination }
        else { select(destination) }
    }
    func discard(_ destination: PhonePage) {
        let callbacks = Array(edits.values)
        for discard in callbacks { discard() }
        edits.removeAll(); resets[page] = UUID()
        select(destination)
    }
    private func select(_ destination: PhonePage) {
        pending = nil; menuID = nil
        onSelect?()
        sectionChange = UUID()
        page = destination
    }
    func edit(_ id: UUID, dirty: Bool, discard: @escaping () -> Void) {
        if dirty { edits[id] = discard } else { edits.removeValue(forKey: id) }
    }
    func pairingChanged() {
        menuID = nil; pending = nil; edits.removeAll(); sheets.removeAll()
        resets = Dictionary(uniqueKeysWithValues: PhonePage.allCases.map { ($0, UUID()) })
        sectionChange = UUID()
    }
}

struct UnreadBadge: View {
    let count: Int
    var body: some View {
        if count > 0 {
            Text(count > 99 ? "99+" : String(count))
                .font(.caption2.bold()).monospacedDigit().foregroundStyle(.white)
                .padding(.horizontal, 5).padding(.vertical, 2)
                .background(.red, in: Capsule())
                .accessibilityLabel("\(count) unread messages")
        }
    }
}

private struct PhoneMenu: ViewModifier {
    @ObservedObject private var navigation = PhoneNavigation.shared
    @ObservedObject private var model = PhoneModel.shared
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var id = UUID()
    @AccessibilityFocusState private var menuFocused: Bool
    private var open: Bool { navigation.menuID == id }

    func body(content: Content) -> some View {
        content
            .accessibilityHidden(open)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        navigation.pending = nil
                        navigation.menuID = open ? nil : id
                    } label: {
                        Image(systemName: "line.3.horizontal")
                            .frame(minWidth: 44, minHeight: 44)
                            .overlay(alignment: .topTrailing) { UnreadBadge(count: model.unreadCount).offset(x: 7, y: -2) }
                    }
                    .accessibilityLabel("Menu")
                    .accessibilityValue(model.unreadCount == 0 ? "" : "\(model.unreadCount) unread messages")
                    .accessibilityIdentifier("navigation.menu")
                }
            }
            .overlay {
                if open {
                    GeometryReader { geometry in
                        ZStack(alignment: .leading) {
                            Color.black.opacity(0.35).ignoresSafeArea()
                                .onTapGesture { navigation.menuID = nil }
                                .accessibilityHidden(true)
                            VStack(spacing: 0) {
                                HStack {
                                    Text("BeanKit").font(.headline).accessibilityAddTraits(.isHeader)
                                        .accessibilityFocused($menuFocused)
                                    Spacer()
                                    Button { navigation.menuID = nil } label: {
                                        Image(systemName: "xmark").frame(minWidth: 44, minHeight: 44)
                                    }.accessibilityLabel("Close menu")
                                }.padding(.horizontal)
                                ScrollView {
                                    VStack(spacing: 4) {
                                        ForEach(PhonePage.allCases.filter { $0 != .settings }, id: \.self) { row($0) }
                                    }.padding(.horizontal, 8)
                                }
                                Divider()
                                row(.settings).padding(8)
                            }
                            .frame(width: min(420, geometry.size.width * 0.92), height: geometry.size.height)
                            .background(.regularMaterial)
                            .accessibilityElement(children: .contain)
                            .transition(reduceMotion ? .opacity : .move(edge: .leading))
                            .onAppear { menuFocused = true }
                        }
                        .accessibilityAction(.escape) { navigation.menuID = nil }
                    }
                }
            }
            .animation(reduceMotion ? nil : .easeInOut(duration: 0.2), value: open)
            .confirmationDialog("Discard unsaved changes?", isPresented: Binding(
                get: { open && navigation.pending != nil },
                set: { if !$0 { navigation.pending = nil } }
            ), titleVisibility: .visible, presenting: navigation.pending) { destination in
                Button("Discard Changes", role: .destructive) { navigation.discard(destination) }
                Button("Keep Editing", role: .cancel) { navigation.pending = nil; navigation.menuID = nil }
            }
            .onDisappear { if open { navigation.menuID = nil; navigation.pending = nil } }
    }
    private func row(_ destination: PhonePage) -> some View {
        Button { navigation.request(destination) } label: {
            HStack(spacing: 12) {
                Image(systemName: destination.symbol).frame(width: 24)
                Text(destination.title).multilineTextAlignment(.leading)
                Spacer(minLength: 8)
                if destination == .messages { UnreadBadge(count: model.unreadCount) }
                if navigation.page == destination { Image(systemName: "checkmark").accessibilityHidden(true) }
            }
            .padding(12).frame(minHeight: 48)
            .background(navigation.page == destination ? Color.mint.opacity(0.15) : Color.clear, in: RoundedRectangle(cornerRadius: 10))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(navigation.page == destination ? .isSelected : [])
        .accessibilityIdentifier("navigation.\(destination.rawValue)")
    }
}

private struct PhoneUnsavedChanges: ViewModifier {
    let dirty: Bool
    let discard: () -> Void
    @State private var id = UUID()
    func body(content: Content) -> some View {
        content
            .onAppear { PhoneNavigation.shared.edit(id, dirty: dirty, discard: discard) }
            .onChange(of: dirty) { _, value in PhoneNavigation.shared.edit(id, dirty: value, discard: discard) }
            .onDisappear { PhoneNavigation.shared.edit(id, dirty: false, discard: discard) }
    }
}

private struct PhoneSheet: ViewModifier {
    @ObservedObject private var navigation = PhoneNavigation.shared
    @Environment(\.dismiss) private var dismiss
    @State private var id = UUID()
    func body(content: Content) -> some View {
        content
            .onAppear { navigation.sheets.insert(id) }
            .onDisappear { navigation.sheets.remove(id) }
            .onChange(of: navigation.sectionChange) { _, _ in dismiss() }
    }
}

extension View {
    func phoneMenu() -> some View { modifier(PhoneMenu()) }
    func phoneSheet() -> some View { modifier(PhoneSheet()) }
    func phoneUnsavedChanges(_ dirty: Bool, discard: @escaping () -> Void) -> some View {
        modifier(PhoneUnsavedChanges(dirty: dirty, discard: discard))
    }
}
