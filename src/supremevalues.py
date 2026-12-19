"""Extract item records from Supreme Values MM2 category pages."""

import json
import re
from datetime import datetime
from urllib.parse import quote, unquote, urlsplit

from bs4 import BeautifulSoup


SOURCE = "https://supremevalues.com/"
CATEGORIES = (
    "sets", "uniques", "evos", "ancients", "vintages", "chromas", "godlies",
    "legendaries", "rares", "uncommons", "commons", "pets", "misc", "untradables",
)

IDENTITY_FIELDS = ("id", "name", "origin")
TRADE_FIELDS = IDENTITY_FIELDS + (
    "class", "value", "ranged_value", "demand", "rarity", "stability",
    "last_change", "pct_change", "contains", "aliases", "flippability",
    "chance_of_rising", "value_history", "value_corrected",
)
SET_MEMBER_FIELDS = ("id", "name", "category", "value", "ranged_value")

POPUP_ASSIGNMENT = re.compile(r"\b(?:(?:var|const|let)\s+|window\.)?_svPopup\s*=\s*(?=\{)")
UPDATED = re.compile(
    r"Values Last Updated\s*[-:–]\s*([A-Za-z]+ \d{1,2}(?:st|nd|rd|th)?,?\s*\d{4}"
    r"(?:\s+at\s+\d{1,2}:\d{2}\s*[AP]M)?)",
    re.I,
)
LABELS = {
    "value": "value",
    "ranged value": "ranged_value",
    "range": "ranged_value",
    "demand": "demand",
    "rarity": "rarity",
    "stability": "stability",
    "origin": "origin",
    "last change in value": "last_change",
    "change in value": "last_change",
    "class": "class",
    "owner's team": "owner",
    "owner": "owner",
    "description": "description",
    "death effect": "death_effect",
    "ability": "ability",
    "price": "price",
    "contains": "contains",
    "exp requirement": "exp_requirement",
    "inv. controls": None,
}
FIELD_LABEL = re.compile(
    r"(?<!\w)(" + "|".join(map(re.escape, LABELS)) + r")\s+[-:–]\s*",
    re.I,
)
NUMERIC_FIELDS = {"value", "demand", "rarity", "stability_score", "order_index", "chance_of_rising"}
CARD_FIELDS = {
    "value": ".itemvalue",
    "ranged_value": ".itemrange",
    "stability": ".itemstability",
    "origin": ".itemorigin",
    "pct_change": ".sv-pctchange",
}
CARD_ATTRIBUTES = {
    "value": "value",
    "demand": "demand",
    "rarity": "rarity",
    "stability": "stability",
    "stability-score": "stability_score",
    "event": "event",
    "year": "year",
    "orig-index": "order_index",
}
POPUP_FIELDS = {
    "value": "value",
    "rawValue": "value_raw",
    "range": "ranged_value",
    "stability": "stability",
    "demand": "demand",
    "rarity": "rarity",
    "origin": "origin",
    "diff": "last_change",
    "pctChange": "pct_change",
    "class": "class",
    "isExp": "is_exp",
    "aliases": "aliases",
    "flippability": "flippability",
    "riseChance": "chance_of_rising",
    "contains": "contains",
}
DETAIL_FIELDS = {
    key: POPUP_FIELDS[key]
    for key in ("rawValue", "aliases", "flippability", "riseChance", "class", "isExp")
}


def clean(value):
    if isinstance(value, str):
        return " ".join(value.split()) or None
    return value


def number(value):
    if isinstance(value, str):
        digits = value.replace(",", "")
        if re.fullmatch(r"[+-]?\d+", digits):
            return int(digits)
        if re.fullmatch(r"[+-]?\d+\.\d+", digits):
            return float(digits)
    return value


def set_fields(item, fields):
    for key, value in fields.items():
        value = clean(value)
        if value is None:
            continue
        if key in {"ranged_value", "aliases"} and isinstance(value, str):
            if value.upper().strip("[] ") == "N/A":
                continue
        item[key] = number(value) if key in NUMERIC_FIELDS else value


def element_text(container, selector):
    node = container.select_one(selector)
    return clean(node.get_text(" ", strip=True)) if node else None


def parse_popup(soup):
    for script in soup.find_all("script", string=True):
        match = POPUP_ASSIGNMENT.search(script.string)
        if match:
            data, _ = json.JSONDecoder().raw_decode(script.string, match.end())
            if not isinstance(data, dict):
                raise ValueError("Unexpected item popup data")
            return data
    return {}


def parse_body(body):
    text = body.get_text(" ", strip=True)
    matches = list(FIELD_LABEL.finditer(text))
    fields = {}
    for index, match in enumerate(matches):
        key = LABELS[match[1].lower()]
        if key is None:
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        value = clean(text[match.end():end])
        if key == "last_change" and value:
            delta = re.match(r"\(([^)]+)\)", value)
            value = delta[1].strip() if delta else value
        fields[key] = value
    return fields


def add_details(item, data):
    set_fields(item, {key: data.get(attr) for attr, key in DETAIL_FIELDS.items()})
    wiki = data.get("wikiLink")
    if wiki:
        item["wiki_url"] = "https://murder-mystery-2.fandom.com/wiki/" + quote(
            unquote(wiki), safe="/()'",
        )


