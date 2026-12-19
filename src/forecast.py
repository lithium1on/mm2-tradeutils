"""Point-in-time reference forecasts and a chronological quoted-value benchmark."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
from math import ceil, exp, floor, isclose, isfinite, log
from statistics import median

from market_outlook import EventMarket, RELEASE_AGES
from quote_archive import read_quote_archive


HORIZONS = (30, 90, 365)
DEVELOPMENT_END = date(2024, 11, 1)
CALIBRATION_END = date(2025, 11, 1)
STRIDE = timedelta(days=30)
ARCHIVE_STRIDE = 7
MIN_INTERVAL_CASES = 20
TARGET_COVERAGE = 0.80
MEANINGFUL_MOVE = 0.10
MIN_TEST_CASES = 30
MIN_TEST_ITEMS = 10
MIN_TEST_DATES = 4
MIN_SKILL = 0.02
MIN_OBSERVED_COVERAGE = 0.75
METHODS = (
    "last_quote", "repeat_30d", "damped_30d", "recent_median", "damped_180d",
    "same_season_last_year", "event_peers", "damped_event_peers", "conservative_blend",
    "launch_price_guard", "damped_market_relative", "cross_list_direction", "cross_list_confirmation",
    "event_end_peers", "annual_acquisition_peers",
)


@dataclass(frozen=True)
class QuoteSeries:
    dates: tuple
    values: tuple
    terminal_matches: bool

    @classmethod
    def from_item(cls, item, snapshot_date):
        daily = {}
        for point in sorted(item.get("value_history", []), key=lambda row: row["timestamp"]):
            value = point["value"]
            day = date.fromisoformat(point["timestamp"][:10])
            if day <= snapshot_date:
                daily[day] = value if type(value) in (int, float) and isfinite(value) and (
                    value >= 1 and not point.get("display_value")
                ) else None
        dates = tuple(daily)
        values = tuple(daily.values())
        return cls(dates, values, bool(values and values[-1] is not None and values[-1] == item.get("value")))

    def quote(self, when, *, max_age=45):
        index = bisect_right(self.dates, when) - 1
        if index < 0 or (when - self.dates[index]).days > max_age:
            return None
        return self.values[index]

    def observed(self, start, end):
        first = bisect_left(self.dates, start)
        last = bisect_right(self.dates, end)
        return [value for value in self.values[first:last] if value is not None]

    def outcome(self, when, *, require_bracket=True, max_age=45):
        # A chart can stop publishing long before the snapshot. A matching current
        # listing lets us evaluate those cases as a separately reported sensitivity.
        if not self.dates:
            return None
        if when > self.dates[-1] and (require_bracket or not self.terminal_matches):
            return None
        return self.quote(when, max_age=max_age)

    def coverage_date(self, when, as_of):
        index = bisect_left(self.dates, when)
        return self.dates[index] if index < len(self.dates) else as_of

    def downside(self, start, end, *, max_age=45):
        if self.quote(start, max_age=max_age) is None or self.outcome(end, max_age=max_age) is None:
            return None
        first = bisect_right(self.dates, start) - 1
        stop = bisect_right(self.dates, end)
        path = self.values[first:stop]
        if any(value is None for value in path):
            return None
        return quote_path_risk(path)

    def recent_path(self, as_of, *, days=90, max_age=45):
        start = as_of - timedelta(days=days)
        first = bisect_right(self.dates, start) - 1
        if first < 0 or (start - self.dates[first]).days > max_age:
            first = bisect_left(self.dates, start)
        stop = bisect_right(self.dates, as_of)
        if stop - first < 2 or (as_of - self.dates[stop - 1]).days > max_age:
            return None
        path = self.values[first:stop]
        if any(value is None for value in path):
            return None
        risk = quote_path_risk(path)
        return {
            **risk,
            "first_quote_date": self.dates[first].isoformat(),
            "last_quote_date": self.dates[stop - 1].isoformat(),
            "observed_days": (self.dates[stop - 1] - max(start, self.dates[first])).days,
            "quote_count": len(path),
            "low_date": self.dates[first + path.index(risk["lowest_quote"])].isoformat(),
            "last_quote": path[-1],
            "rebound_from_low_pct": (path[-1] / risk["lowest_quote"] - 1) * 100,
        }


def quote_path_risk(path):
    low = peak = path[0]
    drawdown = 0.0
    for value in path:
        low = min(low, value)
        peak = max(peak, value)
        drawdown = max(drawdown, 1 - value / peak)
    return {
        "lowest_quote": low,
        "below_start_pct": (1 - low / path[0]) * 100,
        "max_drawdown_pct": drawdown * 100,
    }


def bounded_factor(change, lower=0.5, upper=2.0):
    return min(upper, max(lower, change))


class ReferenceMarket:
    def __init__(self, items, as_of, changes=None, calendar=None):
        self.items = {
            item["id"]: item for item in items
            if not item["id"].startswith(("sets:", "evos:", "untradables:"))
            and item.get("origin") != "Secret MM2 Item" and item.get("stability") != "Untradable"
        }
        self.series = {}
        for item_id, item in self.items.items():
            series = QuoteSeries.from_item(item, as_of)
            if len(series.dates) >= 2:
                self.series[item_id] = series
        self.events = EventMarket(list(self.items.values()), history_through=as_of)
        self.acquisition_peers = {}
        for item_id, event in self.events.events.items():
            if item_id in self.series and event.method and self.events.has_launch_history(event):
                self.acquisition_peers.setdefault(event.method, []).append(event)
        self.as_of = as_of
        self.changes = changes
        self.calendar = calendar

    def event_timing(self, item_id, origin):
        event = self.events.events.get(item_id)
        return self.calendar.timing(event.event, event.year, origin) if event and self.calendar else None

    def event_end_peer_change(self, item_id, origin, days):
        event = self.events.events.get(item_id)
        timing = self.event_timing(item_id, origin)
        if not timing or not -21 <= timing["days_from_end"] <= 45 or not event.method:
            return None
        matched = []
        for peer in self.events.peers[event.event]:
            if peer.year >= event.year or peer.method != event.method:
                continue
            schedule = self.calendar.timing(peer.event, peer.year, origin)
            if not schedule:
                continue
            start = date.fromisoformat(schedule["end"]) + timedelta(days=timing["days_from_end"])
            end = start + timedelta(days=days)
            if end > origin:
                continue
            peer_id = peer.history.item["id"]
            series = self.series.get(peer_id)
            if not series or not (previous := series.quote(start)) or not (actual := series.outcome(end)):
                continue
            matched.append((peer.year, actual / previous))
        if len(matched) < 3 or len({year for year, _ in matched}) < 2:
            return None
        return median(change for _, change in matched)

    def cohort(self, item_id, origin):
        series = self.series[item_id]
        event = self.events.events.get(item_id)
        if event and self.events.has_launch_history(event) and 0 <= (origin - series.dates[0]).days <= 90:
            return "young_event"
        return "other"

    def annual_acquisition_signal(self, item_id, origin):
        event = self.events.events.get(item_id)
        series = self.series[item_id]
        age = (origin - series.dates[0]).days
        if not event or not 14 <= age <= 90 or not self.events.has_launch_history(event):
            return None
        changes = {}
        for peer in self.acquisition_peers.get(event.method, ()):
            if peer.year >= event.year:
                continue
            history = self.series[peer.history.item["id"]]
            start = history.dates[0] + timedelta(days=age)
            end = start + timedelta(days=365)
            # Require the chart to have reached the peer target before the
            # decision. A later point cannot establish historical coverage.
            if end >= origin or bisect_left(history.dates, end) >= bisect_left(history.dates, origin):
                continue
            first, last = history.quote(start), history.quote(end)
            if first is not None and last is not None:
                changes.setdefault(peer.year, []).append(log(last / first))
        count = sum(len(year) for year in changes.values())
        if count < 3 or len(changes) < 2:
            return None
        shift = median(median(year) for year in changes.values())
        return {
            "peer_count": count, "peer_years": sorted(changes), "days_since_first_quote": age,
            "factor": bounded_factor(exp(shift), 0.25, 4) ** 0.5,
        }

    def candidates(self, item_id, origin, days, current):
        series = self.series[item_id]
        horizon = timedelta(days=days)
        previous = series.quote(origin - timedelta(days=30))
        drift = current * bounded_factor(current / previous) ** min(days / 30, 3) if previous else current
        damped = current * bounded_factor(current / previous) ** min(days / 90, 1) if previous else current
        prior_quotes = series.observed(origin - timedelta(days=max(90, days)), origin)
        anchor = median(prior_quotes) if len(prior_quotes) >= 3 else current
        mean_reversion = (current * anchor) ** 0.5
        long_anchor = series.quote(origin - timedelta(days=180))
        slow_trend = current * bounded_factor(current / long_anchor) ** min(days / 365, 0.5) if long_anchor else current
        event = self.events.events.get(item_id)
        # Calendar comparisons use only fully elapsed peer windows. Annual
        # comparisons are release-aligned because a one-year seasonal return is
        # largely secular drift.
        signal = None
        if event:
            signal = self.events.release_signal(event, origin, days)
            if signal is None and days != 365:
                signal = self.events.calendar_signal(event, origin, days)
        peer = current * (1 + signal.change / 100) if signal else current
        seasonal = current * bounded_factor(peer / current, 0.25, 4) ** 0.5
        annual_ago = series.quote(origin - timedelta(days=365) + horizon) if days < 365 else None
        launch_guard = current
        if event and self.cohort(item_id, origin) == "young_event":
            recent = series.observed(origin - timedelta(days=14), origin)
            if len(recent) >= 3:
                # Recent lows provide a floor check during repricing after launch.
                # Shrink toward a lower anchor when the current quote has bounced.
                lower_anchor = sorted(recent)[len(recent) // 4]
                launch_guard *= bounded_factor(lower_anchor / current, 0.25, 1.0) ** 0.5
        relative = self.events.relative_strength(item_id, origin)
        relative_factor = bounded_factor(1 + relative["difference_pp"] / 100) if relative else 1.0
        cross_list = self.changes.evidence(item_id, origin) if self.changes else None
        direction = cross_list["net_value_direction"] if cross_list else 0
        cross_list_factor = 1.05 ** direction
        agreed = direction != 0 and (damped - current) * direction > 0
        close_factor = self.event_end_peer_change(item_id, origin, days)
        acquisition = self.annual_acquisition_signal(item_id, origin) if days == 365 else None
        return {
            "last_quote": current,
            "repeat_30d": drift,
            "damped_30d": damped,
            "recent_median": mean_reversion,
            "damped_180d": slow_trend,
            "same_season_last_year": annual_ago or current,
            "event_peers": peer,
            "damped_event_peers": seasonal,
            "conservative_blend": median((current, damped, mean_reversion, seasonal)),
            "launch_price_guard": launch_guard,
            "damped_market_relative": current * relative_factor ** min(days / 90, 1),
            "cross_list_direction": current * cross_list_factor,
            "cross_list_confirmation": damped if agreed else current,
            "event_end_peers": current * bounded_factor(close_factor, 0.25, 4.0) ** 0.5
            if close_factor is not None else current,
            "annual_acquisition_peers": current * acquisition["factor"] if acquisition else current,
        }

    def cases(self, days, *, require_bracket=True, max_age=45):
        horizon = timedelta(days=days)
        rows = []
        for item_id, series in self.series.items():
            origin = date(2021, 1, 1)
            if origin < series.dates[0]:
                origin += STRIDE * ceil((series.dates[0] - origin) / STRIDE)
            while origin + horizon <= self.as_of:
                current = series.quote(origin, max_age=max_age)
                actual = series.outcome(origin + horizon, require_bracket=require_bracket, max_age=max_age)
                if current and actual:
                    rows.append(ForecastCase(
                        item_id, origin, origin + horizon, self.cohort(item_id, origin),
                        actual, self.candidates(item_id, origin, days, current),
                        outcome_available_on=series.coverage_date(origin + horizon, self.as_of),
                    ))
                origin += STRIDE
        return rows


@dataclass(frozen=True)
class ForecastCase:
    item_id: str
    origin: date
    target: date
    cohort: str
    actual: float
    candidates: dict
    outcome_available_on: date | None = None

    def outcome_known_before(self, cutoff):
        return (self.outcome_available_on or self.target) < cutoff


def downside_benchmark(market, days, *, max_age=45):
    rows = market.cases(days, max_age=max_age)
    reports = {}
    for cohort in ("young_event", "other"):
        matching = [row for row in rows if row.cohort == cohort]
        _, calibration, test = split_cases(
            matching, DEVELOPMENT_END - timedelta(days=365) if days == 365 else DEVELOPMENT_END,
            CALIBRATION_END,
        )
        paths = {}
        for name, group in (("calibration", calibration), ("test", test)):
            paths[name] = [
                (row, risk) for row in group
                if (risk := market.series[row.item_id].downside(row.origin, row.target, max_age=max_age))
                is not None
            ]
        band = None
        if len(paths["calibration"]) >= MIN_INTERVAL_CASES and (
            len({row.origin for row, _ in paths["calibration"]}) >= 3
        ):
            losses = sorted(risk["below_start_pct"] for _, risk in paths["calibration"])
            band = losses[ceil((len(losses) + 1) * TARGET_COVERAGE) - 1]
        test_risks = [risk for _, risk in paths["test"]]
        reports[cohort] = {
            "calibration_count": len(paths["calibration"]),
            **summarize_paths([
                (row.item_id, row.origin, row.candidates["last_quote"], row.actual, risk)
                for row, risk in paths["test"]
            ]),
            "calibrated_below_start_pct": band,
            "holdout_coverage": (
                sum(risk["below_start_pct"] <= band for risk in test_risks) / len(test_risks)
                if test_risks and band is not None else None
            ),
        }
    return {"days": days, "path_source": "value_chart", "target_coverage": TARGET_COVERAGE, "cohorts": reports}


def summarize_paths(paths):
    winners = [risk for _, _, start, end, risk in paths if end > start]
    dips = sum(risk["below_start_pct"] >= MEANINGFUL_MOVE * 100 - 1e-9 for risk in winners)
    return {
        "test_count": len(paths),
        "distinct_items": len({item_id for item_id, _, _, _, _ in paths}),
        "test_decision_dates": len({origin for _, origin, _, _, _ in paths}),
        "end_above_start_count": len(winners),
        "end_above_start_but_dipped_10_pct": dips,
        "fraction_of_risers_that_dipped_10_pct": dips / len(winners) if winners else None,
        "median_test_drawdown_pct": median(risk["max_drawdown_pct"] for _, _, _, _, risk in paths)
        if paths else None,
    }


def complete_daily_path(observed, start, end):
    path = [observed.get(start + timedelta(days=offset)) for offset in range((end - start).days + 1)]
    return path if all(quote is not None for quote in path) else None


def archive_downside_benchmark(market, path, days):
    daily, skipped = read_quote_archive(path, market.items.values(), market.as_of)
    dates = sorted({day for observed in daily.values() for day in observed})
    horizon = timedelta(days=days)
    origins = [origin for origin in dates[::ARCHIVE_STRIDE] if origin + horizon <= market.as_of]
    paths = {"young_event": [], "other": []}
    incomplete = {"young_event": 0, "other": 0}
    for origin in origins:
        target = origin + horizon
        for item_id, observed in daily.items():
            if item_id not in market.series or not observed.get(origin) or not observed.get(target):
                continue
            cohort = market.cohort(item_id, origin)
            quotes = complete_daily_path(observed, origin, target)
            if quotes is None:
                incomplete[cohort] += 1
                continue
            paths[cohort].append((item_id, origin, quotes[0], quotes[-1], quote_path_risk(quotes)))
    return {
        "days": days, "path_source": "exact_daily_archive", "quote_archive": str(path),
        "matched_items": len(daily), "skipped": skipped,
        "cohorts": {
            cohort: {**summarize_paths(group), "incomplete_path_count": incomplete[cohort]}
            for cohort, group in paths.items()
        },
    }


def split_cases(rows, development_end=DEVELOPMENT_END, calibration_end=CALIBRATION_END):
    # Forecasts spanning split boundaries are purged. A development label
    # must already exist by the first calibration decision and likewise for test.
    development, calibration, test = [], [], []
    for row in rows:
        if row.outcome_known_before(development_end):
            development.append(row)
        elif row.origin >= development_end and row.outcome_known_before(calibration_end):
            calibration.append(row)
        elif row.origin >= calibration_end:
            test.append(row)
    return development, calibration, test


def absolute_log_error(predicted, actual):
    return abs(log(predicted / actual))


def score(rows, name):
    if not rows:
        return None
    errors = [absolute_log_error(row.candidates[name], row.actual) for row in rows]
    by_origin = {}
    for row, error in zip(rows, errors):
        by_origin.setdefault(row.origin, []).append(error)
    bullish = [row for row in rows if moved_at_least(row.candidates[name], row.candidates["last_quote"], MEANINGFUL_MOVE)]
    actual_risers = sum(moved_at_least(row.actual, row.candidates["last_quote"], MEANINGFUL_MOVE) for row in rows)
    bullish_hits = sum(moved_at_least(row.actual, row.candidates["last_quote"], MEANINGFUL_MOVE) for row in bullish)
    return {
        "mean_absolute_log_error": sum(errors) / len(errors),
        "date_balanced_mean_absolute_log_error": sum(
            sum(group) / len(group) for group in by_origin.values()
        ) / len(by_origin),
        "median_error_pct": (exp(median(errors)) - 1) * 100,
        "within_10_pct": sum(abs(row.candidates[name] / row.actual - 1) <= 0.1 for row in rows) / len(rows),
        "geometric_bias_pct": (exp(sum(log(row.candidates[name] / row.actual) for row in rows) / len(rows)) - 1) * 100,
        "upside_screen": {
            "threshold_pct": MEANINGFUL_MOVE * 100,
            "flagged_count": len(bullish), "hit_count": bullish_hits, "actual_risers": actual_risers,
            "coverage": len(bullish) / len(rows), "precision": bullish_hits / len(bullish) if bullish else None,
            "recall": bullish_hits / actual_risers if actual_risers else None, "base_rate": actual_risers / len(rows),
        },
    }


def moved_at_least(value, start, fraction):
    threshold = start * (1 + fraction)
    if isclose(value, threshold, rel_tol=1e-12):
        return True
    return value > threshold if fraction >= 0 else value < threshold


def directional_alerts(rows, name, fraction, *, first_per_item=False):
    events = []
    for row in rows:
        start = row.candidates["last_quote"]
        events.append((
            row.origin, row.item_id, moved_at_least(row.candidates[name], start, fraction),
            moved_at_least(row.actual, start, fraction),
        ))
    return {"move_pct": fraction * 100, **score_directional_events(events, first_per_item=first_per_item)}


def score_directional_events(events, *, first_per_item=False):
    by_date = {}
    alerted = set()
    if first_per_item:
        events = sorted(events, key=lambda event: event[0])
    for origin, item_id, called, actual in events:
        called = called and (not first_per_item or item_id not in alerted)
        if called:
            alerted.add(item_id)
        counts = by_date.setdefault(origin, [0, 0, 0, 0])
        counts[0] += 1
        counts[1] += actual
        counts[2] += called
        counts[3] += actual and called
    actual_count = sum(counts[1] for counts in by_date.values())
    calls = sum(counts[2] for counts in by_date.values())
    hits = sum(counts[3] for counts in by_date.values())
    matched_expected = sum(called * actual / count for count, actual, called, _ in by_date.values())
    return {
        "eligible_count": len(events), "actual_move_count": actual_count,
        "alert_count": calls, "hit_count": hits, "precision": hits / calls if calls else None,
        "distinct_alerted_items": len(alerted),
        "recall": hits / actual_count if actual_count else None,
        "date_matched_base_rate": matched_expected / calls if calls else None,
        "decision_dates_with_alerts": sum(called > 0 for _, _, called, _ in by_date.values()),
        "decision_dates_beating_base_rate": sum(hit * count > called * actual for count, actual, called, hit
                                                in by_date.values()),
    }


def skill_by_origin(rows, selected):
    grouped = {}
    for row in rows:
        grouped.setdefault(row.origin, []).append(row)
    results = []
    for origin, observations in sorted(grouped.items()):
        error = score(observations, selected)["mean_absolute_log_error"]
        baseline = score(observations, "last_quote")["mean_absolute_log_error"]
        results.append({
            "origin": origin.isoformat(), "count": len(observations),
            "selected_error": error, "baseline_error": baseline,
            "skill": 1 - error / baseline if baseline else None,
        })
    return results


def interval_factor(rows, name):
    if len(rows) < MIN_INTERVAL_CASES or len({row.origin for row in rows}) < 3:
        return None
    errors = sorted(absolute_log_error(row.candidates[name], row.actual) for row in rows)
    index = ceil((len(errors) + 1) * TARGET_COVERAGE) - 1
    return exp(errors[index])


def interval_score_ratio(predicted, actual, factor):
    low, high = predicted / factor, predicted * factor
    miss = max(low - actual, actual - high, 0)
    return (high - low + 2 * miss / (1 - TARGET_COVERAGE)) / actual


def empirical_band(calibration, test):
    if len(calibration) < MIN_INTERVAL_CASES or len({row.origin for row in calibration}) < 3:
        return None
    ratios = sorted(row.actual / row.candidates["last_quote"] for row in calibration)
    # Calculate the two residual quantiles separately so a large downside tail
    # does not force an equally wide upside, or vice versa.
    tail = (1 - TARGET_COVERAGE) / 2
    size = len(ratios)
    low = ratios[max(0, floor((size + 1) * tail + 1e-12) - 1)]
    high = ratios[min(size - 1, ceil((size + 1) * (1 - tail) - 1e-12) - 1)]
    realized = [row.actual / row.candidates["last_quote"] for row in test]
    below = sum(ratio < low for ratio in realized)
    above = sum(ratio > high for ratio in realized)
    return {
        "nominal_coverage": TARGET_COVERAGE, "lower_factor": low, "upper_factor": high,
        "coverage": (len(realized) - below - above) / len(realized) if realized else None,
        "below_band_count": below, "above_band_count": above,
    }


def evaluate_splits(development, calibration, test):
    sample = development or calibration or test
    names = tuple(sample[0].candidates) if sample else METHODS
    development_scores = {name: score(development, name) for name in names}
    choice = "last_quote"
    if len(development) >= 20 and len({row.item_id for row in development}) >= 5:
        choice = min(names, key=lambda name: development_scores[name]["mean_absolute_log_error"])
    factor = interval_factor(calibration, choice)
    coverage = None
    if factor and test:
        coverage = sum(
            row.candidates[choice] / factor <= row.actual <= row.candidates[choice] * factor for row in test
        ) / len(test)
    test_scores = {name: score(test, name) for name in names}
    distinct_items = len({row.item_id for row in test})
    distinct_dates = len({row.origin for row in test})
    support = len(test) >= MIN_TEST_CASES and distinct_items >= MIN_TEST_ITEMS and distinct_dates >= MIN_TEST_DATES
    skill = None
    baseline = test_scores["last_quote"]
    if baseline and baseline["mean_absolute_log_error"] > 0:
        skill = 1 - test_scores[choice]["mean_absolute_log_error"] / baseline["mean_absolute_log_error"]
    status = "insufficient_holdout"
    if support:
        if not beats_baseline(test_scores, choice):
            status = "baseline_not_beaten"
        elif coverage is None or coverage < MIN_OBSERVED_COVERAGE:
            status = "interval_undercoverage"
        else:
            status = "historical_improvement"
    return {
        "counts": {name: len(split) for name, split in zip(
            ("development", "calibration", "test"), (development, calibration, test),
        )},
        "distinct_test_items": distinct_items,
        "distinct_test_dates": distinct_dates,
        "selected_on_development": choice,
        "development_scores": development_scores,
        "test_scores": test_scores, "skill_vs_last_quote": skill,
        "test_skill_by_origin": skill_by_origin(test, choice),
        "status": status,
        "interval": {"factor": factor, "nominal_coverage": TARGET_COVERAGE, "test_coverage": coverage},
        "asymmetric_last_quote_band": empirical_band(calibration, test),
    }


def cohort_report(rows, days):
    # 365-day labels need at least a full year between split cutoffs.
    development_end = DEVELOPMENT_END - timedelta(days=365) if days == 365 else DEVELOPMENT_END
    return {
        "development_end": development_end.isoformat(), "calibration_end": CALIBRATION_END.isoformat(),
        **evaluate_splits(*split_cases(rows, development_end, CALIBRATION_END)),
    }


def benchmark(market, days, *, require_bracket=True, max_age=45):
    rows = market.cases(days, require_bracket=require_bracket, max_age=max_age)
    return {
        "days": days, "requires_chart_to_reach_target": require_bracket,
        "max_quote_age_days": max_age,
        "cohorts": {
            cohort: cohort_report([row for row in rows if cohort == "all" or row.cohort == cohort], days)
            for cohort in ("all", "young_event", "other")
        },
    }


def rolling_benchmark(market, days, *, max_age=45):
    rows = market.cases(days, max_age=max_age)
    reports = []
    for year in range(2023, market.as_of.year + 1):
        cutoff = date(year, 1, 1)
        until = date(year + 1, 1, 1)
        calibration_start = cutoff - timedelta(days=max(365, days * 2))
        development = [row for row in rows if row.outcome_known_before(calibration_start)]
        calibration = [row for row in rows if row.origin >= calibration_start
                       and row.outcome_known_before(cutoff)]
        test = [row for row in rows if cutoff <= row.origin < until]
        if not test:
            continue
        # Report annual folds independently to expose market-regime dependence.
        for cohort in ("young_event", "other"):
            reports.append({
                "origin_year": year, "cohort": cohort,
                **evaluate_splits(*(
                    [row for row in split if row.cohort == cohort] for split in (development, calibration, test)
                )),
            })
    return {"days": days, "max_quote_age_days": max_age, "folds": reports}


def release_age_benchmark(market, days, *, max_age=45):
    horizon = timedelta(days=days)
    groups = []
    methods = ("last_quote", "damped_event_peers", "annual_acquisition_peers") if days == 365 else (
        "last_quote", "damped_event_peers",
    )
    for age in RELEASE_AGES:
        rows = []
        for item_id, event in market.events.events.items():
            series = market.series.get(item_id)
            if not series or not market.events.has_launch_history(event):
                continue
            origin = series.dates[0] + timedelta(days=age)
            target = origin + horizon
            if target > market.as_of:
                continue
            start, actual = series.quote(origin, max_age=max_age), series.outcome(target, max_age=max_age)
            if start is not None and actual is not None:
                rows.append(ForecastCase(
                    item_id, origin, target, "young_event", actual, market.candidates(item_id, origin, days, start),
                    outcome_available_on=series.coverage_date(target, market.as_of),
                ))
        # Each age gives one observation per item. A separate cohort by release
        # event shows whether the same batch of releases drove the result.
        event_groups = {}
        for row in rows:
            event = market.events.events[row.item_id]
            event_groups.setdefault((event.year, event.event), []).append(row)
        high_tier = [row for row in rows if market.events.events[row.item_id].method == "high-tier reward"]
        groups.append({
            "days_since_first_quote": age,
            "event_count": len(event_groups),
            "evaluation": cohort_report(rows, days),
            "reference_scores": {method: score(rows, method) for method in methods},
            "high_tier_rewards": {"count": len(high_tier), "scores": {
                method: score(high_tier, method) for method in methods
            }},
            "events": [
                {"event": name, "release_year": year, "count": len(group), "scores": {
                    method: score(group, method) for method in methods
                }}
                for (year, name), group in sorted(event_groups.items())
            ],
        })
    return {"days": days, "max_quote_age_days": max_age, "release_ages": groups}


def annual_mature_trend_benchmark(market, *, max_age=45):
    """Replay the fixed 180-day trend only where its lookback was available."""
    rows = [
        row for row in market.cases(365, max_age=max_age)
        if market.series[row.item_id].quote(row.origin - timedelta(days=180)) is not None
    ]
    folds = []
    for year in sorted({row.origin.year for row in rows if row.origin.year >= 2023}):
        cutoff = date(year, 1, 1)
        calibration = annual_calibration_cases(rows, cutoff)
        test = [row for row in rows if row.origin.year == year]
        scores = {}
        for name in ("last_quote", "damped_180d", "damped_30d"):
            factor = interval_factor(calibration, name)
            scores[name] = {
                **score(test, name), "interval_factor": factor,
                "interval_coverage": sum(
                    row.candidates[name] / factor <= row.actual <= row.candidates[name] * factor for row in test
                ) / len(test) if factor else None,
            }
        folds.append({
            "origin_year": year, "calibration_count": len(calibration), "test_count": len(test),
            "distinct_items": len({row.item_id for row in test}), "distinct_dates": len({row.origin for row in test}),
            "scores": scores,
            "trend_alerts": [directional_alerts(test, "damped_180d", threshold)
                             for threshold in (0.1, -0.1, 0.25, -0.25)],
        })
    return {"days": 365, "required_lookback_days": 180, "nominal_coverage": TARGET_COVERAGE, "folds": folds}


def annual_calibration_cases(rows, cutoff, lookback=None):
    # The chart needs a point at or beyond the target to establish coverage.
    # A point added on or after the decision date could not establish it then.
    return [
        row for row in rows if row.outcome_known_before(cutoff)
        and (lookback is None or (row.outcome_available_on or row.target) >= cutoff - lookback)
    ]


def forecast_validation(market, days, quote_archive=None):
    return (
        benchmark(market, days)["cohorts"],
        archive_benchmark(market, quote_archive, days)["cohorts"] if quote_archive else {},
    )


def forecast_origin(market, quote_date):
    quote_date = quote_date or market.as_of
    if quote_date < market.as_of or quote_date > datetime.now(timezone.utc).date():
        raise ValueError("The requested archive quote date must be between the snapshot date and today UTC.")
    return quote_date


def reference_forecast(market, item_id, days, *, quote_archive=None, evaluation=None, current_observed=None,
                       quote_date=None):
    if days not in HORIZONS:
        raise ValueError(f"Use a horizon of {', '.join(map(str, HORIZONS))} days.")
    quote_date = forecast_origin(market, quote_date)
    if current_observed is None and quote_archive:
        current_observed, _ = read_quote_archive(quote_archive, market.items.values(), quote_date)
    series = market.series.get(item_id)
    chart_quote = series.quote(quote_date) if series else None
    quote = current_observed.get(item_id, {}).get(quote_date) if current_observed else None
    if quote_date > market.as_of and quote is None:
        raise ValueError("The tracker has no exact quote for this item on the requested date.")
    quote_source = "exact_daily_archive" if quote else "value_chart"
    quote = quote or chart_quote
    if not series or not quote:
        raise ValueError("This item has no recent standard-unit chart quote to forecast.")
    cohort = market.cohort(item_id, quote_date)
    charts, exact = evaluation if evaluation is not None else forecast_validation(market, days, quote_archive)
    validation = charts[cohort]
    choice = validation["selected_on_development"]
    feature_date = quote_date - timedelta(days=1) if quote_source == "exact_daily_archive" else quote_date
    predictions = market.candidates(item_id, feature_date, days, quote)
    center = predictions[choice]
    factor = validation["interval"]["factor"]
    asymmetric = validation.get("asymmetric_last_quote_band")
    status = validation["status"]
    external = exact.get(cohort)
    if status == "historical_improvement":
        if not quote_archive:
            status = "archive_confirmation_missing"
        elif not external or external["count"] < MIN_TEST_CASES or (
            external["distinct_items"] < MIN_TEST_ITEMS or len(external["decision_dates"]) < MIN_TEST_DATES
        ):
            status = "archive_support_insufficient"
        elif not beats_baseline(external["scores"], choice):
            status = "archive_baseline_not_beaten"
        elif external["interval"]["coverage"][choice] is None or (
            external["interval"]["coverage"][choice] < MIN_OBSERVED_COVERAGE
        ):
            status = "archive_interval_undercoverage"
    return {
        "item_id": item_id,
        "origin": quote_date.isoformat(),
        "target": (quote_date + timedelta(days=days)).isoformat(),
        "days": days,
        "cohort": cohort,
        "listed_value": market.items[item_id].get("value"),
        "chart_quote": chart_quote,
        "chart_date": series.dates[-1].isoformat(),
        "starting_quote": quote, "starting_quote_source": quote_source,
        "recent_chart_path": series.recent_path(quote_date),
        "status": status,
        "validated_point": center if status == "historical_improvement" else None,
        "reference_estimates": predictions,
        "historical_error_band": {
            "low": center / factor, "high": center * factor, "method": choice,
            "nominal_coverage": TARGET_COVERAGE, "test_coverage": validation["interval"]["test_coverage"],
        } if factor else None,
        "asymmetric_quote_range": {
            "low": quote * asymmetric["lower_factor"], "high": quote * asymmetric["upper_factor"],
            "nominal_coverage": asymmetric["nominal_coverage"], "chart_coverage": asymmetric["coverage"],
            "archive_coverage": (external["interval"]["asymmetric_last_quote_band"] or {}).get("coverage")
            if external else None,
        } if asymmetric else None,
        "validation": validation, "exact_quote_validation": external,
        "cross_list_evidence": market.changes.evidence(item_id, quote_date) if market.changes else None,
        "official_event_timing": market.event_timing(item_id, quote_date),
        "annual_acquisition_peer_evidence": market.annual_acquisition_signal(item_id, feature_date) if days == 365 else None,
    }


def beats_baseline(scores, choice):
    selected, baseline = scores[choice], scores["last_quote"]
    return (
        baseline["mean_absolute_log_error"] > 0
        and selected["mean_absolute_log_error"] <= (1 - MIN_SKILL) * baseline["mean_absolute_log_error"]
        and selected["date_balanced_mean_absolute_log_error"] < baseline["date_balanced_mean_absolute_log_error"]
    )


def archive_benchmark(market, path, days):
    daily, skipped = read_quote_archive(path, market.items.values(), market.as_of)
    horizon = timedelta(days=days)
    rows = []
    anchor = min((min(observed) for observed in daily.values()), default=market.as_of)
    for item_id, observed in daily.items():
        if item_id not in market.series:
            continue
        origin = min(observed)
        # Use a fixed shared origin grid so a single busy weekend is not
        # multiplied by different start dates across items.
        origin = anchor + STRIDE * max(0, ceil((origin - anchor) / STRIDE))
        while origin + horizon <= market.as_of:
            current, actual = observed.get(origin), observed.get(origin + horizon)
            if current and actual:
                # Charts carry source-local dates without an offset. Restrict
                # feature history to yesterday to avoid look-ahead into UTC day end.
                features_at = origin - timedelta(days=1)
                rows.append(ForecastCase(
                    item_id, origin, origin + horizon, market.cohort(item_id, origin), actual,
                    market.candidates(item_id, features_at, days, current),
                ))
            origin += STRIDE
    calibration_source = market.cases(days)
    return {
        "days": days, "quote_archive": str(path), "matched_items": len(daily), "skipped": skipped,
        "cohorts": {
            cohort: {
                "count": len(selected), "distinct_items": len({row.item_id for row in selected}),
                "decision_dates": sorted({row.origin.isoformat() for row in selected}),
                "scores": {name: score(selected, name) for name in selected[0].candidates} if selected else {},
                "interval": archive_interval(selected, calibration_source, cohort, days),
            }
            for cohort in ("all", "young_event", "other")
            if (selected := [row for row in rows if cohort == "all" or row.cohort == cohort])
        },
    }


def archive_interval(selected, chart_cases, cohort, days):
    boundary = min(row.origin for row in selected)
    development_end = DEVELOPMENT_END - timedelta(days=365) if days == 365 else DEVELOPMENT_END
    calibration = [
        row for row in chart_cases if row.origin >= development_end
        and row.outcome_known_before(min(boundary, CALIBRATION_END)) and (cohort == "all" or row.cohort == cohort)
    ]
    factors = {name: interval_factor(calibration, name) for name in selected[0].candidates}
    return {
        "calibration_count": len(calibration),
        "asymmetric_last_quote_band": empirical_band(calibration, selected),
        "coverage": {
            name: sum(
                row.candidates[name] / factor <= row.actual <= row.candidates[name] * factor
                for row in selected
            ) / len(selected) if factor else None
            for name, factor in factors.items()
        },
    }


def archive_quote_audit(market, path):
    daily, skipped = read_quote_archive(path, market.items.values(), market.as_of)
    counts = {"exact": 0, "different": 0, "chart_unavailable": 0}
    differences = []
    previous_matches = 0
    for item_id, observed in daily.items():
        series = market.series.get(item_id)
        for day, actual in observed.items():
            if actual is None:
                continue
            quote = series.quote(day) if series else None
            if quote is None:
                counts["chart_unavailable"] += 1
            elif quote == actual:
                counts["exact"] += 1
            else:
                counts["different"] += 1
                differences.append(abs(quote / actual - 1))
                previous_matches += series.quote(day - timedelta(days=1)) == actual
    return {
        "quote_archive": str(path), "matched_items": len(daily), "skipped": skipped, "counts": counts,
        "median_relative_difference_when_different": median(differences) if differences else None,
        "different_but_prior_chart_day_matches": previous_matches,
    }


def archive_native_benchmark(market, path, days):
    """Check rules that use historical demand and stability recorded on the day."""
    daily, skipped = read_quote_archive(path, market.items.values(), market.as_of, metadata=True)
    horizon = timedelta(days=days)
    dates = sorted({day for observed in daily.values() for day in observed})
    if not dates:
        return {"days": days, "matched_items": 0, "skipped": skipped, "origins": [], "scores": {}}
    # Weekly origins share outcomes, especially at 90 days. Show separate date
    # scores so the count of item forecasts cannot stand in for independent dates.
    rows = []
    for item_id, observed in daily.items():
        for origin in dates[::ARCHIVE_STRIDE]:
            current = observed.get(origin, {})
            actual = observed.get(origin + horizon, {}).get("value")
            value = current.get("value")
            if not value or not actual:
                continue
            past = observed.get(origin - timedelta(days=28), {})
            previous = past.get("value")
            factor = bounded_factor(value / previous) if previous else 1.0
            trend = value * factor ** min(days / 90, 1)
            demand, old_demand = current["demand"], past.get("demand")
            demand_change = demand - old_demand if demand is not None and old_demand is not None else 0
            confirms = demand_change * (trend - value) > 0
            stability = (current["stability"] or "").casefold()
            agrees_with_stability = (
                trend > value and stability in {"doing well", "overpaid for", "rising"}
            ) or (
                trend < value and stability in {"underpaid for", "decreasing"}
            )
            adjustment = 1.05 ** max(-2, min(2, demand_change))
            rows.append(ForecastCase(
                item_id, origin, origin + horizon, "archive", actual, {
                    "last_quote": value,
                    "archive_damped_28d": trend,
                    "demand_change": value * adjustment,
                    "trend_confirmed_by_demand": trend if confirms else value,
                    "trend_confirmed_by_stability": trend if agrees_with_stability else value,
                },
            ))
    names = tuple(rows[0].candidates) if rows else ()
    origins = sorted({row.origin for row in rows})
    by_origin = []
    for origin in origins:
        at_date = [row for row in rows if row.origin == origin]
        by_origin.append({
            "date": origin.isoformat(), "count": len(at_date),
            "scores": {name: score(at_date, name) for name in names},
        })
    return {
        "days": days, "matched_items": len(daily), "skipped": skipped, "case_count": len(rows),
        "distinct_items": len({row.item_id for row in rows}),
        "scores": {name: score(rows, name) for name in names},
        "origins": by_origin,
        "changed_quote_cases": sum(row.candidates["last_quote"] != row.actual for row in rows),
    }


def archive_watch_benchmark(market, path, days, *, limit=5, minimum_value=25):
    """Replay seasonal, momentum, and recent-update shortlists on exact quotes."""
    daily, skipped = read_quote_archive(path, market.items.values(), datetime.now(timezone.utc).date(), metadata=True)
    dates = sorted({day for observed in daily.values() for day in observed})
    horizon = timedelta(days=days)
    methods = ("seasonal", "momentum", "recent_update")
    choices = {name: [] for name in methods}
    missing = dict.fromkeys(methods, 0)
    baseline = []
    established = []
    established_lows = []
    cross_list_rows = []
    origin_dates = []
    for origin in dates[::ARCHIVE_STRIDE]:
        target = origin + horizon
        if target > dates[-1] or origin > market.as_of:
            break
        origin_dates.append(origin)
        feature_date = origin - timedelta(days=1)
        prior_window = market.changes.recent_window(origin) if market.changes else None
        candidates = {name: [] for name in methods}
        for item_id, observed in daily.items():
            entry = observed.get(origin, {})
            current, demand = entry.get("value"), entry.get("demand")
            if current is None or current < minimum_value or demand is None or demand < 3:
                continue
            series = market.series.get(item_id)
            actual = observed.get(target, {}).get("value")
            if actual is not None:
                baseline.append((origin, item_id, current, actual))
                if series is not None and market.cohort(item_id, origin) == "other":
                    estimates = market.candidates(item_id, feature_date, days, current)
                    established.append(ForecastCase(
                        item_id, origin, target, "other", actual, estimates,
                    ))
                    first_revision = market.changes.first_value_revision.get(item_id) if prior_window else None
                    if first_revision and first_revision < origin:
                        alternate = market.changes.direction_between(item_id, *prior_window)
                        prior_cut = alternate is not None and alternate["net_value_direction"] == -1
                        cross_list_rows.append((
                            origin, item_id, moved_at_least(estimates["damped_30d"], current, -MEANINGFUL_MOVE),
                            moved_at_least(actual, current, -MEANINGFUL_MOVE), prior_cut,
                        ))
                    window = [observed.get(origin + timedelta(days=offset), {}).get("value")
                              for offset in range(days + 1)]
                    if all(quote is not None for quote in window):
                        established_lows.append(ForecastCase(item_id, origin, target, "other", min(window), estimates))
            if history := market.events.histories.get(item_id):
                signal = market.events.signal(item_id, feature_date, days)
                if signal and signal.supports_watch(history.recent_change(feature_date)):
                    candidates["seasonal"].append((signal.change, item_id, current, actual))
            prior = series.quote(feature_date - timedelta(days=90)) if series else None
            if prior and moved_at_least(current, prior, 0.05):
                candidates["momentum"].append((current / prior - 1, item_id, current, actual))
            yesterday = observed.get(feature_date, {}).get("value")
            if yesterday and moved_at_least(current, yesterday, 0.05):
                candidates["recent_update"].append((current / yesterday - 1, item_id, current, actual))
        for name, group in candidates.items():
            for _, item_id, start, actual in sorted(group, key=lambda row: (-row[0], row[1]))[:limit]:
                if actual is None:
                    missing[name] += 1
                else:
                    choices[name].append((origin, item_id, start, actual))

    def summarize(rows):
        return {
            "count": len(rows), "distinct_items": len({item_id for _, item_id, _, _ in rows}),
            "distinct_decision_dates": len({origin for origin, _, _, _ in rows}),
            "gained_10_pct_count": sum(moved_at_least(actual, start, MEANINGFUL_MOVE) for _, _, start, actual in rows),
            "lost_10_pct_count": sum(moved_at_least(actual, start, -MEANINGFUL_MOVE) for _, _, start, actual in rows),
        }

    # Each phase skips enough weekly origins to avoid overlapping outcomes.
    # Results across phases are a sensitivity check on the same archive.
    spacing = ceil(days / ARCHIVE_STRIDE)
    phases = []
    for phase in range(min(spacing, len(origin_dates))):
        dates_in_phase = origin_dates[phase::spacing]
        phase_rows = [row for row in established if row.origin in dates_in_phase]
        phases.append({
            "decision_dates": [origin.isoformat() for origin in dates_in_phase],
            **directional_alerts(phase_rows, "damped_30d", -MEANINGFUL_MOVE, first_per_item=True),
        })

    return {
        "days": days, "minimum_value": minimum_value, "minimum_demand": 3, "limit_per_date": limit,
        "source": "exact_daily_archive", "quote_archive": str(path), "skipped": skipped,
        "eligible": summarize(baseline),
        "rules": {name: {**summarize(rows), "outcome_unavailable": missing[name]} for name, rows in choices.items()},
        "established_item_alerts": {
            method: [directional_alerts(established, method, threshold) for threshold in (0.1, -0.1)]
            for method in ("damped_30d", "damped_180d", "damped_market_relative", "damped_event_peers")
        },
        "damped_30d_downside_sensitivity": {
            "first_alert_per_item": directional_alerts(established, "damped_30d", -MEANINGFUL_MOVE, first_per_item=True),
            "nonoverlapping_first_alert_phases": phases,
            "interim_low_first_alert_per_item": directional_alerts(
                established_lows, "damped_30d", -MEANINGFUL_MOVE, first_per_item=True,
            ),
        },
        "prior_30_day_revision_comparison": downside_by_prior_revision(cross_list_rows) if market.changes else None,
    }


def downside_by_prior_revision(rows):
    chart_events = [event[:4] for event in rows]
    list_events = [(origin, item_id, prior_cut, cut) for origin, item_id, _, cut, prior_cut in rows]
    return {
        "list_only": score_directional_events(list_events, first_per_item=True),
        "chart_only": score_directional_events(chart_events, first_per_item=True),
        "prior_net_cut": score_directional_events(
            [event[:4] for event in rows if event[4]], first_per_item=True,
        ),
        "no_prior_net_cut": score_directional_events(
            [event[:4] for event in rows if not event[4]], first_per_item=True,
        ),
    }


def cross_list_downside_benchmark(market, changes, days, minimum_value):
    """Measure net recorded cuts, including windows without any revisions."""
    horizon = timedelta(days=days)
    end = changes.sessions[-1]
    origins = {}
    for day in changes.sessions:
        week = (day - changes.sessions[0]).days // ARCHIVE_STRIDE
        origins.setdefault(week, day)
    by_year = {}
    by_prior_revision = {}
    for origin in origins.values():
        target = origin + horizon
        if target > end or origin > market.as_of:
            break
        feature_date = origin - timedelta(days=1)
        prior_window = changes.recent_window(origin)
        for item_id, series in market.series.items():
            first_revision = changes.first_value_revision.get(item_id)
            if not first_revision or first_revision >= origin or market.cohort(item_id, feature_date) != "other":
                continue
            current = series.quote(feature_date)
            if current is None or current < minimum_value:
                continue
            estimate = market.candidates(item_id, feature_date, days, current)["damped_30d"]
            observed = changes.direction_between(item_id, origin + timedelta(days=1), target)
            cut = observed is not None and observed["net_value_direction"] == -1
            alert = moved_at_least(estimate, current, -MEANINGFUL_MOVE)
            event = origin, item_id, alert, cut
            by_year.setdefault(origin.year, []).append(event)
            if prior_window is not None:
                prior = changes.direction_between(item_id, *prior_window)
                prior_cut = prior is not None and prior["net_value_direction"] == -1
                by_prior_revision.setdefault(origin.year, []).append((*event, prior_cut))

    events_by_week = {}
    for events in by_year.values():
        for event in events:
            week = (event[0] - changes.sessions[0]).days // ARCHIVE_STRIDE
            events_by_week.setdefault(week, []).append(event)
    # A first session can fall anywhere within its week. Leave one extra
    # week between starts to keep outcome windows in each phase disjoint.
    spacing = ceil(days / ARCHIVE_STRIDE) + 1
    phases = []
    for phase in range(spacing):
        events = [event for week, rows in events_by_week.items() if week % spacing == phase for event in rows]
        if events:
            phases.append({
                "decision_dates": sorted({event[0].isoformat() for event in events}),
                **score_directional_events(events, first_per_item=True),
            })

    return {
        "rule": "damped_30d", "alert_threshold_pct": -MEANINGFUL_MOVE * 100,
        "cohort": "other", "outcome": "negative net recorded value revisions after the origin date",
        "nonoverlapping_origin_phases": phases,
        "by_origin_year": {
            year: {
                "all_alerts": score_directional_events(events),
                "first_alert_per_item": score_directional_events(events, first_per_item=True),
            } for year, events in by_year.items()
        },
        "prior_30_day_revision_comparison": {
            year: downside_by_prior_revision(rows) for year, rows in by_prior_revision.items()
        },
    }


def cross_list_direction_benchmark(market, changes, days, *, minimum_value=25):
    """Check directional alerts against a different value team's dated revisions."""
    horizon = timedelta(days=days)
    methods = (
        "damped_30d", "damped_180d", "recent_median", "event_peers", "damped_event_peers", "damped_market_relative",
    )
    cohorts = {cohort: [] for cohort in ("young_event", "other")}
    for first_revision_date in changes.sessions[::4]:
        origin = first_revision_date - timedelta(days=1)
        target = origin + horizon
        if target > changes.sessions[-1] or origin > market.as_of:
            break
        for item_id, series in market.series.items():
            if item_id not in changes.changes:
                continue
            current = series.quote(origin)
            if current is None or current < minimum_value:
                continue
            observed = changes.direction_between(item_id, first_revision_date, target)
            if not observed or not observed["value_updates"]:
                continue
            estimates = market.candidates(item_id, origin, days, current)
            alerts = tuple(name for name in methods if moved_at_least(estimates[name], current, MEANINGFUL_MOVE))
            cohorts[market.cohort(item_id, origin)].append((origin, item_id, observed["net_value_direction"], alerts))

    def summarize(rows):
        up = sum(direction == 1 for _, _, direction, _ in rows)
        down = sum(direction == -1 for _, _, direction, _ in rows)
        return {
            "count": len(rows), "positive_revisions": up, "negative_revisions": down, "flat_net": len(rows) - up - down,
            "distinct_items": len({item_id for _, item_id, _, _ in rows}),
            "decision_dates": len({origin for origin, _, _, _ in rows}),
        }

    return {
        "days": days, "minimum_start_quote": minimum_value, "alert_threshold_pct": MEANINGFUL_MOVE * 100,
        "target_source": "MM2Values.com recent changes", "coverage_start": changes.sessions[0].isoformat(),
        "coverage_end": changes.sessions[-1].isoformat(),
        "established_item_downside": cross_list_downside_benchmark(market, changes, days, minimum_value),
        "cohorts": {
            cohort: {"with_value_revision": summarize(rows), "alerts": {
                method: summarize([row for row in rows if method in row[3]]) for method in methods
            }} for cohort, rows in cohorts.items()
        },
    }


