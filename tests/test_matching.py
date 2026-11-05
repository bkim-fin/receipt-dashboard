from datetime import date, datetime, time, timezone

from receipt_calendar_matcher.matching import match_event
from receipt_calendar_matcher.models import CalendarEvent, ReceiptFields


CONFIG = {
    "same_day_score": 40,
    "time_window_hours": 2,
    "time_match_score": 30,
    "keyword_score": 15,
    "merchant_hint_score": 15,
    "ready_threshold": 80,
    "review_threshold": 50,
}


def test_match_same_day_time_and_merchant():
    receipt = ReceiptFields(
        receipt_date=date(2026, 6, 14),
        receipt_time=time(13, 30),
        merchant="Pret",
        amount=12.30,
        currency="USD",
    )
    event = CalendarEvent(
        id="event-1",
        title="Client lunch at Pret",
        location="London",
        notes="",
        start=datetime(2026, 6, 14, 13, 0, tzinfo=timezone.utc),
        end=datetime(2026, 6, 14, 14, 0, tzinfo=timezone.utc),
        calendar="Work",
    )

    result = match_event(receipt, [event], CONFIG)

    assert result.event == event
    assert result.score >= 70


def test_excludes_personal_events():
    receipt = ReceiptFields(
        receipt_date=date(2026, 6, 14),
        receipt_time=time(9, 30),
        merchant="Coffee",
        amount=5.0,
        currency="GBP",
    )
    personal_event = CalendarEvent(
        id="event-1",
        title="요가",
        location="",
        notes="",
        start=datetime(2026, 6, 14, 9, 0, tzinfo=timezone.utc),
        end=datetime(2026, 6, 14, 10, 0, tzinfo=timezone.utc),
        calendar="Personal",
    )
    config = {**CONFIG, "excluded_event_keywords": ["요가"]}

    result = match_event(receipt, [personal_event], config)

    assert result.event is None
    assert result.score == 0


def test_keeps_in_person_business_discussions_and_meetings():
    receipt = ReceiptFields(
        receipt_date=date(2026, 6, 23),
        receipt_time=time(12, 30),
        merchant="Restaurant",
        amount=30.0,
        currency="GBP",
    )
    events = [
        CalendarEvent(
            id="event-1",
            title="SRP Discussion",
            location="City",
            notes="",
            start=datetime(2026, 6, 23, 12, 0, tzinfo=timezone.utc),
            end=datetime(2026, 6, 23, 13, 0, tzinfo=timezone.utc),
            calendar="Work",
        ),
        CalendarEvent(
            id="event-2",
            title="정설희 부장님 커피챗",
            location="Cafe",
            notes="",
            start=datetime(2026, 6, 23, 15, 0, tzinfo=timezone.utc),
            end=datetime(2026, 6, 23, 16, 0, tzinfo=timezone.utc),
            calendar="Work",
        ),
    ]
    config = {
        **CONFIG,
        "excluded_event_keywords": ["broker report call", "webinar", "요가", "피아노"],
    }

    result = match_event(receipt, events, config)

    assert result.event is not None
    assert result.event.title == "SRP Discussion"


def test_excludes_virtual_calls_and_exact_po_only():
    receipt = ReceiptFields(
        receipt_date=date(2026, 6, 25),
        receipt_time=time(10, 0),
        merchant="Cafe",
        amount=8.0,
        currency="GBP",
    )
    events = [
        CalendarEvent(
            id="event-1",
            title="Weekly Call",
            location="",
            notes="",
            start=datetime(2026, 6, 25, 10, 0, tzinfo=timezone.utc),
            end=datetime(2026, 6, 25, 11, 0, tzinfo=timezone.utc),
            calendar="Work",
        ),
        CalendarEvent(
            id="event-2",
            title="PO",
            location="",
            notes="",
            start=datetime(2026, 6, 25, 12, 0, tzinfo=timezone.utc),
            end=datetime(2026, 6, 25, 13, 0, tzinfo=timezone.utc),
            calendar="Personal",
        ),
        CalendarEvent(
            id="event-3",
            title="POC customer lunch",
            location="Restaurant",
            notes="",
            start=datetime(2026, 6, 25, 12, 0, tzinfo=timezone.utc),
            end=datetime(2026, 6, 25, 13, 0, tzinfo=timezone.utc),
            calendar="Work",
        ),
    ]
    config = {
        **CONFIG,
        "excluded_event_keywords": ["weekly call", "whitelabel call"],
        "excluded_event_exact_titles": ["PO"],
    }

    result = match_event(receipt, events, config)

    assert result.event is not None
    assert result.event.title == "POC customer lunch"


def test_excludes_events_with_teams_location():
    receipt = ReceiptFields(
        receipt_date=date(2026, 6, 29),
        receipt_time=time(9, 30),
        merchant="Uber",
        amount=74100.0,
        currency="KRW",
    )
    teams_event = CalendarEvent(
        id="event-1",
        title="Partner update",
        location="Microsoft Teams Meeting",
        notes="",
        start=datetime(2026, 6, 29, 9, 0, tzinfo=timezone.utc),
        end=datetime(2026, 6, 29, 10, 0, tzinfo=timezone.utc),
        calendar="Work",
    )
    config = {
        **CONFIG,
        "excluded_event_keywords": ["microsoft teams", "teams", "zoom", "google meet", "webex"],
    }

    result = match_event(receipt, [teams_event], config)

    assert result.event is None
    assert result.score == 0