def parse_item_details(html, item):
    soup = BeautifulSoup(html, "html.parser")
    name = item.get("popup_name") or item["name"]
    data = parse_popup(soup).get(name)
    if not isinstance(data, dict):
        raise ValueError(f"Item page data missing for {item['id']}")
    return data


def parse_value_history(data):
    history = data.get("history", [])
    if not isinstance(history, list):
        raise ValueError("Unexpected value history format")
    points = []
    for entry in history:
        if not isinstance(entry, dict) or type(entry.get("v")) not in (int, float):
            raise ValueError("Invalid value history point")
        timestamp = datetime.fromisoformat(entry["t"]).isoformat()
        point = {"timestamp": timestamp, "value": entry["v"]}
        if entry.get("d"):
            point["display_value"] = entry["d"]
        if entry.get("c"):
            point["corrected"] = True
        points.append(point)
    return sorted(points, key=lambda point: point["timestamp"])


def parse_contains(controls):
    items = []
    for member in json.loads(controls["data-contains"]):
        item = {}
        category = member.get("cat")
        if category == "misc_items":
            category = "misc"
        image = member.get("image")
        set_fields(item, {
            "id": f"{category}:{image.rsplit('/', 1)[-1]}" if category and image else None,
            "name": member.get("name"),
            "value": member.get("value"),
            "ranged_value": member.get("range"),
            "category": category,
        })
        if not item.get("name"):
            raise ValueError("Set contains an unnamed item")
        items.append(item)
    return items


def set_members(contains):
    if isinstance(contains, str):
        return [{"name": name.strip()} for name in contains.split(",") if name.strip()]
    return contains or []


def parse_card(card, popup, tier, category):
    name = element_text(card, ".itemhead")
    if not name:
        raise ValueError("Found an item card without a name")
    button = card.select_one("button[data-name], button[data-image]")
    button_name = button.get("data-name") if button else None
    extra = next(
        (popup[key] for key in (button_name, card.get("data-name"), name) if key in popup),
        {},
    )

    item = {"name": name}
    set_fields(item, parse_body(card.select_one(".itembody") or card))
    set_fields(item, {key: element_text(card, selector) for key, selector in CARD_FIELDS.items()})
    set_fields(item, {key: card.get(f"data-{attr}") for attr, key in CARD_ATTRIBUTES.items()})
    set_fields(item, {key: extra.get(attr) for attr, key in POPUP_FIELDS.items()})
    if card.select_one(".itemvalue + img[src*='/Corrected.']"):
        item["value_corrected"] = True

    cell = card.select_one(".itemcell[id], .itemcell-exp[id]")
    image = card.select_one("img.itemimage")
    image_key = extra.get("imageKey") or (button.get("data-image") if button else None)
    set_fields(item, {
        "tier": tier,
        "slug": cell["id"] if cell else card.get("id"),
        "popup_name": button_name,
    })
    add_details(item, extra)
    if not image_key and image and (src := image.get("src")):
        path = unquote(urlsplit(src).path)
        if "/media/" in path and not path.endswith(("/N_A.png", "/N_A.webp")):
            image_key = path.split("/media/", 1)[-1].rsplit(".", 1)[0]
    item["id"] = f"{category}:{item.get('slug') or image_key or name}"
    controls = card.select_one("[data-contains]")
    if controls and controls["data-contains"]:
        members = parse_contains(controls)
        if members:
            item["contains"] = members
    return item


def parse_category(html, category):
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select(".itemcolumn")
    if not cards:
        title = element_text(soup, "title") or "untitled page"
        raise ValueError(f"No item cards found on {category} ({title})")
    updated = UPDATED.search(soup.get_text(" ", strip=True))
    if not updated:
        raise ValueError(f"Missing source update date on {category}")
    update_node = soup.select_one("[data-updated-iso]")
    updated_at = (
        datetime.fromisoformat(update_node["data-updated-iso"]).isoformat()
        if update_node else None
    )

    popup = parse_popup(soup)
    items = []
    tier = None
    for node in soup.select(".tierheading, .itemcolumn"):
        if "tierheading" in node.get("class", []):
            tier = clean(node.get_text(" ", strip=True))
            continue
        items.append(parse_card(node, popup, tier, category))
    if len({item["id"] for item in items}) != len(items):
        raise ValueError(f"Duplicate item identifiers on {category}")
    if category not in {"evos", "untradables"} and not any(
        type(item.get("value")) in (int, float) for item in items
    ):
        raise ValueError(f"No numeric values found on {category}")

    return {
        "source_url": f"{SOURCE}mm2/{category}",
        "last_updated": updated[1],
        "last_updated_at": updated_at,
        "item_count": len(items),
        "items": items,
    }


def snapshot_items(items, category):
    fields = IDENTITY_FIELDS if category == "untradables" else TRADE_FIELDS
    result = []
    for item in items:
        record = {key: item[key] for key in fields if key in item}
        if "contains" in record:
            record["contains"] = [
                {key: member[key] for key in SET_MEMBER_FIELDS if key in member}
                for member in set_members(record["contains"])
            ]
        result.append(record)
    return result
