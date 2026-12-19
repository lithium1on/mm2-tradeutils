"""Refresh current Supreme Values and export TradeValues.luau using saved charts."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]

from build_roblox_values import TRADE_GAME_PREFIXES, build, read_game
from scrape_supremevalues import default_browser_path, scrape, snapshot_data, write_snapshot
from supremevalues import CATEGORIES, SOURCE


DATA = ROOT / "data"
SNAPSHOT = DATA / "supremevalues.json"
SAVED_GAME = DATA / "mm2-sync.txt"
FULL_CHECKPOINT = DATA / "roblox-refresh-full-checkpoint.json"
LOCK = DATA / "roblox-refresh.lock"


def guided_args():
    print(
        "\nMM2 Trading Assistant\n"
        "1  Refresh values using the saved Roblox catalog\n"
        "2  Import the latest Roblox catalog and refresh values\n"
        "3  Rebuild from saved data (offline)\n"
        "4  Refresh values and full chart history (slow)\n"
        "Q  Quit\n"
    )
    choices = {"1": [], "3": ["--rebuild-only"], "4": ["--full-history"], "q": None}
    try:
        while True:
            choice = input("Choose an option [1]: ").strip().lower() or "1"
            if choice in choices:
                return choices[choice]
            if choice == "2":
                print(
                    '\nOpen the latest MM2 in a Roblox client connected to Roblox MCP.\n'
                    'In Codex, ask: "Use Roblox MCP and src/export_sync.luau to export the '
                    'full current MM2 catalog to data/mm2-sync-export.txt. Use pages and '
                    'include the # mm2-sync rows=N header."\n'
                    'The import saves the catalog for future builds after the export succeeds.\n'
                )
                path = input("Catalog file [data/mm2-sync-export.txt]: ").strip().strip('"')
                return ["--import-game", path or str(DATA / "mm2-sync-export.txt")]
            print("Enter 1, 2, 3, 4, or Q.")
    except EOFError:
        return None


def stage_catalog(source, stage):
    shutil.copyfile(source, stage)
    rows = read_game(stage)
    if not any(identifier.startswith("Item:") for identifier in rows):
        raise ValueError(f"{source.name}: no weapon catalog entries found")
    previous = {}
    if SAVED_GAME.is_file():
        try:
            previous = read_game(SAVED_GAME)
        except ValueError as exc:
            print(f"Could not compare with the saved catalog. {exc}", flush=True)
    return rows, previous


def read_snapshot(path):
    snapshot = json.loads(path.read_bytes())
    if snapshot["source"] != SOURCE:
        raise ValueError(f"Unexpected quote source in {path}.")
    return snapshot


def release(categories):
    stamps = {row["last_updated_at"] or row["last_updated"] for row in categories.values()}
    if len(stamps) != 1:
        raise ValueError("Category pages have different release timestamps. Retry after the source finishes updating.")
    return stamps.pop()


def stamp_order(stamp):
    try:
        result = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return result.astimezone(timezone.utc) if result.tzinfo else result.replace(tzinfo=timezone.utc)


def refresh(stage, *, browser_path, headful, full_history):
    previous = read_snapshot(SNAPSHOT) if SNAPSHOT.exists() else None
    cached = [previous["categories"]] if previous and not full_history else []
    checkpoint = FULL_CHECKPOINT if full_history else None
    if checkpoint and checkpoint.exists():
        cached.append(read_snapshot(checkpoint)["categories"])
    if not full_history:
        print("Refreshing current values with saved chart history.", flush=True)
    categories, error = scrape(
        CATEGORIES, headless=not headful, browser_path=browser_path or default_browser_path(),
        debug_html=False, detail_ids=(),
        history_categories=set(CATEGORIES) - {"untradables"} if full_history else (),
        cached_categories=cached, checkpoint=checkpoint, reuse_older_history=not full_history,
        history_details=full_history,
    )
    if error:
        raise ValueError(error)
    if set(categories) != set(CATEGORIES):
        raise ValueError("The source returned an incomplete snapshot.")
    updated = release(categories)
    if previous:
        before = stamp_order(release(previous["categories"]))
        after = stamp_order(updated)
        if before and after and after < before:
            raise ValueError("The source served an older snapshot. Retry the refresh.")
    print(f"Supreme Values release: {updated}", flush=True)
    write_snapshot(stage, snapshot_data(categories, True))
    return {
        item["id"] for page in previous["categories"].values() for item in page["items"]
    } if previous else set()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--rebuild-only", action="store_true", help="use the saved Supreme Values snapshot")
    modes.add_argument("--full-history", action="store_true", help="refresh all linked charts before exporting (slow)")
    catalog = parser.add_mutually_exclusive_group()
    catalog.add_argument("--game", type=Path, help="use a Sync export for this build")
    catalog.add_argument("--import-game", type=Path, help="import a Sync export and save it for future builds")
    parser.add_argument("--browser-path", help="Chromium executable path")
    parser.add_argument("--headful", action="store_true", help="show the browser during the scrape")
    parser.add_argument("--guided", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.guided:
        selected = guided_args()
        if selected is None:
            return 0
        args = parser.parse_args(selected)
    locked = False
    try:
        game = args.import_game or args.game or SAVED_GAME
        if not game.is_file():
            raise ValueError(f"Sync export is missing: {game}. Use option 2 in buildvalues.bat for export instructions.")
        try:
            with LOCK.open("x", encoding="ascii") as handle:
                locked = True
                handle.write(f"{os.getpid()}\n")
        except FileExistsError:
            raise ValueError("Another refresh holds data/roblox-refresh.lock. "
                             "If its process has exited, remove that lock file and run again.") from None
        with TemporaryDirectory(prefix="mm2-refresh-", dir=DATA) as work:
            stage = Path(work)
            if args.import_game:
                staged_game = stage / "catalog" / game.name
                staged_game.parent.mkdir()
                imported, previous = stage_catalog(game, staged_game)
                game = staged_game
            staged_snapshot = stage / SNAPSHOT.name
            previous_quotes = set()
            if args.rebuild_only:
                shutil.copyfile(SNAPSHOT, staged_snapshot)
            else:
                previous_quotes = refresh(
                    staged_snapshot, browser_path=args.browser_path, headful=args.headful,
                    full_history=args.full_history,
                )
            values = stage / "TradeValues.luau"
            unmatched = build(staged_snapshot, game, values)
            values.replace(ROOT / values.name)
            if not args.rebuild_only:
                staged_snapshot.replace(SNAPSHOT)
            if args.import_game:
                staged_game.replace(SAVED_GAME)
                added = imported.keys() - previous.keys()
                removed = previous.keys() - imported.keys()
                print(f"Saved {len(imported)} catalog entries to data/mm2-sync.txt "
                      f"({len(added)} added, {len(removed)} removed).")
                new_items = sorted(identifier for identifier in added if identifier.startswith(TRADE_GAME_PREFIXES))
                if new_items:
                    suffix = f" and {len(new_items) - 8} more" if len(new_items) > 8 else ""
                    print(f"New weapons and pets: {', '.join(imported[key][0] for key in new_items[:8])}{suffix}.")
                    print("New items can appear before Supreme Values publishes a quote for them.")
            if not args.rebuild_only and (new_unmatched := sorted(unmatched.keys() - previous_quotes)):
                names = ", ".join(unmatched[key] for key in new_unmatched[:8])
                more = f" and {len(new_unmatched) - 8} more" if len(new_unmatched) > 8 else ""
                print(f"New listings without a Roblox catalog match: {names}{more}.")
                if not args.import_game:
                    print("If these items just released, use option 2 to import the latest Roblox catalog.")
        if args.full_history:
            FULL_CHECKPOINT.unlink(missing_ok=True)
        print("Updated TradeValues.luau")
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"Update failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if locked:
            LOCK.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
