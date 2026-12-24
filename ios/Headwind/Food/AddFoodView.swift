import SwiftUI

/// The ways to add a food besides the lists and the search: a button each at the top of the add screen. For another, add a case
/// here and its screen to AddFoodView.start.
enum AddFoodWay: Identifiable {
    case scan, manual, photo

    var id: Self { self }

    var label: String {
        switch self {
        case .scan: "Scan"
        case .manual: "Manual"
        case .photo: "Photo or description"
        }
    }

    var icon: String {
        switch self {
        case .scan: "barcode.viewfinder"
        case .manual: "square.and.pencil"
        case .photo: "camera"
        }
    }

    var identifier: String {
        switch self {
        case .scan: "add-food-scan"
        case .manual: "add-food-manual"
        case .photo: "add-food-photo"
        }
    }
}

/// A screen pushed on the add screen.
enum AddFoodStep: Hashable {
    /// A food's card, to choose how much; `source` is what the diary keeps as where it came from.
    case serving(Food, source: String)
    case manual(name: String)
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

/// Add a food to a meal: from what's logged often, the Go-Tos, saved meals and My Foods, a search, a barcode, or typed in.
struct AddFoodView: View {
    /// The meal it was opened for. Each food's card can put it in another.
    var meal: Today.Meal
    @Environment(FoodDiary.self) private var diary
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var path: [AddFoodStep] = []
    @State private var tab = AddFoodTab.recent
    @State private var query = ""
    @State private var search = FoodSearch.none
    @State private var scanning = false

    var body: some View {
        NavigationStack(path: $path) {
            List {
                Section {
                    VStack(spacing: 10) {
                        HStack(spacing: 12) { button(.scan); button(.manual) }
                        if session.info?.canEstimateMeal == true { button(.photo) }
                    }
                    .buttonStyle(.bordered)
                    .listRowInsets(EdgeInsets())
                    .listRowBackground(Color.clear)
                }
                if case .none = search {
                    Section {
                        Picker("List", selection: $tab) {
                            ForEach(AddFoodTab.allCases) { Text($0.rawValue).tag($0) }
                        }
                        .pickerStyle(.segmented)
                        .listRowInsets(EdgeInsets())
                        .listRowBackground(Color.clear)
                    }
                    switch tab {
                    case .recent: RecentList(meal: meal, add: add)
                    case .goTos: FoodsList(list: .goTos, title: "Your Go-To foods", source: tab.source, add: add)
                    case .recipes: SavedMealsList(meal: meal) { dismiss() }
                    case .myFoods: FoodsList(list: .myFoods, title: "Foods you've created", source: tab.source, add: add)
                    }
                } else {
                    SearchResults(search: search, add: add) { path.append(.manual(name: query)) }
                }
            }
            .navigationTitle("Add to \(meal.label)")
            .navigationBarTitleDisplayMode(.inline)
            .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search foods")
            .onSubmit(of: .search) { Task { await runSearch() } }
            .onChange(of: query) { if query.isEmpty { search = .none } }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            }
            .navigationDestination(for: AddFoodStep.self) { step in
                switch step {
                case .serving(let food, let source): FoodCardView(food: food, meal: meal.key, use: .add(source: source)) { dismiss() }
                case .manual(let name): ManualFoodView(name: name, meal: meal.key) { dismiss() }
                case .photo: MealPhotoView(meal: meal.key) { dismiss() }
                }
            }
            .sheet(isPresented: $scanning) {
                BarcodeSheet { found in
                    scanning = false
                    path.append(found)
                }
            }
        }
    }

    private func button(_ way: AddFoodWay) -> some View {
        Button { start(way) } label: { Label(way.label, systemImage: way.icon).frame(maxWidth: .infinity) }
            .accessibilityIdentifier(way.identifier)
    }

    private func start(_ way: AddFoodWay) {
        switch way {
        case .scan: scanning = true
        case .manual: path.append(.manual(name: ""))
        case .photo: path.append(.photo)
        }
    }

    /// The + button: logged as it is in the list, with no card.
    private func add(_ food: Food, _ source: String) {
        diary.log(FoodLogBody(.quick(food), date: diary.day, meal: meal.key, source: source))
        dismiss()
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
                ? "Searching needs a connection. Your recent foods, Go-Tos and saved meals can still be logged, and are sent later." : error.localizedDescription)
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
        Section(fallback ? "Nothing logged for \(meal.label) yet: showing your recent foods" : "Recent \(meal.label)") {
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

/// The Go-Tos or My Foods.
private struct FoodsList: View {
    var list: FoodList
    var title: String
    var source: String
    var add: (Food, String) -> Void
    @Environment(FoodDiary.self) private var diary
    @State private var foods: [Food]?
    @State private var error: AppError?

    var body: some View {
        Section(title) {
            ListState(isEmpty: foods?.isEmpty, error: error)
            ForEach(Array((foods ?? []).enumerated()), id: \.offset) { _, food in FoodRow(food: food, source: source, add: add) }
        }
        .task(id: list.name) {
            foods = diary.saved(list) ?? (list == .goTos ? diary.today?.favourites : nil)
            do throws(AppError) {
                foods = try await diary.fetch(list)
                error = nil
            } catch {
                self.error = error
            }
        }
    }
}

private struct SavedMealsList: View {
    var meal: Today.Meal
    var done: () -> Void
    @Environment(FoodDiary.self) private var diary
    @State private var meals: [SavedMeal]?
    @State private var error: AppError?

    var body: some View {
        Section("Saved meals") {
            ListState(isEmpty: meals?.isEmpty, error: error, empty: "No saved meals yet.")
            ForEach(meals ?? []) { SavedMealRow(saved: $0, meal: meal.key, done: done) }
        }
        .task {
            meals = diary.saved(.savedMeals)
            do throws(AppError) {
                meals = try await diary.fetch(.savedMeals)
                error = nil
            } catch {
                self.error = error
            }
        }
    }
}

private struct SavedMealRow: View {
    var saved: SavedMeal
    var done: () -> Void
    @Environment(FoodDiary.self) private var diary
    @State private var scale = 1.0
    @State private var meal: String

    init(saved: SavedMeal, meal: String, done: @escaping () -> Void) {
        self.saved = saved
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
                Button("Log") {
                    diary.log(saved, scale: scale, for: meal)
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
            Text(isEmpty != nil && error.isNetworkError ? "Offline. This list is from last time." : error.localizedDescription)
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
            ForEach(diary.today?.meals ?? []) { Text($0.label).tag($0.key) }
            Text("Uncategorised").tag("uncategorised")
        }
        .pickerStyle(.menu)
    }
}
