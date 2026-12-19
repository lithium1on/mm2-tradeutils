"""Refresh a JSON snapshot of the Supreme Values MM2 value list."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from urllib.parse import urlencode

from botasaurus.browser import browser, Driver

from supremevalues import (
    CATEGORIES, SOURCE, add_details, parse_category, parse_item_details,
    parse_value_history, snapshot_items,
)


def default_browser_path():
    if sys.platform == "win32":
        for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            if root := os.environ.get(variable):
                path = Path(root) / "Microsoft/Edge/Application/msedge.exe"
                if path.is_file():
                    return str(path)
    return None


def load_item_page(driver, item):
    if not item.get("slug"):
        raise ValueError(f"No item page is linked for {item['id']}")
    result = driver.run_js(
        """
        return fetch(location.pathname + args)
            .then(async response => ({
                status: response.status,
                html: response.ok ? await response.text() : null
            }));
        """,
        args="?" + urlencode({"item": item["slug"]}),
        timeout=20,
    )
    if not result["html"]:
        raise ValueError(f"Item page unavailable for {item['id']} (HTTP {result['status']})")
    return parse_item_details(result["html"], item)


def cached_category_items(cached_categories, category, data, *, reuse_older_history):
    updated = data.get("last_updated_at")
    if not updated and not reuse_older_history:
        return {}
    return {
        item["id"]: item
        for snapshot in cached_categories
        if reuse_older_history or snapshot.get(category, {}).get("last_updated_at") == updated
        for item in snapshot.get(category, {}).get("items", [])
        if "value_history" in item
    }


def retain_history(item, previous):
    for field in ("value_history", "aliases", "flippability", "chance_of_rising"):
        if field in previous:
            item.setdefault(field, previous[field])


def snapshot_data(categories, complete):
    return {
        "source": SOURCE,
        "scraped_at": datetime.now(timezone.utc).isoformat(),
        "complete": complete,
        "categories": categories,
    }


def scrape(categories, *, headless, browser_path, debug_html, detail_ids, history_categories,
           cached_categories=(), checkpoint=None, reuse_older_history=False, history_details=False):
    @browser(
        headless=headless,
        chrome_executable_path=browser_path,
        wait_for_complete_page_load=False,
        output=None,
        create_error_logs=False,
        close_on_crash=True,
        raise_exception=True,
    )
    def collect(driver: Driver, requested):
        results = {}
        next_item_request = 0
        for category in requested:
            wanted = {item_id for item_id in detail_ids if item_id.startswith(f"{category}:")}
            history = category in history_categories
            try:
                driver.get(f"{SOURCE}mm2/{category}", timeout=30)
                deadline = monotonic() + 15
                while monotonic() < deadline and not driver.run_js(
                    "return Boolean(document.querySelector('.itemcolumn'));", timeout=5,
                ):
                    sleep(0.25)
                html = driver.run_js("return document.documentElement.outerHTML;", timeout=10)
                if debug_html:
                    debug_path = Path(f"data/debug/{category}.html")
                    debug_path.parent.mkdir(parents=True, exist_ok=True)
                    debug_path.write_text(html, encoding="utf-8")
                data = parse_category(html, category)
                if results:
                    first = next(iter(results.values()))
                    if (data["last_updated_at"] or data["last_updated"]) != (
                        first["last_updated_at"] or first["last_updated"]
                    ):
                        raise ValueError("Source updated during the refresh. Retry the refresh.")
                cached = cached_category_items(
                    cached_categories, category, data, reuse_older_history=reuse_older_history,
                )
                history_count = 0
                fetched_count = 0
                unavailable_count = 0
                for item in data["items"]:
                    item_id = item["id"]
                    include_details = item_id in wanted
                    if item_id in cached and not include_details:
                        retain_history(item, cached[item_id])
                        history_count += bool(item["value_history"])
                        continue
                    if not include_details and not (history and item.get("slug")):
                        continue
                    sleep(max(0, next_item_request - monotonic()))
                    next_item_request = monotonic() + 1
                    try:
                        details = load_item_page(driver, item)
                    except ValueError:
                        if include_details:
                            raise
                        unavailable_count += 1
                        item["value_history"] = []
                        continue
                    fetched_count += 1
                    item["value_history"] = parse_value_history(details)
                    history_count += bool(item["value_history"])
                    if include_details or history_details:
                        add_details(item, details)
                    if include_details:
                        wanted.remove(item_id)
                if wanted:
                    raise ValueError(f"Unknown item IDs: {', '.join(sorted(wanted))}")
                data["items"] = snapshot_items(data["items"], category)
            except Exception as exc:
                return results, f"{category}: {exc}"
            results[category] = data
            if checkpoint:
                write_snapshot(checkpoint, snapshot_data(results, False))
            history_summary = f", {history_count} with history ({fetched_count} fetched)" if history or detail_ids or cached else ""
            if unavailable_count:
                history_summary += f", {unavailable_count} charts unavailable"
            print(f"{category}: {data['item_count']} items{history_summary}", flush=True)
        return results, None

    return collect(tuple(categories))


def write_snapshot(path, snapshot):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False,
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            json.dump(snapshot, handle, indent=2, ensure_ascii=False, allow_nan=False)
            handle.write("\n")
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, help="JSON output path")
    parser.add_argument("-c", "--categories", nargs="+", choices=CATEGORIES)
    parser.add_argument("--headful", action="store_true", help="show the browser window")
    parser.add_argument("--browser-path", help="path to a Chromium browser executable")
    parser.add_argument(
        "--details", action="append", default=[], metavar="ITEM_ID",
        help="include extra details and full history for an item ID (repeatable)",
    )
    parser.add_argument(
        "--history", action="store_true",
        help="include full value history for every item with a detail page in the selected categories",
    )
    parser.add_argument(
        "--history-category", action="append", default=[], choices=CATEGORIES,
        help="include histories for a category within the snapshot (repeatable)",
    )
    parser.add_argument("--debug-html", action="store_true", help="save HTML for pages visited")
    parser.add_argument("--reuse-history-from", action="append", type=Path, default=[],
                        help="reuse histories from snapshots with matching source update timestamps (repeatable)")
    parser.add_argument("--checkpoint", type=Path, help="save completed categories here during a long run")
    args = parser.parse_args()

    categories = tuple(dict.fromkeys(args.categories)) if args.categories else CATEGORIES
    complete = set(categories) == set(CATEGORIES)
    history_categories = set(categories) if args.history else set(args.history_category)
    if history_categories.difference(categories):
        parser.error("--history-category must be included in --categories")
    for item_id in args.details:
        category, _, key = item_id.partition(":")
        if category not in categories or not key:
            parser.error(f"--details requires a category:item ID in the selected categories: {item_id}")
    output = args.output or Path("data/supremevalues.json" if complete else "data/supremevalues.partial.json")
    if args.checkpoint and args.checkpoint.resolve() == output.resolve():
        parser.error("--checkpoint must differ from --output")

    try:
        cached_categories = []
        for path in args.reuse_history_from:
            previous = json.loads(path.read_text(encoding="utf-8"))
            if previous.get("source") != SOURCE:
                raise ValueError(f"Unrecognized snapshot source in {path}")
            cached_categories.append(previous["categories"])
        results, error = scrape(
            categories,
            headless=not args.headful,
            browser_path=args.browser_path or default_browser_path(),
            debug_html=args.debug_html,
            detail_ids=args.details,
            history_categories=history_categories,
            cached_categories=cached_categories,
            checkpoint=args.checkpoint,
        )
        if error:
            raise ValueError(error)
        update_dates = {data["last_updated_at"] or data["last_updated"] for data in results.values()}
        if len(update_dates) != 1:
            raise ValueError("Source update dates differ across categories. Retry the refresh.")
        write_snapshot(output, snapshot_data(results, complete))
    except Exception as exc:
        print(f"Refresh failed: {exc}", file=sys.stderr)
        return 1

    count = sum(data["item_count"] for data in results.values())
    print(f"Wrote {count} items across {len(results)} categories to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
