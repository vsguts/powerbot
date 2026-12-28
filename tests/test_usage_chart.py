from datetime import UTC, date, datetime, timedelta
from io import BytesIO

import pytest
from PIL import Image, ImageFont

from powerbot.bot import texts, usage_chart as module
from powerbot.bot.usage_chart import Series, UsageChart, draw_usage_chart, usage_chart
from powerbot.storage.db import UsageEntry
from tests.schedule_factories import KYIV

TODAY = date(2026, 12, 28)


# The real font lives in the Docker image, where CI draws a chart with it.
@pytest.fixture(autouse=True)
def built_in_font(monkeypatch):
    monkeypatch.setattr(module, "_font", ImageFont.load_default)


def entries(chat_id: int, day: date, times: int = 1) -> list[UsageEntry]:
    noon = datetime(day.year, day.month, day.day, 12, tzinfo=KYIV)
    return [UsageEntry(chat_id, noon + timedelta(minutes=i)) for i in range(times)]


def test_chart_starts_at_the_first_record_and_keeps_empty_days():
    rows = entries(1, date(2026, 12, 25), 2) + entries(1, TODAY)
    chart = usage_chart(rows, {1: "Оля"}, TODAY, 30, KYIV)
    assert chart.days == tuple(date(2026, 12, d) for d in (25, 26, 27, 28))
    assert chart.series[0].name == "Оля"
    assert chart.series[0].counts == (2, 0, 0, 1)


def test_days_are_local_not_utc():
    late_evening_utc = UsageEntry(1, datetime(2026, 12, 27, 22, 30, tzinfo=UTC))
    assert usage_chart([late_evening_utc], {}, TODAY, 30, KYIV).days == (TODAY,)


def test_the_window_is_cut_to_whole_days():
    rows = entries(1, TODAY - timedelta(days=30), 5) + entries(1, TODAY - timedelta(days=29))
    chart = usage_chart(rows, {}, TODAY, 30, KYIV)
    assert len(chart.days) == 30
    assert sum(chart.totals) == 1


def test_no_usage_means_no_chart():
    assert usage_chart([], {1: "Оля"}, TODAY, 30, KYIV) is None


def test_the_most_active_come_first_and_the_rest_are_summed():
    rows = [entry for chat_id in range(1, 8) for entry in entries(chat_id, TODAY, chat_id)]
    chart = usage_chart(rows, {i: f"N{i}" for i in range(1, 8)}, TODAY, 30, KYIV)
    assert [(s.name, s.total) for s in chart.series] == [
        ("N7", 7), ("N6", 6), ("N5", 5), ("N4", 4), ("N3", 3), (texts.USAGE_CHART_OTHERS, 3),
    ]
    assert len({s.color for s in chart.series}) == 6


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("Ганна Ґудзь", "Ганна Ґудзь"),
        ("𝔑𝔦𝔠𝔨", "Nick"),
        ("🟣Star_7🟢", "Star_7"),
        ("🟢", "ID 1"),
        ("А" * 40, "А" * 23 + "…"),
    ],
)
def test_names_keep_only_what_the_font_can_draw(name, shown):
    assert usage_chart(entries(1, TODAY), {1: name}, TODAY, 30, KYIV).series[0].name == shown


@pytest.mark.parametrize(("highest", "step"), [(1, 1), (5, 1), (6, 2), (50, 10), (51, 20), (1200, 500)])
def test_axis_steps_are_round(highest, step):
    assert module._tick_step(highest) == step


@pytest.mark.parametrize("days", [1, 7, 30])
@pytest.mark.parametrize("peak", [1, 60, 5000])
def test_any_size_is_drawn_as_a_png(days, peak):
    dates = tuple(TODAY - timedelta(days=days - 1 - i) for i in range(days))
    big = Series("A" * 24, (peak,) * days, "#257de0")
    chart = UsageChart(dates, (big, *(Series("B" * 24, (1,) * days, "#f47230") for _ in range(5))))
    image = Image.open(BytesIO(draw_usage_chart(chart)))
    assert image.format == "PNG"
    assert image.width == 1200
