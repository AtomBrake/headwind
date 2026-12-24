import SwiftUI

/// The ways to add a food besides the lists and the search: a button each at the top of the add screen. For another, add a case
/// here and its screen to AddFoodView.start.
enum AddFoodWay: Identifiable {
    case scan, manual, drink, photo

    var id: Self { self }

    var label: String {
        switch self {
        case .scan: "Scan"
        case .manual: "Manual"
        case .drink: "Drink"
        case .photo: "Photo or description"
        }
    }

    var icon: String {
        switch self {
        case .scan: "barcode.viewfinder"
        case .manual: "square.and.pencil"
        case .drink: "wineglass"
        case .photo: "camera"
        }
    }

    var identifier: String {
        switch self {
        case .scan: "add-food-scan"
        case .manual: "add-food-manual"
        case .drink: "add-food-drink"
        case .photo: "add-food-photo"
        }
    }
}

/// A screen pushed on the add screen.
enum AddFoodStep: Hashable {
    /// A food's card, to choose how much; `source` is what the diary keeps as where it came from.
    case serving(Food, source: String)
    case manual(name: String)
    /// Beer, wine or a spirit, for its alcohol units.
    case drink
    /// Photos of a meal, a description, or both, for the AI to estimate.
    case photo
}

/// The add screen's lists, with the Nutrition page's names.
enum AddFoodTab: String, CaseIterable, Identifiable {
    case recent = "Recent", goTos = "Go-Tos", recipes = "Recipes", myFoods = "My Foods"

    var id: Self { self }

    /// The entry's `source`, as the web sends it (nutrition.js, sourceMap).
    var source: String {
        switch self {
        case .recent: "recent"
        case .goTos: "favourite"
        case .recipes: "saved_meal"
        case .myFoods: "custom_food"
        }
    }
}

/// Add a food to a meal: from what's logged often, the Go-Tos, saved meals and My Foods, a search, a barcode, or typed in. With `pick` it finds
/// an ingredient for a meal being built instead, and logs nothing.
struct AddFoodView: View {
    /// The meal it was opened for. Each food's card can put it in another.
    var meal: Today.Meal
    /// The day it was opened for: what's added goes on it even when midnight passes meanwhile.
    var day: String
    var pick: ((FoodLogBody) -> Void)?
    @Environment(FoodDiary.self) private var diary
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var path: [AddFoodStep] = []
    @State private var tab = AddFoodTab.recent
    @State private var query = ""
    @State private var search = FoodSearch.none
    @State private var scanning = false
    @State private var screens = ListScreens()

    var body: some View {
        NavigationStack(path: $path) {
            List {
                Section {
                    VStack(spacing: 10) {
                        HStack(spacing: 12) {
                            button(.scan)
                            button(.manual)
                            if pick == nil, !(diary.shown?.drinks ?? []).isEmpty { button(.drink) }
                        }
                        if pick == nil, session.info?.canEstimateMeal == true { button(.photo) }
                    }
                    .buttonStyle(.bordered)
                    .listRowInsets(EdgeInsets())
                    .listRowBackground(Color.clear)
                }
                if case .none = search {
                    Section {
                        Picker("List", selection: $tab) {
                            ForEach(AddFoodTab.allCases.filter { pick == nil || $0 != .recipes }) { Text($0.rawValue).tag($0) }
                        }
                        .pickerStyle(.segmented)
                        .listRowInsets(EdgeInsets())
                        .listRowBackground(Color.clear)
                    }
                    switch tab {
                    case .recent: RecentList(meal: meal, add: add)
                    case .goTos: FoodsList(screens: screens, list: .goTos, title: "Your Go-To foods", source: tab.source, add: add)
                    case .recipes: SavedMealsList(screens: screens, meal: meal, day: day) { dismiss() }
                    case .myFoods: FoodsList(screens: screens, list: .myFoods, title: "Foods that you made", source: tab.source, add: add)
                    }
                } else {
                    SearchResults(search: search, add: add) { path.append(.manual(name: query)) }
                }
            }
            .navigationTitle(pick == nil ? "Add to \(meal.label)" : "Add Ingredient")
            .navigationBarTitleDisplayMode(.inline)
            .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search foods")
            .onSubmit(of: .search) { Task { await runSearch() } }
            .onChange(of: query) { if query.isEmpty { search = .none } }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            }
            .navigationDestination(for: AddFoodStep.self) { step in
                switch step {
                case .serving(let food, let source):
                    FoodCardView(food: food, meal: meal.key, use: pick == nil ? .add(source: source) : .ingredient(source: source), day: day, add: use) { dismiss() }
                case .manual(let name): ManualFoodView(name: name, meal: meal.key, day: day, isIngredient: pick != nil, add: use) { dismiss() }
                case .drink: DrinkView(presets: diary.shown?.drinks ?? [], kcalPerUnit: diary.shown?.kcalPerUnit, meal: meal.key, day: day) { dismiss() }
                case .photo: MealPhotoView(meal: meal.key, day: day) { dismiss() }
                }
            }
            .sheet(isPresented: $scanning) {
                BarcodeSheet { found in
                    scanning = false
                    path.append(found)
                }
            }
            .modifier(ListScreensShown(screens: screens, meal: meal, day: day))
        }
    }

    private func button(_ way: AddFoodWay) -> some View {
        Button { start(way) } label: { Label(way.label, systemImage: way.icon).lineLimit(1).minimumScaleFactor(0.7).frame(maxWidth: .infinity) }
            .accessibilityIdentifier(way.identifier)
    }

    private func start(_ way: AddFoodWay) {
        switch way {
        case .scan: scanning = true
        case .manual: path.append(.manual(name: ""))
        case .drink: path.append(.drink)
        case .photo: path.append(.photo)
        }
    }

    /// The + button: logged as it is in the list, with no card.
    private func add(_ food: Food, _ source: String) {
        use(FoodLogBody(.quick(food), date: day, meal: meal.key, source: source))
        dismiss()
    }

    private func use(_ body: FoodLogBody) {
        if let pick { pick(body) } else { diary.log(body) }
    }

    private func runSearch() async {
        let text = query.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty else { return }
        search = .searching
        do throws(AppError) {
            let foods = try await diary.search(text)
            if query.trimmingCharacters(in: .whitespaces) == text { search = .found(text, foods) }
        } catch {
            search = .failed(error.isNetworkError
                ? "A search needs a connection. You can still log your recent foods, Go-Tos and saved meals. The app sends them later." : error.localizedDescription)
        }
    }
}