def capture_benchmark(market, capture_path, quote_archive, days, tolerance, *, additional_captures=()):
    """Use contemporaneous archived category quotes for origins and outcomes."""
    payload = json.loads(capture_path.read_text(encoding="utf-8"))
    if payload.get("source") != "Internet Archive":
        raise ValueError("Expected category captures from wayback_quotes.py.")
    starts = {}
    category_tracker = {}
    for path in (capture_path, *additional_captures):
        document = payload if path == capture_path else json.loads(path.read_bytes())
        source = document.get("source")
        if source == "Category-qualified tracker snapshots":
            collection = category_tracker
        elif source in ("Internet Archive", "Manually transcribed Supreme Values snapshots"):
            collection = starts
        else:
            raise ValueError(f"Unexpected category capture source in {path}.")
        for capture in document["captures"].values():
            timestamp = datetime.fromisoformat(capture["captured_at"])
            origin = timestamp.astimezone(timezone.utc).date() if timestamp.tzinfo is not None else timestamp.date()
            for item_id, quote in capture["quotes"].items():
                value = quote["value"]
                if type(value) not in (int, float) or not isfinite(value) or value < 1:
                    continue
                observed = collection.setdefault(item_id, {})
                if origin in observed and observed[origin] != value:
                    raise ValueError(f"Conflicting category captures for {item_id} on {origin}.")
                observed[origin] = value
    today = datetime.now(timezone.utc).date()
    daily, skipped = read_quote_archive(quote_archive, market.items.values(), today)
    outcome_through = max(
        (day for source in (daily, category_tracker, starts) for quotes in source.values()
         for day in quotes if day <= today),
        default=None,
    )
    rows = []
    coverage_by_origin = {}
    endpoints = {"daily_tracker": 0, "dated_category_capture": 0}
    if category_tracker:
        endpoints["category_qualified_tracker"] = 0
    horizon = timedelta(days=days)
    for item_id, initial_quotes in starts.items():
        if item_id not in market.series:
            continue
        archive_quotes = daily.get(item_id, {})
        qualified = category_tracker.get(item_id, {})
        for origin, current in initial_quotes.items():
            target = origin + horizon
            if origin > market.as_of or origin > today:
                continue
            coverage = coverage_by_origin.setdefault(origin, {
                "origin": origin.isoformat(), "target": target.isoformat(),
                "eligible_items": 0, "scored": 0, "exact_scored": 0, "pending": 0, "outcome_unavailable": 0,
            })
            coverage["eligible_items"] += 1
            outcome = None
            for offset in range(tolerance + 1):
                for day in (target - timedelta(days=offset), target + timedelta(days=offset)):
                    if day <= origin or outcome_through is None or day > outcome_through:
                        continue
                    if actual := archive_quotes.get(day):
                        outcome = day, actual, "daily_tracker"
                    elif actual := qualified.get(day):
                        outcome = day, actual, "category_qualified_tracker"
                    elif actual := initial_quotes.get(day):
                        outcome = day, actual, "dated_category_capture"
                    if outcome:
                        break
                if outcome:
                    break
            if outcome:
                actual_date, actual, source = outcome
                coverage["scored"] += 1
                coverage["exact_scored"] += actual_date == target
                endpoints[source] += 1
                rows.append(ForecastCase(
                    item_id, origin, actual_date, market.cohort(item_id, origin), actual,
                    market.candidates(item_id, origin - timedelta(days=1), days, current),
                ))
            elif outcome_through is None or target + timedelta(days=tolerance) > outcome_through:
                coverage["pending"] += 1
            else:
                coverage["outcome_unavailable"] += 1
    names = tuple(rows[0].candidates) if rows else ()

    def scored_cohort(observations):
        applied = {}
        for name in names:
            if name == "last_quote":
                continue
            changed = [
                row for row in observations
                if not isclose(row.candidates[name], row.candidates["last_quote"], rel_tol=1e-12)
            ]
            if changed:
                applied[name] = {
                    "count": len(changed), "distinct_items": len({row.item_id for row in changed}),
                    "decision_dates": len({row.origin for row in changed}),
                    "candidate": score(changed, name), "last_quote": score(changed, "last_quote"),
                }
        return {
            "count": len(observations), "distinct_items": len({row.item_id for row in observations}),
            "decision_dates": sorted({row.origin.isoformat() for row in observations}),
            "scores": {name: score(observations, name) for name in names}, "when_rule_changes_quote": applied,
        }

    release_groups = {}
    for row in rows:
        if row.cohort == "young_event":
            event = market.events.events[row.item_id]
            release_groups.setdefault((event.year, event.event), []).append(row)

    annual_ranges = {}
    annual_alerts = []
    if days == 365 and rows:
        chart_cases = [row for row in market.cases(365)
                       if market.series[row.item_id].quote(row.origin - timedelta(days=180)) is not None]
        range_rows = [row for row in rows if market.series[row.item_id].quote(row.origin - timedelta(days=181))
                      is not None]
        annual_alerts = [directional_alerts(range_rows, "damped_180d", threshold)
                         for threshold in (0.1, -0.1, 0.25, -0.25)]
        origins = {row.origin for row in range_rows}
        for label, lookback in (("all_prior_outcomes", None), ("prior_365_days", timedelta(days=365))):
            scores = {}
            calibration = {origin: annual_calibration_cases(chart_cases, origin, lookback) for origin in origins}
            for name in ("last_quote", "damped_180d"):
                factors = {
                    origin: interval_factor(group, name) for origin, group in calibration.items()
                }
                pairs = [(row, factors[row.origin]) for row in range_rows if factors[row.origin] is not None]
                if not pairs:
                    continue
                covered = sum(row.candidates[name] / factor <= row.actual <= row.candidates[name] * factor
                              for row, factor in pairs)
                scores[name] = {
                    "count": len(pairs), "nominal_coverage": TARGET_COVERAGE, "coverage": covered / len(pairs),
                    "median_high_to_low_ratio": median(factor ** 2 for _, factor in pairs),
                    "mean_interval_score_over_actual": sum(
                        interval_score_ratio(row.candidates[name], row.actual, factor) for row, factor in pairs
                    ) / len(pairs),
                }
            annual_ranges[label] = scores

    return {
        "days": days, "outcome_tolerance_days": tolerance, "skipped_archive_items": skipped,
        "outcome_source_through": outcome_through.isoformat() if outcome_through else None,
        "coverage_by_origin": [coverage_by_origin[origin] for origin in sorted(coverage_by_origin)],
        "endpoint_sources": endpoints,
        "cases": len(rows), "distinct_items": len({row.item_id for row in rows}),
        "decision_dates": sorted({row.origin.isoformat() for row in rows}),
        "actual_horizons": sorted({(row.target - row.origin).days for row in rows}),
        "scores": {name: score(rows, name) for name in names},
        "by_date": [
            {"origin": day.isoformat(), "count": len(selected), "scores": {name: score(selected, name) for name in names}}
            for day in sorted({row.origin for row in rows})
            if (selected := [row for row in rows if row.origin == day])
        ],
        "young_event_release_groups": [
            {"year": year, "event": event, **scored_cohort(group)}
            for (year, event), group in sorted(release_groups.items())
        ],
        "annual_mature_intervals": annual_ranges,
        "annual_mature_trend_alerts": annual_alerts,
        "cohorts": {
            cohort: scored_cohort(selected)
            for cohort in ("young_event", "other")
            if (selected := [row for row in rows if row.cohort == cohort])
        },
    }


