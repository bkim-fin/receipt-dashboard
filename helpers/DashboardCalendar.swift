import EventKit
import Foundation

// Read-only range query, including all-day travel entries. Never saves an event.
let args = Array(CommandLine.arguments.dropFirst())
let iso = ISO8601DateFormatter()
guard args.count == 2, let start = iso.date(from: args[0]), let end = iso.date(from: args[1]),
      end > start, end.timeIntervalSince(start) <= 190 * 86400 else {
    fputs("Usage: dashboard_calendar <start-ISO> <end-ISO> (max 190 days)\n", stderr); exit(64)
}
let store = EKEventStore()
let semaphore = DispatchSemaphore(value: 0)
var allowed = false
if #available(macOS 14.0, *) {
    store.requestFullAccessToEvents { ok, _ in allowed = ok; semaphore.signal() }
} else {
    store.requestAccess(to: .event) { ok, _ in allowed = ok; semaphore.signal() }
}
guard semaphore.wait(timeout: .now() + 40) == .success, allowed else {
    fputs("Apple Calendar access unavailable. Existing cached events are preserved.\n", stderr); exit(2)
}
let predicate = store.predicateForEvents(withStart: start, end: end, calendars: nil)
let events = store.events(matching: predicate).filter { event in
    event.status != .canceled && !(event.attendees ?? []).contains { $0.isCurrentUser && $0.participantStatus == .declined }
}.sorted { $0.startDate < $1.startDate }.map { event -> [String: Any] in
    ["id": event.eventIdentifier ?? "", "uid": event.calendarItemExternalIdentifier ?? "",
     "title": event.title ?? "", "location": event.location ?? "",
     "start": iso.string(from: event.startDate), "end": iso.string(from: event.endDate),
     "all_day": event.isAllDay, "calendar": event.calendar.title]
}
let data = try JSONSerialization.data(withJSONObject: ["events": events, "fetched_at": iso.string(from: Date()), "source": "Apple Calendar / EventKit"], options: [.sortedKeys])
FileHandle.standardOutput.write(data)