enum FoodSearch {
    case none, searching
    case found(String, [Food])
    case failed(String)
}

private struct SearchResults: View {
    var search: FoodSearch
    var add: (Food, String) -> Void
    var manual: () -> Void

    var body: some View {
        switch search {
        case .none: EmptyView()
        case .searching:
            HStack { ProgressView(); Text("Searching…").foregroundStyle(.secondary) }
        case .found(let text, let foods):
            Section("Results for “\(text)”") {
                if foods.isEmpty {
                    Text("No results with calorie data. Try Manual entry.").foregroundStyle(.secondary)
                    Button("Manual entry", action: manual)
                }
                ForEach(Array(foods.enumerated()), id: \.offset) { _, food in FoodRow(food: food, source: "barcode", add: add) }
            }
        case .failed(let why):
            Text(why).foregroundStyle(.secondary)
            Button("Manual entry", action: manual)
        }
    }
}

/// What's been logged for this meal before, most often and latest first.
private struct RecentList: View {
    var meal: Today.Meal
    var add: (Food, String) -> Void
    @Environment(FoodDiary.self) private var diary
    @State private var foods: [Food]?
    @State private var hasMore = false
    @State private var fallback = false
    @State private var error: AppError?

    var body: some View {
        Section(fallback ? "Nothing logged for \(meal.label) yet. These are your recent foods" : "Recent \(meal.label)") {
            ListState(isEmpty: foods?.isEmpty, error: error)
            ForEach(Array((foods ?? []).enumerated()), id: \.offset) { _, food in FoodRow(food: food, source: AddFoodTab.recent.source, add: add) }
            if hasMore { Button("Load more") { Task { await load(from: foods?.count ?? 0) } } }
        }
        .task { await load(from: 0) }
    }

    private func load(from offset: Int) async {
        let list = FoodList.recent(meal: meal.key, offset: offset)
        if offset == 0, foods == nil, let saved = diary.saved(list, as: RecentFoods.self) { show(saved, from: 0) }
        do throws(AppError) {
            show(try await diary.fetch(list, as: RecentFoods.self), from: offset)
            error = nil
        } catch {
            if foods == nil, let any = diary.today?.recent, !any.isEmpty { show(RecentFoods(items: any, fallback: true), from: 0) }
            self.error = error
        }
    }

    private func show(_ page: RecentFoods, from offset: Int) {
        foods = (foods ?? []).prefix(offset) + page.items
        hasMore = page.hasMore ?? false
        fallback = page.fallback ?? false
    }
}

/// What the Go-Tos, My Foods and saved meals open over the add screen. They're shown from the screen and not from the lists, because SwiftUI gives
/// each row of a list what its Section is given: two rows presenting the same sheet close it, and the add screen with it.
@Observable @MainActor
private final class ListScreens {
    enum Sheet: Identifiable {
        case createFood, editFood(Food), createMeal

