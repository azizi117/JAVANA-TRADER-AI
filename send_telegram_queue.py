#!/usr/bin/env python3
"""Deliver one queued Telegram signal with its real OHLC candlestick chart."""
from __future__ import annotations
import json
import os
import tempfile
import time
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

from free_market_scan import (
    signal_message, telegram_send, fetch_klines,
    fetch_forex_klines, fetch_toobit_klines, TELEGRAM_API,
    TELEGRAM_CHAT_ID, LIVE_ALERTS_ENABLED,
)
from urllib.request import Request, urlopen
import uuid

QUEUE_PATH = "data/telegram_queue.json"


def chart_bars(signal: dict) -> list[dict]:
    market, symbol = signal.get("market", "CRYPTO"), signal["symbol"]
    if market == "FOREX":
        return fetch_forex_klines(symbol, "1h", 120)
    if market.startswith("TOOBIT_"):
        return fetch_toobit_klines(symbol, "1h", 120)
    return fetch_klines(symbol, "1h", 120)


def create_signal_chart(signal: dict, output_path: str) -> None:
    bars = chart_bars(signal)[-80:]
    if len(bars) < 30:
        raise RuntimeError("Not enough real 1H candles to draw signal chart")
    fig, ax = plt.subplots(figsize=(13, 7), dpi=150)
    fig.patch.set_facecolor("#101827")
    ax.set_facecolor("#101827")
    width = 0.62
    for i, bar in enumerate(bars):
        up = bar["close"] >= bar["open"]
        color = "#20c997" if up else "#ff5c70"
        ax.vlines(i, bar["low"], bar["high"], color=color, linewidth=1.0, zorder=2)
        bottom = min(bar["open"], bar["close"])
        height = max(abs(bar["close"] - bar["open"]), abs(bar["close"]) * 0.00002)
        ax.add_patch(Rectangle((i - width / 2, bottom), width, height,
                               facecolor=color, edgecolor=color, linewidth=0.7, zorder=3))
    levels = [
        ("entry", "ورود", "#e7edf5", "--"),
        ("stop_loss", "حد ضرر", "#ff5c70", ":"),
        ("target1", "هدف ۱", "#20c997", ":"),
        ("target2", "هدف ۲", "#4dabf7", ":"),
    ]
    for key, label, color, style in levels:
        value = signal.get(key)
        if value is not None:
            ax.axhline(float(value), color=color, linestyle=style, linewidth=1.35,
                       label=f"{label}: {float(value):.8g}")
    structure = signal.get("market_structure", {})
    for key, label, color in (
        ("support_50", "حمایت ۵۰ کندل", "#f0ad4e"),
        ("resistance_50", "مقاومت ۵۰ کندل", "#b58cff"),
    ):
        value = structure.get(key)
        if value is not None:
            ax.axhline(float(value), color=color, linestyle="-.", linewidth=1.0,
                       alpha=0.85, label=f"{label}: {float(value):.8g}")
    side = "BUY / خرید" if signal.get("signal") == "BUY" else "SELL / فروش"
    ax.set_title(f'JAVANA TRADER AI  |  {signal["symbol"]}  |  1H  |  {side}',
                 color="white", fontsize=16, pad=18, fontweight="bold")
    ax.set_ylabel("قیمت", color="#dbe4f0")
    ax.tick_params(colors="#b8c5d6", labelsize=8)
    ax.grid(True, color="#344155", alpha=0.55, linewidth=0.6)
    for spine in ax.spines.values():
        spine.set_color("#526176")
    ax.legend(loc="upper left", facecolor="#1b2738", edgecolor="#526176",
              labelcolor="white", fontsize=9)
    step = max(1, len(bars) // 8)
    ax.set_xticks(list(range(0, len(bars), step)))
    ax.set_xticklabels(
        [datetime.fromtimestamp(bars[i]["time"] / 1000, timezone.utc).strftime("%m-%d %H:%M")
         for i in range(0, len(bars), step)],
        rotation=25, ha="right"
    )
    fig.tight_layout()
    fig.savefig(output_path, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)


def telegram_send_photo(signal: dict, photo_path: str) -> bool:
    """Try chart delivery first; fall back to a plain text signal if Telegram rejects the photo."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Telegram skipped: TELEGRAM_BOT_TOKEN secret is not configured.")
        return False

    caption = signal_message(signal)
    boundary = "----Javana" + uuid.uuid4().hex
    chunks = []
    for key, value in {
        "chat_id": TELEGRAM_CHAT_ID,
        "caption": caption[:1024],
    }.items():
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode(),
            str(value).encode("utf-8") + b"\r\n",
        ])
    with open(photo_path, "rb") as photo:
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            b'Content-Disposition: form-data; name="photo"; filename="javana-signal.png"\r\n',
            b"Content-Type: image/png\r\n\r\n",
            photo.read(),
            b"\r\n",
        ])
    chunks.append(f"--{boundary}--\r\n".encode())
    request = Request(
        f"{TELEGRAM_API}/bot{token}/sendPhoto",
        data=b"".join(chunks),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )

    photo_error = ""
    try:
        with urlopen(request, timeout=45) as response:
            result = json.loads(response.read().decode("utf-8"))
        if result.get("ok"):
            print("Telegram chart signal sent; message_id=" +
                  str(result.get("result", {}).get("message_id", "")))
            return True
        photo_error = str(result.get("description", "Telegram rejected chart"))
    except Exception as exc:
        # HTTPError carries Telegram's JSON response body; expose the reason, never the bot token.
        try:
            from urllib.error import HTTPError
            if isinstance(exc, HTTPError):
                detail = exc.read().decode("utf-8", errors="replace")
                try:
                    parsed = json.loads(detail)
                    photo_error = str(parsed.get("description", detail))
                except json.JSONDecodeError:
                    photo_error = detail or str(exc)
            else:
                photo_error = str(exc)
        except Exception:
            photo_error = str(exc)
    print("Telegram chart send failed; signal retained for retry (no text-only fallback). Reason: " + photo_error[:500])
    return False


def telegram_send_text(signal: dict) -> bool:
    """Last-resort delivery when chart creation itself fails."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return False
    from urllib.parse import urlencode
    request = Request(
        f"{TELEGRAM_API}/bot{token}/sendMessage",
        data=urlencode({"chat_id": TELEGRAM_CHAT_ID, "text": signal_message(signal)}).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=45) as response:
            result = json.loads(response.read().decode("utf-8"))
        if result.get("ok"):
            print("Telegram text-only recovery sent; message_id=" +
                  str(result.get("result", {}).get("message_id", "")))
            return True
        print("Telegram text-only recovery rejected: " + str(result.get("description", ""))[:500])
    except Exception as exc:
        print("Telegram text-only recovery failed: " + str(exc)[:500])
    return False


def main() -> None:
    os.makedirs("data", exist_ok=True)
    try:
        with open(QUEUE_PATH, "r", encoding="utf-8") as handle:
            queue = json.load(handle)
    except (FileNotFoundError, json.JSONDecodeError):
        queue = {"version": 1, "items": []}
    items = queue.get("items", [])
    if not isinstance(items, list):
        items = []

    # Keep the queue useful: never deliver stale market entries. Archive expired
    # entries instead of deleting them, so the history remains recoverable.
    ttl_seconds = 2 * 60 * 60
    now = datetime.now(timezone.utc)
    fresh_items = []
    expired_items = []
    blocked_sell_items = []
    for item in items:
        # Safety backstop: queued alerts cannot bypass the global validation lock.
        signal = item.get("signal", {}) if isinstance(item, dict) else {}
        if not LIVE_ALERTS_ENABLED:
            item["expired_reason"] = "all_live_alerts_paused_pending_cost_aware_out_of_sample_validation"
            item["expired_at"] = now.isoformat()
            blocked_sell_items.append(item)
            continue
        if isinstance(signal, dict) and signal.get("signal") == "SELL":
            item["expired_reason"] = "sell_side_temporarily_disabled_after_poor_historical_results"
            item["expired_at"] = now.isoformat()
            blocked_sell_items.append(item)
            continue
        try:
            queued_at = datetime.fromisoformat(str(item.get("queued_at", "")).replace("Z", "+00:00"))
            if queued_at.tzinfo is None:
                queued_at = queued_at.replace(tzinfo=timezone.utc)
            age = (now - queued_at).total_seconds()
            (expired_items if age > ttl_seconds else fresh_items).append(item)
        except (TypeError, ValueError, AttributeError):
            # Unknown timestamps are retained for manual/retry safety.
            fresh_items.append(item)

    expired_items.extend(blocked_sell_items)
    if expired_items:
        archive_path = "data/expired_signal_events.json"
        try:
            with open(archive_path, "r", encoding="utf-8") as handle:
                archived = json.load(handle)
            if not isinstance(archived, list):
                archived = []
        except (FileNotFoundError, json.JSONDecodeError):
            archived = []
        for item in expired_items:
            if not item.get("expired_reason"):
                item["expired_reason"] = "queue_age_over_2_hours"
            if not item.get("expired_at"):
                item["expired_at"] = now.isoformat()
        archived.extend(expired_items)
        with open(archive_path, "w", encoding="utf-8") as handle:
            json.dump(archived[-10000:], handle, ensure_ascii=False, indent=2)
        print(f"Archived {len(expired_items)} expired or safety-blocked queue items; preserved in {archive_path}.")

    items = fresh_items
    queue["items"] = items
    with open(QUEUE_PATH, "w", encoding="utf-8") as handle:
        json.dump(queue, handle, ensure_ascii=False, indent=2)

    if not items:
        print("Telegram queue has no fresh signals; stale items were archived.")
        return

    # Enforce a five-minute minimum gap, including overlapping schedule/workflow_run triggers.
    last_sent_at = queue.get("last_sent_at")
    if last_sent_at:
        try:
            last_sent = datetime.fromisoformat(str(last_sent_at).replace("Z", "+00:00"))
            elapsed = (datetime.now(timezone.utc) - last_sent).total_seconds()
            if elapsed < 300:
                print(f"Delivery pacing active; next signal eligible in {int(300 - elapsed)} seconds.")
                return
        except (TypeError, ValueError):
            print("Ignoring invalid last_sent_at value; continuing with delivery.")

    # Allocate a stable sequential number once per queue item; retries retain it.
    sequence_path = "data/signal_sequence.json"
    try:
        with open(sequence_path, "r", encoding="utf-8") as handle:
            sequence = json.load(handle)
        next_number = int(sequence.get("next_number", 1))
    except (FileNotFoundError, json.JSONDecodeError, TypeError, ValueError):
        next_number = 1
    changed_numbers = False
    for queued_item in items:
        queued_signal = queued_item.get("signal", {})
        number = queued_item.get("signal_number") or queued_signal.get("signal_number")
        if number is None:
            queued_item["signal_number"] = next_number
            queued_signal["signal_number"] = next_number
            next_number += 1
            changed_numbers = True
        else:
            queued_item["signal_number"] = int(number)
            queued_signal["signal_number"] = int(number)
            next_number = max(next_number, int(number) + 1)
    if changed_numbers or not os.path.exists(sequence_path):
        with open(sequence_path, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "next_number": next_number}, handle, ensure_ascii=False, indent=2)
    if changed_numbers:
        queue["items"] = items
        with open(QUEUE_PATH, "w", encoding="utf-8") as handle:
            json.dump(queue, handle, ensure_ascii=False, indent=2)
    # Send only one signal per run so the channel is not flooded.
    max_messages = 1
    gap_seconds = 0
    delivered = 0

    while items and delivered < max_messages:
        item = items[0]
        signal = item.get("signal", {})
        print("Sending queued chart signal:", item.get("signal_id", "unknown"))
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            chart_path = tmp.name
        try:
            try:
                create_signal_chart(signal, chart_path)
                delivered_ok = telegram_send_photo(signal, chart_path)
            except Exception as chart_error:
                print("Chart creation failed; signal retained for retry (no text-only send):", str(chart_error)[:500])
                delivered_ok = False
            if not delivered_ok:
                raise SystemExit("Telegram delivery failed; queue item retained for retry.")
        finally:
            if os.path.exists(chart_path):
                os.remove(chart_path)

        # Remove only after Telegram confirms delivery; persist after each message.
        items.pop(0)
        queue["items"] = items
        queue["last_sent_at"] = datetime.now(timezone.utc).isoformat()
        queue["last_sent_id"] = item.get("signal_id")
        with open(QUEUE_PATH, "w", encoding="utf-8") as handle:
            json.dump(queue, handle, ensure_ascii=False, indent=2)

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

        delivered += 1
        print(f"Delivered chart signal {delivered}/{max_messages}; remaining queue: {len(items)}")
        if items and delivered < max_messages:
            time.sleep(gap_seconds)

    print(f"Telegram batch complete: delivered {delivered}; remaining queue: {len(items)}")


if __name__ == "__main__":
    main()
