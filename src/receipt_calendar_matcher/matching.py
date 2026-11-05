from __future__ import annotations

import re
from datetime import datetime

from .models import CalendarEvent, MatchResult, ReceiptFields


def match_event(receipt: ReceiptFields, events: list[CalendarEvent], matching_config: dict) -> MatchResult:
    if not receipt.receipt_date:
        return MatchResult(event=None, score=0, reasons=["receipt date missing"])

    best = MatchResult(event=None, score=0, reasons=[])
    for event in events:
        if _is_excluded_event(event, matching_config):
            continue

        score = 0
        reasons: list[str] = []

        if event.start.date() == receipt.receipt_date:
            score += int(matching_config["same_day_score"])
            reasons.append("same day")

        if receipt.receipt_time:
            receipt_dt = datetime.combine(receipt.receipt_date, receipt.receipt_time, tzinfo=event.start.tzinfo)
            delta_hours = min(abs((event.start - receipt_dt).total_seconds()), abs((event.end - receipt_dt).total_seconds())) / 3600
            if delta_hours <= float(matching_config["time_window_hours"]):
                score += int(matching_config["time_match_score"])
                reasons.append(f"time within {delta_hours:.1f}h")

        haystack = " ".join([event.title, event.location, event.notes]).lower()
        merchant = (receipt.merchant or "").lower()
        merchant_tokens = _tokens(merchant)
        if merchant_tokens and any(token in haystack for token in merchant_tokens):
            score += int(matching_config["merchant_hint_score"])
            reasons.append("merchant hint")

        receipt_tokens = set(merchant_tokens)
        event_tokens = set(_tokens(haystack))
        if receipt_tokens and event_tokens and receipt_tokens.intersection(event_tokens):
            score += int(matching_config["keyword_score"])
            reasons.append("keyword overlap")

        if score > best.score:
            best = MatchResult(event=event, score=score, reasons=reasons)

    return best


def _is_excluded_event(event: CalendarEvent, matching_config: dict) -> bool:
    exact_titles = matching_config.get("excluded_event_exact_titles", [])
    title = event.title.strip().casefold()
    if any(title == str(exact_title).strip().casefold() for exact_title in exact_titles):
        return True

    keywords = matching_config.get("excluded_event_keywords", [])
    if not keywords:
        return False
    haystack = " ".join([event.title, event.location, event.notes]).casefold()
    return any(str(keyword).casefold() in haystack for keyword in keywords)


def _tokens(value: str) -> list[str]:
    return [token for token in re.split(r"[^a-z0-9가-힣]+", value.lower()) if len(token) >= 3]
