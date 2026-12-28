"""Draw a sample /usage chart with the real font: python -m tests.draw_usage_chart > usage.png"""

import sys
from datetime import date, datetime, timedelta

from powerbot.bot.usage_chart import draw_usage_chart, usage_chart
from powerbot.storage.db import UsageEntry
from tests.schedule_factories import KYIV

NAMES = {1: "Ганна Ґудзь", 2: "Їжак Євген", 3: "𝔑𝔦𝔠𝔨", 4: "🟣Star_7🟢", 5: "Оля", 6: "Петро", 7: "Марія"}


def sample(today: date, days: int) -> bytes:
    noon = datetime(today.year, today.month, today.day, 12, tzinfo=KYIV)
    entries = [
        UsageEntry(chat_id, noon - timedelta(days=day))
        for day in range(days)
        for chat_id in NAMES
        for _ in range((day * 5 + chat_id * 3) % 11 // (chat_id // 2 + 1))
    ]
    return draw_usage_chart(usage_chart(entries, NAMES, today, days, KYIV))


if __name__ == "__main__":
    sys.stdout.buffer.write(sample(date(2026, 12, 28), int(sys.argv[1]) if len(sys.argv) > 1 else 30))
