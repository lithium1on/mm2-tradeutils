"""Build the local Roblox data ModuleScript and audit its catalog links."""

import argparse
from collections import defaultdict
from datetime import date
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]
from forecast import ReferenceMarket, forecast_validation
from supremevalues import set_members


EPOCH = date(1970, 1, 1)
TRADE_GAME_PREFIXES = ("Item:", "Pets:")
# Both IDs in each pair share the same in-game pet model and thumbnail.
GAME_ALIASES = {"Pets:HeartBalloon": "Pets:<3", "Pets:Doge": "Pets:Dogey"}
RARITIES = dict(zip(
    ("ancients", "godlies", "vintages", "uniques", "legendaries", "rares", "uncommons", "commons"),
    ("ancient", "godly", "classic", "unique", "legendary", "rare", "uncommon", "common"),
))
OVERRIDES = {
    "uniques:Slouses_Clown_Gun": "Item:SlouseClownGun",
    "uniques:Slouses_Clown_Knife": "Item:SlouseClown",
    **{f"uniques:{color}_Swirly_{part}": f"Item:Swirly{part}{color}"
       for color in ("Gold", "Silver", "Bronze", "Blue") for part in ("Axe", "Gun")},
    **{f"uniques:{color}_Vampires_Axe": f"Item:VampireAxe_{color}"
       for color in ("Gold", "Silver", "Bronze", "Purple")},
    "legendaries:Blue_Scratch": "Item:ScratchBlue",
    "uncommons:Carrot": "Item:Carrot_K_2023",
    "uncommons:Carrot_Knife": "Item:Carrot_K_2024",
    "uncommons:Checkers": "Item:Checker",
    "uncommons:Melon_2023": "Item:Melon_G_2023",
    "uncommons:Popsicle": "Item:Popsicle_K_2023",
    "uncommons:Soda_Gun": "Item:Soda_G_2025",
    "uncommons:Soda": "Item:Cola",
    "commons:Infected_Knife": "Item:Infected_K_2022",
    **{f"commons:{name}": f"Item:{name}" for name in ("Bunny", "Carrot", "Choco", "Tulip")},
    "commons:Egg": "Item:Eggs",
    "commons:Love_2023": "Item:Love_K_2023",
    "commons:Candy_Corn_2026": "Item:CandyCorn_K_2026",
    "commons:CandyCorn_2026": "Item:CandyCorn_G_2026",
    "commons:Hearts_2026": "Item:Hearts_K_2026",
    "commons:Stickers_Gun": "Item:Stickers_G_2021",
    "commons:Stickers_Gun_Xmas": "Item:XmasStickers_G_2021",
    "commons:Stickers_Knife": "Item:Stickers_K_2021",
    "commons:Stickers_Knife_Xmas": "Item:XmasStickers_K_2021",
    "commons:Stickers_Knife_2022_Xmas": "Item:StickersX_K_2022",
    "commons:Stickers_Gun_2022_Xmas": "Item:StickersX_G_2022",
    "commons:Stickers_Gun_2024_Hallows": "Item:Stickers_G_2024",
    "commons:Stickers_Knife_2024_Hallows": "Item:Stickers_K_2024",
    "commons:Stickers_Gun_2024_Xmas": "Item:Stickers_X_G_2024",
    "commons:Stickers_Knife_2024_Xmas": "Item:Stickers_X_K_2024",
    "commons:Stickers_Gun_2025_Summer": "Item:Stickers_G_2025",
    "commons:Stickers_Knife_2025_Summer": "Item:Stickers_K_2025",
    "commons:Stickers_Gun_2025_Xmas": "Item:StickersX_G_2025",
    "commons:Stickers_Knife_2025_Xmas": "Item:StickersX_K_2025",
    "commons:Hallows_Stickers_2022": "Item:Stickers_K_2022",
    "commons:Stickers_2025_Hallows": "Item:StickersH_K_2025",
    "commons:Stickers_2025_Thanksgiving": "Item:StickersT2025",
    "misc:Mystery_Key": "Item:Key",
    "misc:Xmas_Gifts": "Item:Gift",
    "misc:Candy_2016": "Item:Candies",
    "misc:Candy_2017": "Item:Candies2017",
    "misc:Fert": "Item:FertilizerBox",
    "misc:Snow_Key": "Item:SnowflakeKey",
    "misc:Skeleton_Key": "Item:SkeletonKey",
    "misc:Ultra_Papers": "Item:WrapPaperBoxUltra",
    **{f"misc:{color}_Papers": f"Item:WrapPaperBox{color}"
       for color in ("Blue", "Gold", "Green", "Purple", "Red")},
    "untradables:Cauldron_Effect": "Effects:CauldronEffect26",
    "untradables:Vampire_Radio": "Radios:VampireRadio2024",
    "untradables:Pumpkin_2026": "Toys:Pumpkin26",
    "untradables:Tree_Toy": "Toys:TreeToy2024",
    "untradables:Ghost_Power": "Perks:Ghost",
}
EVO_RARITIES = {"1": "rare", "2": "legendary", "3": "godly", "4": "ancient"}


