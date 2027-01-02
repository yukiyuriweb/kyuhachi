import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    let library: Library
    let emulator: Emulator
    let saveStates: SaveStateStore
    let settings: AppSettings

    @State private var selection: Game.ID?
    @State private var addingGame = false
    @State private var choosingDisk = false
    // Kept apart from `choosingDisk`: the importer clears its isPresented
    // binding before calling its completion handler.
    @State private var driveForChosenDisk = 0
    @State private var renaming: Game.ID?
    @State private var newName = ""
    @State private var visibleNotice: Emulator.Notice?
    @State private var gameForSettings: Game?
    @State private var showingVolume = false

    private var currentGame: Game? {
        emulator.currentGameID.flatMap(library.game)
    }

    var body: some View {
        NavigationSplitView {
            sidebar
                .navigationSplitViewColumnWidth(min: 200, ideal: 240)
        } detail: {
            detail
        }
        .fileImporter(isPresented: $addingGame, allowedContentTypes: [.data], allowsMultipleSelection: true) { result in
            if case .success(let urls) = result, let game = library.addGame(from: urls) {
                selection = game.id
            }
        }
        .fileImporter(
            isPresented: $choosingDisk,
            allowedContentTypes: [.data]
        ) { result in
            if case .success(let url) = result {
                insertAndRemember(url, into: driveForChosenDisk)
            }
        }
        .sheet(isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })) {
            RenameSheet(name: $newName) {
                if let renaming { library.rename(renaming, to: newName) }
            }
        }
        .sheet(item: $gameForSettings) { game in
            GameSettingsView(game: game, library: library, settings: settings)
        }
    }

    // MARK: Sidebar

    private var sidebar: some View {
        List(selection: $selection) {
            ForEach(library.games) { game in
                GameRow(game: game)
            }
            .onMove { library.move(fromOffsets: $0, toOffset: $1) }
        }
        .contextMenu(forSelectionType: Game.ID.self) { ids in
            if let id = ids.first, let game = library.game(id) {
                Button("Play") { play(game) }
                Button("Rename…") {
                    newName = game.name
                    renaming = id
                }
                restoreMenu(for: game)
                Button("Game Settings…") { gameForSettings = game }
                Button("Show in Finder") {
                    NSWorkspace.shared.activateFileViewerSelecting(game.disks)
                }
                Divider()
                Button("Remove from Library", role: .destructive) {
                    library.remove(ids)
                }
            }
        } primaryAction: { ids in
            if let id = ids.first, let game = library.game(id) {
                play(game)
            }
        }
        .onDeleteCommand {
            if let selection { library.remove([selection]) }
        }
        .overlay {
            if library.games.isEmpty {
                ContentUnavailableView {
                    Label("No Games", systemImage: "square.stack")
                } description: {
                    Text("Add a game's floppy or hard disk images with the + button, or drop them here.")
                }
            }
        }
        .dropDestination(for: URL.self) { urls, _ in
            guard let game = library.addGame(from: urls) else { return false }
            selection = game.id
            return true
        }
        .toolbar {
            ToolbarItem {
                Button("Add Game…", systemImage: "plus") { addingGame = true }
            }
        }
    }

    /// Puts a disk in a drive and keeps it in the running game's list, so the
    /// drive menus offer it next time.
    private func insertAndRemember(_ url: URL, into drive: Int) {
        emulator.insert(url, into: drive)
        if let id = emulator.currentGameID, floppyExtensions.contains(url.pathExtension.lowercased()) {
            library.addDisk(url, to: id)
        }
    }

    private func play(_ game: Game) {
        library.markPlayed(game.id)
        emulator.play(game)
    }

    // MARK: Detail

    @ViewBuilder
    private var detail: some View {
        if let game = currentGame {
            ScreenView(emulator: emulator, mouseCaptured: emulator.mouseCaptured, aspect: settings.aspect,
                       numpadMode: game.numpadMode ?? false)
                .overlay(alignment: .top) {
                    if let visibleNotice {
                        Text(visibleNotice.text)
                            .font(.callout)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 8)
                            .glassEffect()
                            .padding(.top, 12)
                            .transition(.opacity)
                    }
                }
                .onChange(of: emulator.mouseCaptured) { _, captured in
                    if captured {
                        emulator.showNotice(String(localized: "Press ⌘ to release the mouse"))
                    }
                }
                .task(id: emulator.notice) {
                    guard let notice = emulator.notice else { return }
                    withAnimation { visibleNotice = notice }
                    try? await Task.sleep(for: .seconds(2))
                    withAnimation { visibleNotice = nil }
                }
                .navigationTitle(game.name)
                .navigationSubtitle(driveSummary)
                .dropDestination(for: URL.self) { urls, _ in
                    for (drive, url) in urls.prefix(2).enumerated() {
                        insertAndRemember(url, into: drive)
                    }
                    return !urls.isEmpty
                }
                .toolbar {
                    ToolbarItemGroup {
                        driveMenu(0, game: game)
                        driveMenu(1, game: game)
                    }
                    ToolbarItemGroup {
                        Button("Save State", systemImage: "square.and.arrow.down") { saveStates.save(emulator) }
                            .help("Save the game as it is now (⌘S)")
                        restoreMenu(for: game)
                    }
                    ToolbarItemGroup {
                        Button("Volume", systemImage: volumeSymbolName) {
                            showingVolume.toggle()
                        }
                        .help(settings.isMuted ? "Audio muted — click to adjust (⌘⇧M)" : "Adjust volume or mute audio (⌘⇧M)")
                        .popover(isPresented: $showingVolume, arrowEdge: .bottom) {
                            volumePopover
                        }
                        Toggle("Capture Mouse", systemImage: "computermouse", isOn: Binding(
                            get: { emulator.mouseCaptured },
                            set: { emulator.mouseCaptured = $0 }
                        ))
                        .help("Send the mouse to the PC-98 (press ⌘ to release)")
                        Button("Reset", systemImage: "arrow.counterclockwise") { emulator.reset() }
                            .help("Reset the PC-98")
                    }
                }
        } else {
            ContentUnavailableView {
                Label("No Game Running", systemImage: "display")
            } description: {
                Text("Double-click a game in the sidebar to start it.")
            }
        }
    }

    private var volumeSymbolName: String {
        if settings.isMuted || settings.outputVolume <= 0.001 {
            return "speaker.slash.fill"
        }
        if settings.outputVolume < 0.34 {
            return "speaker.wave.1.fill"
        }
        if settings.outputVolume < 0.67 {
            return "speaker.wave.2.fill"
        }
        return "speaker.wave.3.fill"
    }

    private var volumePopover: some View {
        HStack(spacing: 10) {
            Button {
                settings.isMuted.toggle()
            } label: {
                Image(systemName: volumeSymbolName)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(settings.isMuted ? .secondary : .primary)
                    .frame(width: 26, height: 26)
                    .background(
                        Circle().fill(Color.primary.opacity(settings.isMuted ? 0.06 : 0.1))
                    )
            }
            .buttonStyle(.plain)
            .help(settings.isMuted ? "Unmute (⌘⇧M)" : "Mute (⌘⇧M)")
            .accessibilityLabel(settings.isMuted ? "Unmute" : "Mute")

            Slider(
                value: Binding(
                    get: { settings.isMuted ? 0 : settings.outputVolume },
                    set: { value in
                        settings.outputVolume = value
                        if settings.isMuted && value > 0 {
                            settings.isMuted = false
                        }
                    }
                ),
                in: 0...1
            )
            .tint(.white)
            .frame(width: 150)

            Text(settings.isMuted ? "Muted" : "\(Int((settings.outputVolume * 100).rounded()))%")
                .font(.callout.monospacedDigit())
                .foregroundStyle(.secondary)
                .frame(width: 44, alignment: .trailing)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
    }

    private var driveSummary: String {
        var parts = emulator.drives.enumerated()
            .map { "FDD\($0.offset + 1): \($0.element?.lastPathComponent ?? "—")" }
        if let hardDisk = emulator.hardDisk {
            parts.insert("HDD: \(hardDisk.lastPathComponent)", at: 0)
        }
        return parts.joined(separator: "   ")
    }

    /// Saved states of `game`, newest first; choosing one restores it.
    private func restoreMenu(for game: Game) -> some View {
        let states = saveStates.states(for: game.id)
        return Menu {
            ForEach(states) { state in
                Button {
                    library.markPlayed(game.id)
                    saveStates.restore(state, of: game, in: emulator)
                } label: {
                    Label {
                        Text(state.date.formatted(date: .abbreviated, time: .shortened))
                    } icon: {
                        if let thumbnail = state.thumbnail {
                            Image(nsImage: thumbnail)
                        }
                    }
                }
            }
            if !states.isEmpty {
                Divider()
                Menu("Delete") {
                    ForEach(states) { state in
                        Button(state.date.formatted(date: .abbreviated, time: .shortened), role: .destructive) {
                            saveStates.delete(state)
                        }
                    }
                }
            }
            Button("Show Saved States in Finder") { saveStates.showInFinder(for: game.id) }
        } label: {
            Label("Restore", systemImage: "clock.arrow.circlepath")
        }
        .help("Go back to a saved state")
    }

    private func driveMenu(_ drive: Int, game: Game) -> some View {
        Menu {
            ForEach(game.floppies, id: \.self) { disk in
                Toggle(disk.lastPathComponent, isOn: Binding(
                    get: { emulator.drives[drive] == disk },
                    set: { if $0 { emulator.insert(disk, into: drive) } }
                ))
            }
            Divider()
            Button("Other Disk…") {
                driveForChosenDisk = drive
                choosingDisk = true
            }
            Button("New Blank Disk…") { createBlankDisk(in: drive, for: game) }
            Button("Eject") { emulator.eject(drive) }
                .disabled(emulator.drives[drive] == nil)
        } label: {
            Label("FDD\(drive + 1)", systemImage: "opticaldiscdrive")
        }
        .help("Change the disk in floppy drive \(drive + 1)")
    }

    /// Asks where to save a new unformatted 2HD disk (for games that make
    /// their own user disk), adds it to the game and puts it in `drive`.
    private func createBlankDisk(in drive: Int, for game: Game) {
        let panel = NSSavePanel()
        panel.message = String(localized: "Create an unformatted 2HD floppy disk. The game formats it when it asks for a new disk.")
        panel.allowedContentTypes = [UTType(filenameExtension: "d88") ?? .data]
        panel.nameFieldStringValue = "\(game.name) User.d88"
        panel.directoryURL = game.disks.first?.deletingLastPathComponent()
        guard panel.runModal() == .OK, let url = panel.url else { return }
        if emulator.insertBlankDisk(at: url, into: drive) {
            library.addDisk(url, to: game.id)
        } else {
            emulator.showNotice(String(localized: "Could not create the disk"))
        }
    }
}