        var id: String {
            switch self {
            case .createFood: "create"
            case .editFood(let food): "edit-\(food.id ?? 0)"
            case .createMeal: "meal"
            }
        }
    }

    enum Deleting {
        case food(Food, FoodList), meal(SavedMeal)

        var name: String {
            switch self {
            case .food(let food, _): food.name
            case .meal(let meal): meal.name
            }
        }
    }

    var sheet: Sheet?
    var deleting: Deleting?
    var problem: String?
    /// Goes up when one is made, changed or deleted, for the list to load again.
    var changes = 0

    func delete(_ what: Deleting, from diary: FoodDiary) async {
        do throws(AppError) {
            switch what {
            case .food(let food, let list):
                guard let id = food.id else { return }
                try await diary.deleteFood(id, from: list)
            case .meal(let meal): try await diary.deleteSavedMeal(meal)
            }
            changes += 1
        } catch {
            problem = error.localizedDescription
        }
    }
}

private struct ListScreensShown: ViewModifier {
    @Bindable var screens: ListScreens
    var meal: Today.Meal
    var day: String
    @Environment(FoodDiary.self) private var diary

    func body(content: Content) -> some View {
        content
            .sheet(item: $screens.sheet) { sheet in
                switch sheet {
                case .createFood: MyFoodForm(food: nil) { screens.changes += 1 }
                case .editFood(let food): MyFoodForm(food: food) { screens.changes += 1 }
                case .createMeal: BuildMealView(meal: meal, day: day) { screens.changes += 1 }
                }
            }
            .confirmationDialog("Delete “\(screens.deleting?.name ?? "")”?",
                                isPresented: Binding(get: { screens.deleting != nil }, set: { if !$0 { screens.deleting = nil } }),
                                titleVisibility: .visible, presenting: screens.deleting) { what in
                Button("Delete", role: .destructive) { Task { await screens.delete(what, from: diary) } }
            }
            .alert("Headwind could not delete it", isPresented: Binding(get: { screens.problem != nil }, set: { if !$0 { screens.problem = nil } })) {} message: {
                Text(screens.problem ?? "")
            }
    }
}

/// The Go-Tos or My Foods. A swipe or a long press deletes one, or changes a food of the athlete's own.
private struct FoodsList: View {
    var screens: ListScreens
    var list: FoodList
    var title: String
    var source: String
    var add: (Food, String) -> Void
    @Environment(FoodDiary.self) private var diary
    @Environment(Session.self) private var session
    @State private var foods: [Food]?
    @State private var error: AppError?

    private var canChange: Bool { session.info?.hasWholeDiary == true }

    var body: some View {
        Section(title) {
            if canChange, list == .myFoods {
                Button("Create food", systemImage: "plus") { screens.sheet = .createFood }.accessibilityIdentifier("create-food")
            }
            ListState(isEmpty: foods?.isEmpty, error: error)
            ForEach(Array((foods ?? []).enumerated()), id: \.offset) { _, food in
                FoodRow(food: food, source: source, add: add)
                    .swipeActions(allowsFullSwipe: false) { if canChange { actions(food) } }
                    .contextMenu { if canChange { actions(food) } }
            }
        }
        .task(id: list.name) {
            foods = diary.saved(list) ?? (list == .goTos ? diary.today?.favourites : nil)
            await load()
        }
        .onChange(of: screens.changes) { Task { await load() } }
    }

    @ViewBuilder
    private func actions(_ food: Food) -> some View {
        if food.id != nil {
            Button("Delete", systemImage: "trash") { screens.deleting = .food(food, list) }.tint(.red)
            if list == .myFoods { Button("Edit", systemImage: "pencil") { screens.sheet = .editFood(food) } }
        }
    }

    private func load() async {
        do throws(AppError) {
            foods = try await diary.fetch(list)
            error = nil
        } catch {
            self.error = error
        }
    }
}

private struct SavedMealsList: View {
    var screens: ListScreens
    var meal: Today.Meal
    var day: String
    var done: () -> Void
    @Environment(FoodDiary.self) private var diary
    @Environment(Session.self) private var session
    @State private var meals: [SavedMeal]?
    @State private var error: AppError?

    private var canChange: Bool { session.info?.hasWholeDiary == true }

    var body: some View {
        Section("Saved meals") {
            if canChange { Button("Create meal", systemImage: "plus") { screens.sheet = .createMeal }.accessibilityIdentifier("create-meal") }
            ListState(isEmpty: meals?.isEmpty, error: error, empty: "No saved meals yet.")
            ForEach(meals ?? []) { saved in
                SavedMealRow(saved: saved, meal: meal.key, day: day, delete: canChange ? { screens.deleting = .meal(saved) } : nil, done: done)
            }
        }
        .task {
            meals = diary.saved(.savedMeals)
            await load()
        }
        .onChange(of: screens.changes) { Task { await load() } }
    }

