import EventKit
import Foundation

struct CalendarEvent: Encodable {
    let id: String
    let title: String
    let location: String
    let notes: String
    let start: String
    let end: String
    let calendar: String
}

let isoFormatter = ISO8601DateFormatter()
isoFormatter.formatOptions = [.withInternetDateTime]

func requestAccess(store: EKEventStore, completion: @escaping (Bool, Error?) -> Void) {
    if #available(macOS 14.0, *) {
        store.requestFullAccessToEvents(completion: completion)
    } else {
        store.requestAccess(to: .event, completion: completion)
    }
}

func parseDate(_ value: String) -> Date? {
    let formatter = DateFormatter()
    formatter.calendar = Calendar(identifier: .gregorian)
    formatter.locale = Locale(identifier: "en_US_POSIX")
    formatter.timeZone = TimeZone.current
    formatter.dateFormat = "yyyy-MM-dd"
    return formatter.date(from: value)
}

guard CommandLine.arguments.count == 2, let day = parseDate(CommandLine.arguments[1]) else {
    fputs("Usage: calendar_events <yyyy-mm-dd>\n", stderr)
    exit(64)
}

let store = EKEventStore()
let semaphore = DispatchSemaphore(value: 0)
var granted = false
var accessError: Error?

requestAccess(store: store) { ok, error in
    granted = ok
    accessError = error
    semaphore.signal()
}
semaphore.wait()

guard granted else {
    fputs("Calendar access denied: \(String(describing: accessError))\n", stderr)
    exit(2)
}

let calendar = Calendar.current
let start = calendar.startOfDay(for: day)
let end = calendar.date(byAdding: .day, value: 1, to: start)!
let predicate = store.predicateForEvents(withStart: start, end: end, calendars: nil)
let events = store.events(matching: predicate)
    .filter { !$0.isAllDay }
    .sorted { $0.startDate < $1.startDate }
    .map {
        CalendarEvent(
            id: $0.eventIdentifier ?? "",
            title: $0.title ?? "",
            location: $0.location ?? "",
            notes: $0.notes ?? "",
            start: isoFormatter.string(from: $0.startDate),
            end: isoFormatter.string(from: $0.endDate),
            calendar: $0.calendar.title
        )
    }

let data = try JSONEncoder().encode(events)
FileHandle.standardOutput.write(data)
FileHandle.standardOutput.write("\n".data(using: .utf8)!)