def score_issued_forecast(issued, market, *, quote_archive=None, observed=None, archive_as_of=None):
    if issued.get("forecast_version") != 1:
        raise ValueError("Unsupported forecast record version.")
    record = issued["forecast"]
    item_id = record["item_id"]
    origin, target = (date.fromisoformat(record[key]) for key in ("origin", "target"))
    if record["days"] not in HORIZONS or (target - origin).days != record["days"]:
        raise ValueError("Forecast target does not match its horizon.")
    if timestamp := issued.get("issued_at"):
        issued_at = datetime.fromisoformat(timestamp)
        if issued_at.tzinfo is None:
            raise ValueError("Forecast issue timestamp must include a UTC offset.")
        if issued_at.astimezone(timezone.utc).date() >= target:
            return {"status": "issued_after_cutoff", "item_id": item_id, "target": target.isoformat()}
    if quote_archive and observed is None:
        observed, _ = read_quote_archive(quote_archive, market.items.values(), datetime.now(timezone.utc).date())
    if observed is not None and archive_as_of is None:
        archive_as_of = max((max(quotes) for quotes in observed.values() if quotes), default=market.as_of)
    if target > (archive_as_of or market.as_of):
        return {"status": "pending", "item_id": item_id, "target": target.isoformat()}
    if observed is not None:
        series = observed.get(item_id, {})
        actual = series.get(target)
        actual_date = target
        quotes = complete_daily_path(series, origin, target) if actual is not None else None
        path_risk = quote_path_risk(quotes) if quotes else None
    else:
        series = market.series.get(item_id)
        actual = series.outcome(target) if series else None
        actual_date = series.dates[bisect_right(series.dates, target) - 1] if actual is not None else None
        path_risk = series.downside(origin, target) if actual is not None else None
    outcome_source = "exact_daily_archive" if observed is not None else "value_chart"
    if actual is None:
        return {"status": "outcome_unavailable", "item_id": item_id, "target": target.isoformat(),
                "outcome_source": outcome_source}
    predictions = record["reference_estimates"]
    if not predictions or any(not isfinite(value) or value <= 0 for value in predictions.values()):
        raise ValueError("Forecast record contains an invalid estimate.")
    if path_risk is not None:
        low = path_risk["lowest_quote"]
        issued_start = predictions["last_quote"]
        path_risk["below_issued_start_pct"] = max(0, 1 - low / issued_start) * 100
    baseline = absolute_log_error(predictions["last_quote"], actual)
    scores = {
        name: {
            "absolute_log_error": (error := absolute_log_error(value, actual)),
            "better_than_last_quote": error < baseline,
            "within_10_pct": abs(value / actual - 1) <= 0.1,
            "upside_alert": moved_at_least(value, predictions["last_quote"], MEANINGFUL_MOVE),
            "downside_alert": moved_at_least(value, predictions["last_quote"], -MEANINGFUL_MOVE),
        }
        for name, value in predictions.items()
    }
    band = record["historical_error_band"]
    asymmetric = record.get("asymmetric_quote_range")
    return {
        "status": "scored", "item_id": item_id, "target": target.isoformat(),
        "observed_quote_date": actual_date.isoformat(), "outcome_source": outcome_source,
        "actual_quote": actual, "scores": scores, "observed_path_risk": path_risk,
        "actual_change_pct": (actual / predictions["last_quote"] - 1) * 100,
        "actual_upside_move": moved_at_least(actual, predictions["last_quote"], MEANINGFUL_MOVE),
        "actual_downside_move": moved_at_least(actual, predictions["last_quote"], -MEANINGFUL_MOVE),
        "within_historical_error_band": band["low"] <= actual <= band["high"] if band else None,
        "within_asymmetric_quote_range": asymmetric["low"] <= actual <= asymmetric["high"] if asymmetric else None,
    }


