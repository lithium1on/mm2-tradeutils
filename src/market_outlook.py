"""Compare MM2 event items with earlier release and holiday trading windows."""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite
import re
from statistics import median


RECENT_WINDOW = timedelta(days=30)
SEASONS = {"Halloween": (10, 31), "Christmas": (12, 25), "Valentine's": (2, 14)}
RELEASE_AGES = (21, 45, 75)
CALENDAR_OFFSETS = (-45, -15, 10)


@dataclass(frozen=True)
class Signal:
    context: str
    days: int
    returns: tuple
    years: tuple
    examples: tuple = ()
    basis: str = "event_calendar"

    @property
    def change(self):
        return median(self.returns)

    @property
    def rose(self):
        return sum(change > 1 for change in self.returns)

    @property
    def supports_upside(self):
        return self.change >= 5 and self.rose * 3 >= len(self.returns) * 2

    def supports_watch(self, recent):
        return self.supports_upside and recent is not None and recent[1] >= -10

    def as_dict(self):
        return {
            "context": self.context,
            "basis": self.basis,
            "days": self.days,
            "median_change_pct": self.change,
            "min_change_pct": min(self.returns),
            "max_change_pct": max(self.returns),
            "sample_count": len(self.returns),
            "rose_over_one_pct_count": self.rose,
            "event_years": sorted(set(self.years)),
            "supports_upside": self.supports_upside,
            "examples": [{"name": name, "change_pct": change} for name, change in self.examples],
        }

    def describe(self):
        return (
            f"{self.context}: median {self.change:+.1f}% over {self.days} days, "
            f"{self.rose}/{len(self.returns)} rose over 1%, "
            f"range {min(self.returns):+.1f}% to {max(self.returns):+.1f}% "
            f"across {len(set(self.years))} event years."
        )


class History:
    def __init__(self, item, *, through=None):
        self.item = item
        self.dates = []
        self.quotes = []
        self.index = []
        self.corrections = []
        for point in sorted(item.get("value_history", []), key=lambda point: point["timestamp"]):
            day = date.fromisoformat(point["timestamp"][:10])
            if through is not None and day > through:
                break
            value = point["value"]
            if type(value) not in (int, float) or value <= 0 or not isfinite(value):
                continue
            corrected = point.get("corrected", False)
            adjusted = 1.0
            if self.quotes:
                adjusted = self.index[-1] if corrected else self.index[-1] * value / self.quotes[-1]
            self.dates.append(day)
            self.quotes.append(value)
            self.index.append(adjusted)
            self.corrections.append(corrected)

    def change(self, start, end):
        left = bisect_right(self.dates, start) - 1
        right = bisect_right(self.dates, end) - 1
        if left < 0 or right < 0:
            return None
        if any((day - self.dates[index]).days > 60 for day, index in ((start, left), (end, right))):
            return None
        change = (self.index[right] / self.index[left] - 1) * 100
        return 0.0 if abs(change) < 1e-9 else change

    def recent_change(self, as_of):
        for days in (30, 14):
            if (move := self.change(as_of - timedelta(days=days), as_of)) is not None:
                return days, move
        return None

    def drawdown(self, as_of, days=90):
        start = as_of - timedelta(days=days)
        left = bisect_right(self.dates, start) - 1
        right = bisect_right(self.dates, as_of) - 1
        first = max(0, left)
        if left >= 0 and (start - self.dates[left]).days > 60:
            first += 1
        if right - first < 2 or (as_of - self.dates[right]).days > 45:
            return None
        observed_days = (self.dates[right] - max(start, self.dates[first])).days
        if observed_days < 14:
            return None
        peak = self.index[first]
        largest = 0.0
        for quote in self.index[first + 1:right + 1]:
            peak = max(peak, quote)
            largest = max(largest, (1 - quote / peak) * 100)
        return {
            "days": days,
            "observed_days": observed_days,
            "max_drawdown_pct": largest,
            "below_peak_pct": (1 - self.index[right] / peak) * 100,
        }


@dataclass(frozen=True)
class EventItem:
    history: History
    event: str
    year: int
    method: str


@dataclass(frozen=True)
class BacktestCase:
    item_id: str
    cutoff: date
    signal: Signal
    momentum: float | None
    actual: float
    recent: tuple


def holiday(event, year):
    if event == "Thanksgiving":
        first = date(year, 11, 1)
        return first + timedelta(days=(3 - first.weekday()) % 7 + 21)
    month, day = SEASONS[event]
    return date(year, month, day)


def event_item(history):
    match = re.match(
        r"^(Halloween|Christmas|Thanksgiving|Valentine(?:'s)?|Summer|Easter) "
        r"(20\d{2})(?:\s*\(([^)]+)\))?",
        history.item.get("origin", ""),
        re.I,
    )
    if not match:
        return None
    event = "Valentine's" if match[1].lower().startswith("valentine") else match[1].title()
    method = (match[3] or "").casefold()
    tier = re.fullmatch(r"tier (\d+)", method)
    if tier:
        method = "high-tier reward" if int(tier[1]) >= 20 else "tier reward"
    if method.startswith("gifting"):
        method = "gifting reward"
    return EventItem(history, event, int(match[2]), method)