/// Asks for a game's new name. A sheet rather than an alert, because an
/// alert's text field does not get the focus when it opens.
struct RenameSheet: View {
    @Binding var name: String
    let rename: () -> Void
    @Environment(\.dismiss) private var dismiss
    @FocusState private var nameFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Rename Game")
                .font(.headline)
            TextField("Name", text: $name)
                .focused($nameFocused)
                .frame(width: 280)
            HStack {
                Spacer()
                Button("Cancel", role: .cancel) { dismiss() }
                    .keyboardShortcut(.cancelAction)
                Button("Rename") {
                    rename()
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .defaultFocus($nameFocused, true)
    }
}

struct GameRow: View {
    let game: Game

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline) {
                Text(game.name)
                    .lineLimit(1)
                Spacer()
                if let lastPlayed = game.lastPlayed {
                    Text(shortDate(lastPlayed))
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
            }
            Text(diskSummary)
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
        .padding(.vertical, 2)
    }

    private var diskSummary: String {
        let floppies = game.floppies.count
        switch (game.hardDisk != nil, floppies) {
        case (true, 0): return String(localized: "Hard disk")
        case (true, _): return String(localized: "Hard disk, \(floppies) floppies")
        default: return String(localized: "\(floppies) floppies")
        }
    }
}

/// Like Mail: the time for today, then "Yesterday", the weekday, or the date.
func shortDate(_ date: Date) -> String {
    let calendar = Calendar.current
    if calendar.isDateInToday(date) {
        return date.formatted(date: .omitted, time: .shortened)
    }
    if calendar.isDateInYesterday(date) {
        return String(localized: "Yesterday")
    }
    if let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: date), to: calendar.startOfDay(for: .now)).day, days < 7 {
        return date.formatted(.dateTime.weekday(.wide))
    }
    return date.formatted(date: .numeric, time: .omitted)
}