def key(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").casefold())


def read_game(path):
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if lines and lines[0].startswith("# mm2-sync rows="):
        header = lines.pop(0)
        if not (match := re.fullmatch(r"# mm2-sync rows=(\d+)", header)):
            raise ValueError(f"{path.name}: invalid catalog row count header")
        if int(match[1]) != len(lines):
            raise ValueError(f"{path.name}: expected {match[1]} catalog rows, found {len(lines)}")
    rows = {}
    for row_number, line in enumerate(lines, start=1):
        fields = line.split("|")
        if len(fields) == 10:
            del fields[8]  # Older Sync exports included an image URL before the asset ID.
        if len(fields) != 9 or not fields[0] or not fields[1] or fields[7] not in ("0", "1"):
            raise ValueError(f"{path.name}: invalid catalog row {row_number}")
        bucket, sync_key, name, kind, rarity, year, event, chroma, asset = map(unquote, fields)
        identifier = f"{bucket}:{sync_key}"
        if identifier in rows:
            raise ValueError(f"Duplicate game ID {identifier}")
        rows[identifier] = [name, kind, rarity, year, event, chroma == "1", asset]
    return rows


def write_bytes(path, contents):
    """Replace a finished artifact without leaving a partially written file."""
    handle = NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(handle.name)
    try:
        with handle:
            handle.write(contents)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def compatible(item, category, row):
    identifier, (name, kind, rarity, year, event, chroma, _) = row
    bucket = identifier.split(":", 1)[0]
    if category == "pets" or (category == "chromas" and "pet egg" in (item.get("origin") or "").casefold()):
        if bucket != "Pets":
            return False
    elif category == "misc":
        if bucket != "Item" or kind != "Misc":
            return False
    elif category == "untradables":
        if bucket == "Item" and kind in ("Gun", "Knife"):
            return False
        if bucket in ("Pets", "MysteryBox", "Eggs"):
            return False
    elif bucket != "Item":
        return False
    if category in RARITIES and key(rarity) != RARITIES[category]:
        return False
    if category == "evos":
        stage = item["id"][-1]
        if key(rarity) != EVO_RARITIES.get(stage):
            return False
    if category not in ("untradables", "evos", "misc"):
        expected_chroma = category == "chromas" or item["name"].lower().startswith("chroma ")
        if chroma != expected_chroma:
            return False
    origin = item.get("origin") or ""
    source_year = re.search(r"\b20\d{2}\b", origin)
    if year and source_year and source_year[0] != year:
        return False
    expected_event = re.match(r"^(Halloween|Christmas|Summer|Easter|Thanksgiving|Valentine)", origin)
    if event and expected_event:
        source_event = expected_event[0].casefold()
        game_event = {"xmas": "christmas", "hallows": "halloween"}.get(key(event), key(event))
        if game_event.rstrip("s") != source_event.rstrip("s"):
            return False
    suffix = re.search(r"(?:\s|\()(knife|gun)\)?$", item["name"], re.I)
    if suffix and kind in ("Gun", "Knife") and key(name) != key(item["name"]) and suffix[1].casefold() != key(kind):
        return False
    return True


def match_items(items, game):
    by_name = defaultdict(list)
    for game_id, row in game.items():
        if GAME_ALIASES.get(game_id) in game:
            continue
        display = f"Chroma {row[0]}" if row[5] else row[0]
        raw_key = game_id.split(":", 1)[1]
        names = {key(display), key(raw_key), key(f"{display} {row[1]}"), display.casefold()}
        if row[5]:
            names.add(key(f"C. {row[0]}"))
        for name in names - {""}:
            by_name[name].append((game_id, row))
    matches = {}
    unresolved = {}
    overridden = set()
    for item in items:
        identifier = item["id"]
        category, raw_id = identifier.split(":", 1)
        if category == "sets":
            continue
        # Older snapshots sometimes prefixed the same listing slug with its image folder.
        if (target := OVERRIDES.get(f"{category}:{raw_id.rsplit('/', 1)[-1]}")) in game:
            matches[identifier] = target
            overridden.add(identifier)
            continue
        name = key(item["name"])
        raw = key(raw_id.rsplit("/", 1)[-1])
        without_year = re.sub(r"\s*\(?20\d{2}\)?$", "", item["name"])
        without_variant = re.sub(r"\s*\(Var(?:iant|\.)\s*\d\)$", "", item["name"])
        keys = (name, raw, key(without_year), key(without_variant), item["name"].casefold())
        candidates = {}
        for lookup in keys:
            for game_id, row in by_name.get(lookup, ()):
                if not compatible(item, category, (game_id, row)):
                    continue
                sync_key = game_id.split(":", 1)[1]
                display = f"Chroma {row[0]}" if row[5] else row[0]
                rank = (
                    raw == key(sync_key) and name == key(display),
                    name == key(display) or item["name"].casefold() == display.casefold(),
                    name == key(f"{display} {row[1]}"),
                    raw == key(sync_key),
                )
                candidates[game_id] = rank
        if candidates:
            best = max(candidates.values())
            winners = sorted(game_id for game_id, rank in candidates.items() if rank == best)
            if len(winners) == 1:
                matches[identifier] = winners[0]
                continue
            unresolved[identifier] = winners
        else:
            unresolved[identifier] = []
    by_game = defaultdict(list)
    for identifier, game_id in matches.items():
        by_game[game_id].append(identifier)
    for game_id, identifiers in by_game.items():
        if len(identifiers) > 1:
            verified = [identifier for identifier in identifiers if identifier in overridden]
            for identifier in identifiers:
                if len(verified) != 1 or identifier != verified[0]:
                    del matches[identifier]
                    unresolved[identifier] = [game_id]
    return matches, unresolved


def lua(value):
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value, allow_nan=False)
    if isinstance(value, str):
        encoded = json.dumps(value, ensure_ascii=False)
        return re.sub(r"\\u00([0-9a-f]{2})", lambda m: f"\\x{m[1]}", encoded)
    if isinstance(value, list):
        return "{" + ",".join(lua(part) for part in value) + "}"
    if isinstance(value, dict):
        return "{" + ",".join(f"[{lua(k)}]={lua(v)}" for k, v in value.items()) + "}"
    raise TypeError(type(value))