    private func load() async {
        do throws(AppError) {
            meals = try await diary.fetch(.savedMeals)
            error = nil
        } catch {
            self.error = error
        }
    }
}

private struct SavedMealRow: View {
    var saved: SavedMeal
    var day: String
    var delete: (() -> Void)?
    var done: () -> Void
    @Environment(FoodDiary.self) private var diary
    @State private var scale = 1.0
    @State private var meal: String

    init(saved: SavedMeal, meal: String, day: String, delete: (() -> Void)?, done: @escaping () -> Void) {
        self.saved = saved
        self.day = day
        self.delete = delete
        self.done = done
        _meal = State(initialValue: meal)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(saved.name)
            Text("\(Units.whole(saved.totalCal)) kcal · \(saved.items.map(\.foodName).joined(separator: ", "))")
                .font(.caption)
                .foregroundStyle(.secondary)
            Picker("How much", selection: $scale) {
                ForEach(SavedMeal.scales, id: \.self) { Text("\(FoodNumber.text($0))×").tag($0) }
            }
            .pickerStyle(.segmented)
            HStack {
                MealPicker(title: "Add to", meal: $meal)
                Spacer()
                if let delete {
                    Button("Delete", role: .destructive, action: delete)
                        .accessibilityIdentifier("delete-saved-meal")
                        .accessibilityLabel("Delete \(saved.name)")
                }
                Button("Log") {
                    diary.log(saved, scale: scale, for: meal, on: day)
                    done()
                }
                .buttonStyle(.borderedProminent)
                .disabled(saved.items.isEmpty)
                .accessibilityIdentifier("log-saved-meal")
                .accessibilityLabel("Log \(saved.name)")
            }
        }
        .buttonStyle(.borderless)                   // each control its own tap, not the row's
        .padding(.vertical, 4)
    }
}

/// Loading, nothing there, or why it couldn't load, at the top of a list. With a kept list on screen, only that it's a kept one.
private struct ListState: View {
    /// nil until there's something to show.
    var isEmpty: Bool?
    var error: AppError?
    var empty = "Nothing here yet."

    var body: some View {
        if let error {
            Text(isEmpty != nil && error.isNetworkError ? "No connection. This is the last list that the app loaded." : error.localizedDescription)
                .font(.footnote)
                .foregroundStyle(.secondary)
        } else if isEmpty == nil {
            ProgressView()
        } else if isEmpty == true {
            Text(empty).foregroundStyle(.secondary)
        }
    }
}

/// A food in a list: tap it for its card, or + to log it as it is.
private struct FoodRow: View {
    var food: Food
    var source: String
    var add: (Food, String) -> Void

    var body: some View {
        HStack(spacing: 12) {
            NavigationLink(value: AddFoodStep.serving(food, source: source)) {
                HStack(spacing: 12) {
                    FoodThumb(url: food.imageUrl)
                    VStack(alignment: .leading, spacing: 1) {
                        if let brand = food.brand { Text(brand).font(.caption).foregroundStyle(.secondary) }
                        Text(food.name).lineLimit(2)
                        Text(food.meta).font(.caption).foregroundStyle(.secondary).monospacedDigit()
                        if let friend = food.sharedFrom { Label(friend, systemImage: "person.2").font(.caption).foregroundStyle(.secondary) }
                    }
                }
            }
            Button { add(food, source) } label: {
                Image(systemName: "plus.circle.fill").font(.title2)
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Add \(food.name)")
            .accessibilityIdentifier("quick-add")
        }
    }
}

/// A food's picture, which the server fetches and keeps, or a plate.
struct FoodThumb: View {
    var url: String?
    var size: CGFloat = 40

    var body: some View {
        Group {
            if let url {
                AuthedImage(path: "/nutrition/api/image", query: [URLQueryItem(name: "url", value: url)])
            } else {
                Image(systemName: "fork.knife").foregroundStyle(.secondary)
            }
        }
        .frame(width: size, height: size)
        .background(Color(.tertiarySystemFill))
        .clipShape(RoundedRectangle(cornerRadius: size / 5, style: .continuous))
        .accessibilityHidden(true)
    }
}

/// Which meal, from the server's own list, with Uncategorised last as on the web.
struct MealPicker: View {
    var title = "Meal"
    @Binding var meal: String
    @Environment(FoodDiary.self) private var diary

    var body: some View {
        Picker(title, selection: $meal) {
            ForEach(diary.shown?.meals ?? []) { Text($0.label).tag($0.key) }
            Text("Uncategorised").tag("uncategorised")
        }
        .pickerStyle(.menu)
    }
}