class EventMarket:
    def __init__(self, items, *, history_through=None):
        self.histories = {
            item["id"]: History(item, through=history_through) for item in items if item.get("value_history")
            and not item["id"].startswith(("untradables:", "evos:"))
            and item.get("origin") != "Secret MM2 Item"
            and item.get("stability") != "Untradable"
        }
        self.events = {}
        self.peers = {}
        self.category_histories = {}
        self.calendar_samples = {}
        for item_id, history in self.histories.items():
            self.category_histories.setdefault(item_id.split(":", 1)[0], {})[item_id] = history
            item = event_item(history)
            if item and history.dates:
                self.events[item_id] = item
                self.peers.setdefault(item.event, []).append(item)

    def relative_strength(self, item_id, as_of, days=30):
        history = self.histories.get(item_id)
        if not history:
            return None
        start = as_of - timedelta(days=days)
        own_change = history.change(start, as_of)
        if own_change is None:
            return None
        category = item_id.split(":", 1)[0]
        changes = [
            change for peer_id, peer in self.category_histories[category].items()
            if peer_id != item_id and (change := peer.change(start, as_of)) is not None
        ]
        if len(changes) < 5:
            return None
        benchmark = median(changes)
        return {
            "days": days, "category": category, "peer_count": len(changes),
            "change_pct": own_change, "peer_median_pct": benchmark,
            "difference_pp": own_change - benchmark,
        }

    def release_windows(self, item, as_of, days):
        first = item.history.dates[0]
        age = (as_of - first).days
        if not item.method or not 14 <= age <= 90 or not self.has_launch_history(item):
            return
        for peer in self.peers[item.event]:
            if peer.year >= item.year or peer.method != item.method or not self.has_launch_history(peer):
                continue
            start = peer.history.dates[0] + timedelta(days=age)
            end = start + timedelta(days=days)
            if end <= as_of and (change := peer.history.change(start, end)) is not None:
                yield peer, start, end, change

    def release_signal(self, item, as_of, days):
        age = (as_of - item.history.dates[0]).days
        observations = [
            (peer.year, change, peer.history.item["name"])
            for peer, _, _, change in self.release_windows(item, as_of, days)
        ]
        if len(observations) >= 3 and len({year for year, _, _ in observations}) >= 2:
            years, returns, names = zip(*observations)
            return Signal(f"{item.event} {item.method} peers at day {age} from first quote",
                          days, returns, years, tuple(zip(names, returns)), basis="release_age")
        return None

    def annual_scenarios(self, item, as_of, excluded):
        event = self.events.get(item["id"])
        scenarios = []
        if event:
            for peer, start, end, change in self.release_windows(event, as_of, 365):
                history = peer.history
                peer_id = history.item["id"]
                if peer_id in excluded:
                    continue
                left = bisect_right(history.dates, start) - 1
                right = bisect_right(history.dates, end)
                path = history.index[left:right]
                peak = path[0]
                drawdown = 0.0
                for value in path:
                    peak = max(peak, value)
                    drawdown = max(drawdown, (1 - value / peak) * 100)
                endpoint_index = right - 1
                two_year = end + timedelta(days=365)
                later_index = bisect_right(history.dates, two_year) - 1
                later_quote = None
                if two_year <= as_of and later_index > endpoint_index and (
                    two_year - history.dates[later_index]
                ).days <= 60:
                    later_quote = {
                        "date": history.dates[later_index].isoformat(), "value": history.quotes[later_index],
                    }
                scenarios.append({
                    "id": peer_id, "name": history.item["name"], "event_year": peer.year,
                    "start": start.isoformat(), "end": end.isoformat(),
                    "start_quote": history.quotes[left], "end_quote": history.quotes[endpoint_index],
                    "start_quote_date": history.dates[left].isoformat(),
                    "end_quote_date": history.dates[endpoint_index].isoformat(),
                    "end_value": item["value"] * (1 + change / 100),
                    "lowest_value": item["value"] * min(path) / path[0],
                    "max_drawdown_pct": drawdown,
                    "peer_two_year_quote": later_quote,
                })
        by_excluded_year = []
        for year in sorted({row["event_year"] for row in scenarios}):
            values = [row["end_value"] for row in scenarios if row["event_year"] != year]
            if len(values) >= 3:
                by_excluded_year.append({"year": year, "peer_count": len(values), "median_end_value": median(values)})
        return {
            "days": 365, "base_value": item["value"],
            "excluded_peer_ids": sorted(excluded), "scenarios": scenarios,
            "median_end_value": median(row["end_value"] for row in scenarios) if len(scenarios) >= 3 else None,
            "scenario_medians_by_excluded_year": by_excluded_year,
        }

    @staticmethod
    def has_launch_history(item):
        first = item.history.dates[0]
        if item.event == "Summer":
            return first.year == item.year and first.month in (6, 7, 8)
        if item.event == "Easter":
            return first.year == item.year and first.month in (3, 4, 5)
        return abs((first - holiday(item.event, item.year)).days) <= 60

    def calendar_signal(self, item, as_of, days, *, match_category=False):
        if item.event in ("Summer", "Easter"):
            return None
        anchor = min(
            (holiday(item.event, year) for year in range(as_of.year - 1, as_of.year + 2)),
            key=lambda day: abs(day - as_of),
        )
        offset = (as_of - anchor).days
        if not -60 <= offset <= 25 or (as_of - item.history.dates[0]).days < 120:
            return None
        timing = f"{abs(offset)} days {'before' if offset < 0 else 'after'}" if offset else "on the day of"
        key = (item.event, anchor.year, offset, days)
        if key not in self.calendar_samples:
            samples = []
            for year in range(anchor.year - 4, anchor.year):
                start = holiday(item.event, year) + timedelta(days=offset)
                end = start + timedelta(days=days)
                if end > as_of:
                    continue
                for peer in self.peers[item.event]:
                    if (start - peer.history.dates[0]).days < 120:
                        continue
                    if (change := peer.history.change(start, end)) is not None:
                        samples.append((year, peer.history.item["id"], change))
            self.calendar_samples[key] = samples
        samples = self.calendar_samples[key]
        item_id = item.history.item["id"]
        own = [(year, change) for year, peer_id, change in samples if peer_id == item_id]
        if len(own) >= 2:
            years, returns = zip(*own)
            return Signal(f"Same item {timing} {item.event} in prior years", days, returns, years,
                          basis="item_calendar")
        if match_category:
            category = item_id.split(":", 1)[0]
            comparable = [(year, change) for year, peer_id, change in samples if peer_id.startswith(category + ":")]
            if len(comparable) >= 5 and len({year for year, _ in comparable}) >= 2:
                years, returns = zip(*comparable)
                return Signal(f"Established {item.event} {category} {timing} the holiday", days, returns, years,
                              basis="category_calendar")
        if len(samples) >= 5 and len({year for year, _, _ in samples}) >= 2:
            years, _, returns = zip(*samples)
            return Signal(f"Established {item.event} items {timing} the holiday", days, returns, years)
        return None

    def signal(self, item_id, as_of, days=30):
        item = self.events.get(item_id)
        if item:
            return self.release_signal(item, as_of, days) or self.calendar_signal(item, as_of, days)
        return None

    def category_signal(self, item_id, as_of, days):
        item = self.events.get(item_id)
        signal = self.calendar_signal(item, as_of, days, match_category=True) if item else None
        return signal if signal and signal.basis == "category_calendar" else None

    def history_summary(self, item_id, as_of):
        history = self.histories.get(item_id)
        item = self.events.get(item_id)
        if not history or not history.dates:
            return None
        end = bisect_right(history.dates, as_of)
        if not end:
            return None
        low = min(range(end), key=history.quotes.__getitem__)
        recent = history.recent_change(as_of)
        corrections = sum(
            corrected for day, corrected in zip(history.dates, history.corrections)
            if as_of - RECENT_WINDOW < day <= as_of
        )
        return {
            "event": {"name": item.event, "year": item.year, "method": item.method or None} if item else None,
            "first_quote_date": history.dates[0].isoformat(),
            "lowest_quote": {"date": history.dates[low].isoformat(), "value": history.quotes[low]},
            "latest_quote": {"date": history.dates[end - 1].isoformat(), "value": history.quotes[end - 1]},
            "recent_move": {"days": recent[0], "change_pct": recent[1]} if recent else None,
            "corrections_last_30_days": corrections,
            "drawdown": history.drawdown(as_of),
        }

    def backtest(self, as_of, days, from_year=None, through_year=None, match_category=False):
        results = {"Release-age peers": [], "Recurring calendar": []}
        horizon = timedelta(days=days)
        for item in self.events.values():
            history = item.history
            windows = [
                ("Release-age peers", history.dates[0] + timedelta(days=age), self.release_signal)
                for age in RELEASE_AGES
            ]
            if item.event not in ("Summer", "Easter"):
                windows.extend(
                    ("Recurring calendar", holiday(item.event, year) + timedelta(days=offset),
                     self.calendar_signal)
                    for year in range(max(item.year + 1, 2023), as_of.year + 1)
                    for offset in CALENDAR_OFFSETS
                )
            for group, cutoff, estimate in windows:
                if cutoff + horizon > as_of:
                    continue
                if (from_year is not None and cutoff.year < from_year) or (
                    through_year is not None and cutoff.year > through_year
                ):
                    continue
                realized = history.change(cutoff, cutoff + horizon)
                momentum = history.change(cutoff - RECENT_WINDOW, cutoff)
                if group == "Recurring calendar":
                    signal = estimate(item, cutoff, days, match_category=match_category)
                else:
                    signal = estimate(item, cutoff, days)
                recent = history.recent_change(cutoff)
                if realized is not None and signal is not None and recent is not None:
                    results[group].append(BacktestCase(
                        history.item["id"], cutoff, signal, momentum, realized, recent,
                    ))
        return results