def forecast_panel(market, days, items, *, quote_archive=None, quote_date=None):
    origin = forecast_origin(market, quote_date)
    exact_required = origin > market.as_of
    if exact_required and quote_archive is None:
        raise ValueError("A later forecast panel date requires an exact quote archive.")
    evaluation = forecast_validation(market, days, quote_archive)
    observed, _ = read_quote_archive(quote_archive, market.items.values(), origin) if quote_archive else ({}, {})
    forecasts = []
    unavailable = []
    for item in items:
        item_id = item["id"]
        series = market.series.get(item_id)
        quote = observed.get(item_id, {}).get(origin)
        if series is None or (not quote and (exact_required or not series.quote(origin))):
            unavailable.append(item_id)
            continue
        result = reference_forecast(
            market, item_id, days, quote_archive=quote_archive, evaluation=evaluation, current_observed=observed,
            quote_date=origin,
        )
        result.pop("validation")
        result.pop("exact_quote_validation")
        forecasts.append(result)
    return {
        "days": days, "origin": origin.isoformat(), "forecasts": forecasts,
        "unavailable_item_ids": unavailable, "chart_validation": evaluation[0], "exact_quote_validation": evaluation[1],
    }


def score_forecast_panel(panel, market, *, quote_archive=None):
    if panel.get("panel_version") != 1:
        raise ValueError("Unsupported forecast panel version.")
    observed = None
    archive_as_of = None
    if quote_archive:
        observed, _ = read_quote_archive(quote_archive, market.items.values(), datetime.now(timezone.utc).date())
        archive_as_of = max((max(quotes) for quotes in observed.values() if quotes), default=market.as_of)
    scored = []
    counts = {"pending": 0, "outcome_unavailable": 0, "scored": 0}
    for record in panel["panel"]["forecasts"]:
        issued = {"forecast_version": 1, "forecast": record, "issued_at": panel.get("issued_at")}
        entry = score_issued_forecast(issued, market,
                                      observed=observed, archive_as_of=archive_as_of)
        status = entry["status"]
        counts[status] = counts.get(status, 0) + 1
        if entry["status"] == "scored":
            scored.append(entry)
    by_method = {}
    matched_baseline = {}
    within_10 = {}
    alert_totals = {}
    coverage_values = [entry["within_historical_error_band"] for entry in scored
                       if entry["within_historical_error_band"] is not None]
    asymmetric_values = [entry["within_asymmetric_quote_range"] for entry in scored
                         if entry["within_asymmetric_quote_range"] is not None]
    for entry in scored:
        baseline = entry["scores"]["last_quote"]["absolute_log_error"]
        for name, result in entry["scores"].items():
            by_method.setdefault(name, []).append(result["absolute_log_error"])
            matched_baseline.setdefault(name, []).append(baseline)
            within_10[name] = within_10.get(name, 0) + result["within_10_pct"]
            totals = alert_totals.setdefault(name, {"upside": [0, 0, 0], "downside": [0, 0, 0]})
            for direction, counts_for_direction in totals.items():
                called = result[f"{direction}_alert"]
                actual = entry[f"actual_{direction}_move"]
                counts_for_direction[0] += called
                counts_for_direction[1] += called and actual
                counts_for_direction[2] += actual
    errors_by_method = {name: sum(errors) / len(errors) for name, errors in by_method.items()}
    return {
        "origin": panel["panel"]["origin"], "days": panel["panel"]["days"],
        "counts": counts, "scored_items": scored,
        "historical_band_coverage": sum(coverage_values) / len(coverage_values) if coverage_values else None,
        "asymmetric_range_coverage": sum(asymmetric_values) / len(asymmetric_values) if asymmetric_values else None,
        "mean_absolute_log_error": errors_by_method,
        "within_10_pct": {name: within_10[name] / len(errors) for name, errors in by_method.items()},
        "scored_count_by_method": {name: len(errors) for name, errors in by_method.items()},
        "directional_alerts_by_method": {
            name: {
                direction: {
                    "alert_count": calls, "hit_count": hits, "actual_move_count": actual,
                    "precision": hits / calls if calls else None,
                    "base_rate": actual / len(by_method[name]),
                } for direction, (calls, hits, actual) in totals.items()
            } for name, totals in alert_totals.items()
        },
        "skill_vs_last_quote": {
            name: 1 - sum(errors) / baseline
            for name, errors in by_method.items() if (baseline := sum(matched_baseline[name])) > 0
        },
    }
