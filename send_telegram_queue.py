#!/usr/bin/env python3
"""Deliver at most one queued Telegram signal per workflow run."""
from __future__ import annotations
import json
import os
from datetime import datetime, timezone
from free_market_scan import signal_message, telegram_send

QUEUE_PATH = "data/telegram_queue.json"

def main() -> None:
    os.makedirs("data", exist_ok=True)
    try:
        with open(QUEUE_PATH, "r", encoding="utf-8") as handle:
            queue = json.load(handle)
    except (FileNotFoundError, json.JSONDecodeError):
        queue = {"version": 1, "items": []}
    items = queue.get("items", [])
    if not items:
        with open(QUEUE_PATH, "w", encoding="utf-8") as handle:
            json.dump(queue, handle, ensure_ascii=False, indent=2)
        print("Telegram queue empty; nothing to send.")
        return
    item = items[0]
    signal = item.get("signal", {})
    print("Sending queued signal:", item.get("signal_id", "unknown"))
    if telegram_send(signal_message(signal)):
        items.pop(0)
        queue["last_sent_at"] = datetime.now(timezone.utc).isoformat()
        queue["last_sent_id"] = item.get("signal_id")
        with open(QUEUE_PATH, "w", encoding="utf-8") as handle:
            json.dump(queue, handle, ensure_ascii=False, indent=2)

        # Append a durable delivery receipt; the scanner consumes these receipts
        # and deduplicates them into signal_history.json.
        event_path = "data/sent_signal_events.json"
        try:
            with open(event_path, "r", encoding="utf-8") as handle:
                events = json.load(handle)
            if not isinstance(events, list):
                events = []
        except (FileNotFoundError, json.JSONDecodeError):
            events = []
        signal_id = item.get("signal_id")
        if signal_id and not any(
            f"{event.get('market')}:{event.get('symbol')}:{event.get('signal')}:{event.get('candle_time')}" == signal_id
            for event in events if isinstance(event, dict)
        ):
            events.append(signal)
        with open(event_path, "w", encoding="utf-8") as handle:
            json.dump(events[-2000:], handle, ensure_ascii=False, indent=2)
        print("Delivered one signal; remaining queue:", len(items))
    else:
        raise SystemExit("Telegram delivery failed; queue item retained for retry.")

if __name__ == "__main__":
    main()