def base36(value):
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    if value < 36:
        return digits[value]
    return base36(value // 36) + digits[value % 36]


def history(points):
    result = []
    previous_day = 0
    for point in sorted(points, key=lambda p: p["timestamp"]):
        when = date.fromisoformat(point["timestamp"][:10])
        day = (when - EPOCH).days
        display = (point.get("display_value") or "").replace("%", "%25").replace("|", "%7C").replace(";", "%3B").replace("!", "%21")
        hours, minutes, seconds = map(int, point["timestamp"][11:19].split(":"))
        clock = base36(hours * 3600 + minutes * 60 + seconds)
        flags = ("!" if point.get("corrected") else "") + display
        result.append(f"{base36(day - previous_day)}|{clock}|{point['value']}|{flags}")
        previous_day = day
    return ";".join(result)


def validation_summary(items, as_of):
    market = ReferenceMarket(items, as_of)
    cohorts = {}
    for days in (30, 90, 365):
        report, _ = forecast_validation(market, days)
        cohorts[days] = {}
        for name, row in report.items():
            band = row.get("asymmetric_last_quote_band") or {}
            status = row["status"]
            cohorts[days][name] = [
                row["counts"]["test"], row["distinct_test_items"], row["distinct_test_dates"],
                row["selected_on_development"], row["interval"]["test_coverage"],
                "archive_confirmation_missing" if status == "historical_improvement" else status,
                row["interval"]["factor"], band.get("lower_factor"), band.get("upper_factor"),
            ]
    return cohorts


def include_quote(item, game_id):
    category = item["id"].split(":", 1)[0]
    if (category in ("untradables", "evos") or item.get("stability") == "Untradable"
            or item.get("origin") == "Secret MM2 Item"):
        return False
    # Require a confirmed inventory identity for miscellaneous quotes.
    if game_id is None:
        return category != "misc"
    return game_id.startswith(TRADE_GAME_PREFIXES)


def build(snapshot_path, game_path, output_path):
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8-sig"))
    if not snapshot["complete"]:
        raise ValueError("A complete Supreme Values snapshot is required.")
    snapshot_items = [item for data in snapshot["categories"].values() for item in data["items"]]
    if len({item["id"] for item in snapshot_items}) != len(snapshot_items):
        raise ValueError("Duplicate snapshot IDs")
    sync_rows = read_game(game_path)
    matches, _ = match_items(snapshot_items, sync_rows)
    items = [item for item in snapshot_items if include_quote(item, matches.get(item["id"]))]
    items_by_id = {item["id"]: item for item in items}
    excluded_game_ids = {game_id for identifier, game_id in matches.items() if identifier not in items_by_id}
    game = {identifier: row for identifier, row in sync_rows.items()
            if identifier.startswith(TRADE_GAME_PREFIXES) and identifier not in excluded_game_ids}
    matches = {identifier: game_id for identifier, game_id in matches.items() if game_id in game}
    aliases = {alias: target for alias, target in GAME_ALIASES.items() if alias in game and target in game}
    as_of = max((data.get("last_updated_at") or snapshot["scraped_at"])[:10]
                for data in snapshot["categories"].values())
    header = [
        "--!nocheck\n-- Generated by src/build_roblox_values.py for local reference.\n",
        f"local data = {{source={lua(snapshot['source'])},asOf={lua(as_of)},",
        f"day={(date.fromisoformat(as_of) - EPOCH).days},version=3}}\n",
        "data.items = {}\ndata.sets = {}\n",
        f"data.aliases = {lua(aliases)}\n",
    ]
    assignments = []
    sorted_items = sorted(items, key=lambda row: row["id"])
    for item in sorted_items:
        game_id = matches.get(item["id"])
        fields = [
            item["name"], item.get("value"), item.get("demand"), item.get("stability"),
            item.get("ranged_value"), item.get("origin"), item.get("aliases"), game_id,
            item.get("rarity"), item.get("class"), item.get("pct_change"), item.get("value_corrected"),
            item.get("last_change"), item.get("flippability"), item.get("chance_of_rising"),
        ]
        while fields and fields[-1] is None:
            fields.pop()
        row = lua(fields)[:-1]
        if game_id is not None:
            row += f",game={lua(game[game_id])}"
        if points := item.get("value_history"):
            row += f",history={lua(history(points))}"
        assignments.append(f"data.items[{lua(item['id'])}]={row}}}")
    game_only = sorted(game.keys() - set(matches.values()))
    for game_id in game_only:
        assignments.append(f"data.items[{lua(game_id)}]={{game={lua(game[game_id])}}}")
    for item in sorted_items:
        if members := set_members(item.get("contains")):
            member_ids = []
            for member in members:
                identifier = member.get("id")
                if identifier not in items_by_id:
                    category = member.get("category")
                    options = [
                        row["id"] for row in items
                        if not row["id"].startswith("sets:")
                        and (category is None or row["id"].startswith(f"{category}:"))
                        and key(row["name"]) == key(member["name"])
                    ]
                    if len(options) == 1:
                        identifier = options[0]
                member_ids.append(identifier or member["name"])
            assignments.append(f"data.sets[{lua(item['id'])}]={lua(member_ids)}")
    cohorts = validation_summary(items, date.fromisoformat(as_of))
    header.append(f"data.validation = {lua(cohorts)}\n")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Expose the fields the trade UI needs by game ID, using the existing item rows.
    trade_quotes = """

data.offers = {}
for _, row in data.items do
    local gameId = row[8]
    if gameId then
        local value = row[2]
        -- Supreme Values uses zero as a placeholder before these prices are published.
        local pending = row[4] == "Coming Soon!"
        data.offers[gameId] = {
            value = if type(value) == "number" and value >= 0 and not pending then value else nil,
            demand = row[3],
            stability = row[4],
            range = row[5],
            rarity = row[9],
            percent = row[11],
            change = row[13],
            history = row.history,
        }
    end
end
for alias, target in data.aliases do
    data.offers[alias] = data.offers[target]
end

return data
"""
    source = "".join(header) + "\n".join(assignments) + trade_quotes
    write_bytes(output_path, source.encode("utf-8"))
    print(f"Linked {len(matches)} of {len(items) - len(snapshot['categories']['sets']['items'])} non-set rows to {len(game)} game entries.")
    print(f"{snapshot_path.stat().st_size:,} byte JSON to "
          f"{output_path.stat().st_size:,} byte values ModuleScript.")
    return {
        item["id"]: item["name"] for item in items
        if item["id"] not in matches and not item["id"].startswith("sets:")
    }
