"""Audit historical Supreme Values observations from a separately captured archive."""

from collections import Counter
import csv
from datetime import date, datetime, timezone
from io import TextIOWrapper
from math import isfinite
from pathlib import PurePosixPath
from zipfile import ZipFile


def standard_value(raw):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) and value >= 1 else None


def optional_number(raw):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) else None


def utc_instant(timestamp):
    instant = datetime.fromisoformat(timestamp)
    if instant.tzinfo is None:
        raise ValueError("Archive timestamp is missing its time zone.")
    return instant.astimezone(timezone.utc)


def read_quote_archive(path, items, as_of, *, metadata=False):
    with ZipFile(path) as archive:
        by_filename = {}
        latest_names = [name for name in archive.namelist() if name.endswith("/docs/data/latest.csv")]
        if len(latest_names) != 1:
            raise ValueError("Expected one docs/data/latest.csv in the Supreme Values tracker archive.")
        latest_name = latest_names[0]
        prefix = latest_name.removesuffix("latest.csv") + "items/"
        with TextIOWrapper(archive.open(latest_name), encoding="utf-8-sig", newline="") as handle:
            latest = list(csv.DictReader(handle))
        # This tracker appends by filename alone. The filename is unsafe even
        # across two different categories when the printed name is shared.
        catalog_keys = Counter(
            row["name"].replace("/", "_").replace("\\", "_") for row in latest
        )
        for item in items:
            name = item["name"].replace("/", "_").replace("\\", "_")
            by_filename.setdefault(name, []).append(item)
        latest_keys = {(row["category"], row["name"]) for row in latest}
        daily = {}
        skipped = Counter()
        for name in archive.namelist():
            if not name.startswith(prefix) or not name.endswith(".csv"):
                continue
            stem = PurePosixPath(name).stem
            matches = by_filename.get(stem, [])
            if len(matches) != 1 or catalog_keys[stem] != 1:
                skipped["missing_or_ambiguous_name"] += 1
                continue
            item = matches[0]
            item_id = item["id"]
            if (item_id.split(":", 1)[0], item["name"]) not in latest_keys:
                skipped["category_mismatch"] += 1
                continue
            quotes = {}
            last_timestamp = None
            with TextIOWrapper(archive.open(name), encoding="utf-8-sig", newline="") as handle:
                for row in csv.DictReader(handle):
                    timestamp = utc_instant(row["timestamp"])
                    if last_timestamp is not None and timestamp < last_timestamp:
                        raise ValueError(f"Unsorted archive observations for {item_id}.")
                    last_timestamp = timestamp
                    day = timestamp.date()
                    if day <= as_of:
                        value = standard_value(row["value"])
                        quotes[day] = {
                            "value": value, "demand": optional_number(row.get("demand")),
                            "rarity": optional_number(row.get("rarity")), "stability": row.get("stability"),
                        } if metadata else value
            if quotes:
                daily[item_id] = quotes
    return daily, dict(skipped)
