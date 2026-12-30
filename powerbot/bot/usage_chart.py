import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta, tzinfo
from io import BytesIO
from itertools import count

from PIL import Image, ImageDraw, ImageFont

from powerbot.bot import texts
from powerbot.storage.db import UsageEntry

# The order keeps neighbours apart for colour-blind readers too: do not reshuffle.
_COLORS = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac")
_OTHERS_COLOR = "#9c9c9c"
_SURFACE = "#ffffff"
_TEXT = "#191919"
_MUTED = "#666666"
_GRID = "#e4e4e4"

_FONT = "DejaVuSans.ttf"
_WIDTH = 1200
_MARGIN = 48
_AXIS_WIDTH = 52
_PLOT_HEIGHT = 420
_LEGEND_ROW = 44
_SWATCH = 22
_MAX_BAR = 64
_GAP = 3
_MAX_TICKS = 5
_MAX_NAME = 24


@dataclass(frozen=True)
class Series:
    name: str
    counts: tuple[int, ...]
    color: str

    @property
    def total(self) -> int:
        return sum(self.counts)


@dataclass(frozen=True)
class UsageChart:
    days: tuple[date, ...]
    series: tuple[Series, ...]

    @property
    def totals(self) -> list[int]:
        return [sum(counts) for counts in zip(*(s.counts for s in self.series), strict=True)]


def usage_chart(
    entries: Iterable[UsageEntry], names: Mapping[int, str], today: date, days: int, tz: tzinfo
) -> UsageChart | None:
    window_start = today - timedelta(days=days - 1)
    per_chat: dict[int, Counter[date]] = {}
    for entry in entries:
        day = entry.at.astimezone(tz).date()
        if window_start <= day <= today:
            per_chat.setdefault(entry.chat_id, Counter())[day] += 1
    if not per_chat:
        return None
    first = min(day for counts in per_chat.values() for day in counts)
    shown = tuple(first + timedelta(days=i) for i in range((today - first).days + 1))
    ranked = sorted(per_chat, key=lambda chat_id: (-per_chat[chat_id].total(), chat_id))
    series = [
        Series(_printable(names.get(chat_id, "")) or f"ID {chat_id}", _daily(per_chat[chat_id], shown), color)
        for chat_id, color in zip(ranked, _COLORS, strict=False)
    ]
    rest = ranked[len(_COLORS) :]
    if rest:
        others = sum((per_chat[chat_id] for chat_id in rest), Counter())
        series.append(Series(texts.USAGE_CHART_OTHERS, _daily(others, shown), _OTHERS_COLOR))
    return UsageChart(shown, tuple(series))


def _daily(counts: Counter[date], days: tuple[date, ...]) -> tuple[int, ...]:
    return tuple(counts[day] for day in days)


# The font has no emoji and no decorative letters: the former go, the latter become plain ones.
def _printable(name: str) -> str:
    plain = unicodedata.normalize("NFKC", name)
    kept = " ".join("".join(c for c in plain if unicodedata.category(c)[0] not in "SC").split())
    return kept if len(kept) <= _MAX_NAME else kept[: _MAX_NAME - 1] + "…"


def draw_usage_chart(chart: UsageChart) -> bytes:
    title_font, font, small = _font(36), _font(26), _font(22)
    legend = _legend_rows(chart, font)
    plot_top = _MARGIN + 100 + _LEGEND_ROW * len(legend) + 40
    baseline = plot_top + _PLOT_HEIGHT
    image = Image.new("RGB", (_WIDTH, baseline + 80), _SURFACE)
    draw = ImageDraw.Draw(image)

    draw.text((_MARGIN, _MARGIN), texts.USAGE_CHART_TITLE, font=title_font, fill=_TEXT, anchor="lt")
    period = texts.usage_chart_period(chart.days[0], chart.days[-1], sum(chart.totals))
    draw.text((_MARGIN, _MARGIN + 52), period, font=font, fill=_MUTED, anchor="lt")
    for row, items in enumerate(legend):
        middle = _MARGIN + 122 + _LEGEND_ROW * row
        for x, series, label in items:
            box = (x, middle - _SWATCH // 2, x + _SWATCH, middle + _SWATCH // 2)
            draw.rounded_rectangle(box, radius=5, fill=series.color)
            draw.text((x + _SWATCH + 10, middle), label, font=font, fill=_TEXT, anchor="lm")

    step = _tick_step(max(chart.totals))
    top_value = step * -(-max(chart.totals) // step)
    for value in range(0, top_value + 1, step):
        y = baseline - value * _PLOT_HEIGHT // top_value
        draw.line((_MARGIN + _AXIS_WIDTH, y, _WIDTH - _MARGIN, y), fill=_GRID, width=2)
        draw.text((_MARGIN + _AXIS_WIDTH - 14, y), str(value), font=small, fill=_MUTED, anchor="rm")

    _draw_columns(draw, chart, baseline, top_value, small)
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _draw_columns(
    draw: ImageDraw.ImageDraw, chart: UsageChart, baseline: int, top_value: int, font: ImageFont.FreeTypeFont
) -> None:
    left = _MARGIN + _AXIS_WIDTH
    slot = (_WIDTH - _MARGIN - left) / len(chart.days)
    bar = min(_MAX_BAR, int(slot * 0.7))
    totals_fit = max(font.getlength(str(total)) for total in chart.totals) < slot - 4
    label_every = int((font.getlength("00.00") + 14) // slot) + 1
    for index, (day, total) in enumerate(zip(chart.days, chart.totals, strict=True)):
        center = left + slot * (index + 0.5)
        x = round(center - bar / 2)
        reached = 0
        for series in chart.series:
            value = series.counts[index]
            if not value:
                continue
            bottom = baseline - reached * _PLOT_HEIGHT // top_value
            reached += value
            top = baseline - reached * _PLOT_HEIGHT // top_value
            is_last = reached == total
            # A segment keeps at least one pixel, however small its share is.
            box = (x, min(top + (0 if is_last else _GAP), bottom - 1), x + bar, bottom - 1)
            radius = min(8, (box[3] - box[1]) // 2) if is_last else 0
            draw.rounded_rectangle(box, radius=radius, fill=series.color, corners=(True, True, False, False))
        if total and totals_fit:
            cap = baseline - total * _PLOT_HEIGHT // top_value
            label = (center, cap - 8)
            draw.text(label, str(total), font=font, fill=_TEXT, anchor="mb", stroke_width=4, stroke_fill=_SURFACE)
        # Counted from the right, so that today always has its date.
        if (len(chart.days) - 1 - index) % label_every == 0:
            draw.text((center, baseline + 16), f"{day:%d.%m}", font=font, fill=_MUTED, anchor="mt")


def _legend_rows(chart: UsageChart, font: ImageFont.FreeTypeFont) -> list[list[tuple[int, Series, str]]]:
    rows: list[list[tuple[int, Series, str]]] = [[]]
    x = _MARGIN
    for series in chart.series:
        label = f"{series.name} · {series.total}"
        width = _SWATCH + 10 + round(font.getlength(label))
        if rows[-1] and x + width > _WIDTH - _MARGIN:
            rows.append([])
            x = _MARGIN
        rows[-1].append((x, series, label))
        x += width + 36
    return rows


def _tick_step(highest: int) -> int:
    steps = (factor * 10**power for power in count() for factor in (1, 2, 5))
    return next(step for step in steps if highest <= step * _MAX_TICKS)


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(_FONT, size)
