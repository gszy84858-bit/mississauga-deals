"""Fetch weekly grocery deals for Mississauga from Flipp/Wishabi.

Design notes
------------
The old version matched stores by merchant NAME strings and searched by keyword
across the whole region. That let in a lot of noise (other cities, pet food,
condiments, prepared meals). This version instead:

  1. Builds a DYNAMIC whitelist of flyer_ids belonging to the 5 target stores,
     read from Flipp's own current-flyer endpoint for our postal code.
  2. Keeps only items whose flyer_id is in that whitelist (root-cause fix),
     whose category is food, whose sale is still valid, and which pass a
     tighter blocklist.
  3. Writes a full raw_items.json snapshot (including WHY each item was
     rejected) so any bad row can be traced back to the source API.

No third-party dependencies: standard library only, so it runs on GitHub
Actions with a bare setup-python step.
"""

import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen

DEALS_FILE = "deals.json"
RAW_FILE = "raw_items.json"
POSTAL_CODE = "L5B1M2"

FLYERS_URL = (
    "https://backflipp.wishabi.com/flipp/flyers"
    "?locale=en-ca&postal_code=" + POSTAL_CODE
)
SEARCH_URL = "https://backflipp.wishabi.com/flipp/items/search"

# merchant name (as it appears in Flipp) -> label shown on the page
MERCHANT_MAP = {
    "no frills": "No Frills",
    "food basics": "Food Basics",
    "freshco": "FreshCo",
    "chalo freshco": "FreshCo",
    "t&t": "大统华 T&T",
    "t&t supermarket": "大统华 T&T",
    "oceans": "Oceans",
    "oceans fresh food market": "Oceans",
}

KEYWORDS = [
    "chicken breast", "chicken", "beef", "pork",
    "milk", "eggs", "bread", "potatoes",
    "apples", "carrots", "onions", "rice",
]

# Anything containing these is discarded regardless of keyword match.
BLOCKLIST = [
    # non-food / pets
    "treat", "dog", "cat", "pet", "toy", "food coloring", "litter",
    # broths, sauces, condiments
    "bouillon", "broth", "stock cube", "gravy", "marinade", "sauce",
    "dressing", "seasoning", "spice", "extract",
    # processed / prepared
    "jerky", "nugget", "strip", "wing", "tender", "pie", "pot pie",
    "frankfurter", "hot dog", "luncheon", "floss", "dumpling",
    "spring roll", "egg roll", "wrap", "sushi", "perogies", "pierogies",
    "frozen dinner", "oven ready", "fully cooked", "bistro express",
    # non-fresh milk / dairy drinks
    "coconut milk", "chocolate milk", "condensed milk", "evaporated milk",
    "milk powder", "powdered milk", "infant formula",
]

# keyword -> Chinese category label (used when a name has no translatable term)
KEYWORD_CN = {
    "chicken breast": "鸡胸肉", "chicken": "鸡肉", "beef": "牛肉",
    "pork": "猪肉", "milk": "牛奶", "eggs": "鸡蛋", "bread": "面包",
    "potatoes": "土豆", "apples": "苹果", "carrots": "胡萝卜",
    "onions": "洋葱", "rice": "大米",
}

# English term -> Chinese, applied longest-first to build the cn field.
TERM_CN = {
    "boneless skinless": "去骨去皮", "bone in": "带骨", "bone-in": "带骨",
    "boneless": "去骨", "skinless": "去皮", "ground": "绞",
    "chicken breast": "鸡胸肉", "chicken thighs": "鸡腿肉",
    "chicken legs": "鸡腿", "chicken leg": "鸡腿", "drumsticks": "鸡腿",
    "chicken": "鸡肉",
    "beef ribeye": "牛肉肋眼", "beef short rib": "牛短肋",
    "beef brisket": "牛腩", "beef chuck": "牛肩肉",
    "beef": "牛肉", "angus": "安格斯", "certified": "认证",
    "pork belly": "五花肉", "pork chop": "猪排", "pork chops": "猪排",
    "pork spare ribs": "猪肋排", "pork back ribs": "猪背肋排",
    "pork": "猪肉", "ribs": "肋排", "roast": "烤肉",
    "milk": "牛奶", "eggs": "鸡蛋", "egg": "鸡蛋",
    "bread": "面包", "naan": "馕", "buns": "面包坯",
    "potatoes": "土豆", "potato": "土豆",
    "apples": "苹果", "apple": "苹果", "carrots": "胡萝卜",
    "onions": "洋葱", "onion": "洋葱", "green onions": "葱",
    "rice": "大米", "basmati": "香米", "minute rice": "速食米",
    "fresh": "新鲜", "frozen": "冷冻", "organic": "有机",
    "family pack": "家庭装", "value pack": "实惠装", "value": "实惠",
    "skin": "皮", "large": "大号", "small": "小号",
    "white": "白", "red": "红", "yellow": "黄", "russet": "褐皮",
    " sliced": "切片",
}


def get_timestamps():
    est = timezone(timedelta(hours=-5))
    now = datetime.now(est)
    days_since_thu = (now.weekday() - 3) % 7
    thu = now - timedelta(days=days_since_thu)
    wed = thu + timedelta(days=6)
    valid_period = f"{thu.strftime('%b %d')} – {wed.strftime('%b %d, %Y')}"
    updated_at = now.strftime("%Y-%m-%d %H:%M EST")
    return valid_period, updated_at


def fetch_json(url: str):
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36",
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://flipp.com/",
        },
    )
    with urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_flyer_whitelist():
    """Return {flyer_id: store_label} for the 5 target stores' current flyers.

    Falls back to {} on failure so scrape_deals() can degrade to the old
    merchant-name matching instead of producing an empty data set.
    """
    try:
        payload = fetch_json(FLYERS_URL)
    except Exception as exc:
        print(f"[WARN] Could not load current flyers: {exc}")
        return {}

    whitelist = {}
    for flyer in payload.get("flyers") or []:
        merchant = (flyer.get("merchant") or "").strip()
        low = merchant.lower()
        label = next(
            (label for key, label in MERCHANT_MAP.items() if key in low),
            None,
        )
        if label:
            whitelist[str(flyer["id"])] = label
    print(f"[INFO] Current target flyers: {len(whitelist)}")
    return whitelist


def normalize_store(merchant_name: str):
    """Fallback matcher used only when the flyer whitelist is unavailable."""
    low = (merchant_name or "").strip().lower()
    return next(
        (label for key, label in MERCHANT_MAP.items() if key in low),
        None,
    )


def is_expired(item: dict, now_utc: datetime) -> bool:
    """True when the item's sale window has already ended."""
    valid_to = item.get("valid_to")
    if not valid_to:
        return False
    try:
        end = datetime.fromisoformat(valid_to.replace("Z", "+00:00"))
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        return end < now_utc
    except (ValueError, TypeError):
        return False


def is_noisy_item(en_name: str, price_val: float) -> bool:
    if price_val <= 0.1 or price_val >= 80:
        return True
    low = en_name.lower()
    return any(bad in low for bad in BLOCKLIST)


def extract_source_url(item: dict) -> str:
    flyer_id = item.get("flyer_id")
    if flyer_id:
        return f"https://flipp.com/flyers/{flyer_id}"
    for key in ("flyer_url", "url", "item_url", "web_url", "share_url"):
        val = item.get(key)
        if isinstance(val, str) and val.startswith("http"):
            return val
    return ""


def extract_unit(item: dict) -> str:
    raw = (
        item.get("post_price_text")
        or item.get("price_text")
        or item.get("unit")
        or ""
    ).strip().lower()
    match = re.search(r"(?:/\s*)?(lb|kg|ea|pk|bag|box|can|l|ml)\b", raw)
    return f"/{match.group(1)}" if match else "/ ea"


def to_chinese(en_name: str, keyword: str) -> str:
    """Best-effort EN->CN using the term dictionary; fall back to category."""
    low = en_name.lower()
    translated = low
    # longest terms first so "chicken breast" wins over "chicken";
    # \b word boundaries stop "red" from corrupting words like "shredded".
    for en, cn in sorted(TERM_CN.items(), key=lambda kv: -len(kv[0])):
        translated = re.sub(r"\b" + re.escape(en) + r"\b", cn, translated, flags=re.I)
    translated = re.sub(r"\s+", " ", translated).strip()
    # If nothing was translated, at least give the category in Chinese.
    if translated == low:
        return KEYWORD_CN.get(keyword, en_name)
    return translated


def scrape_deals():
    whitelist = get_flyer_whitelist()
    use_whitelist = bool(whitelist)
    if not use_whitelist:
        print("[WARN] Falling back to merchant-name store matching.")

    now_utc = datetime.now(timezone.utc)
    seen = set()
    results = []
    raw_records = []
    next_id = 1

    for kw in KEYWORDS:
        url = f"{SEARCH_URL}?locale=en-ca&postal_code={POSTAL_CODE}&q={quote(kw)}"
        try:
            payload = fetch_json(url)
        except Exception as exc:
            print(f"[WARN] Query '{kw}' failed: {exc}")
            continue

        for item in payload.get("items") or []:
            merchant_raw = (item.get("merchant_name") or "").strip()
            flyer_id = str(item.get("flyer_id") or "")

            # --- reject with a reason, but keep a raw record -----------------
            if use_whitelist:
                store_label = whitelist.get(flyer_id)
                reason = "" if store_label else "非目标门店当期传单"
            else:
                store_label = normalize_store(merchant_raw)
                reason = "" if store_label else "非目标门店"

            l1 = (item.get("_L1") or "")
            if store_label and "food" not in l1.lower():
                reason = f"非食品大类({l1})"

            if store_label and is_expired(item, now_utc):
                reason = "已过期"

            en_name = re.sub(r"\s+", " ", (item.get("name") or "").strip())
            raw_price = item.get("current_price")
            if store_label and (not en_name or raw_price is None):
                reason = "缺少名称或价格"

            price_val = None
            if raw_price is not None:
                try:
                    price_val = float(raw_price)
                except (ValueError, TypeError):
                    price_val = None
            if store_label and price_val is None:
                reason = "价格无法解析"

            source_url = extract_source_url(item)
            if store_label and price_val is not None and is_noisy_item(en_name, price_val):
                reason = "黑名单/异常价格"

            dedup_key = (store_label, en_name.lower(), price_val)
            if store_label and not reason and dedup_key in seen:
                reason = "重复条目"

            raw_records.append({
                "keyword": kw,
                "merchant_raw": merchant_raw,
                "store": store_label or "",
                "name": en_name,
                "price": price_val,
                "price_text": (item.get("post_price_text") or item.get("price_text") or "").strip(),
                "flyer_id": item.get("flyer_id"),
                "sourceUrl": source_url,
                "filteredOut": bool(reason),
                "rejectReason": reason,
            })

            if reason or price_val is None:
                continue

            seen.add(dedup_key)
            price_str = f"${price_val:.2f}"
            results.append({
                "id": next_id,
                "store": store_label,
                "cn": to_chinese(en_name, kw),
                "en": en_name,
                "price": price_str,
                "unit": extract_unit(item),
                "sourceUrl": source_url,
            })
            next_id += 1

    return results, raw_records


def main():
    valid_period, updated_at = get_timestamps()
    scraped, raw_records = scrape_deals()

    with open(RAW_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {
                "validPeriod": valid_period,
                "updatedAt": updated_at,
                "postalCode": POSTAL_CODE,
                "totalRaw": len(raw_records),
                "keptCount": sum(1 for r in raw_records if not r["filteredOut"]),
                "items": raw_records,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    try:
        with open(DEALS_FILE, "r", encoding="utf-8") as f:
            current_data = json.load(f)
    except Exception:
        current_data = {"deals": []}

    current_data["validPeriod"] = valid_period
    current_data["updatedAt"] = updated_at

    # Guard against a bad run wiping good data.
    if len(scraped) >= 3:
        current_data["deals"] = scraped
        print(f"[SUCCESS] {len(scraped)} clean deals written (raw {len(raw_records)}).")
    else:
        kept = len(current_data.get("deals", []))
        print(
            f"[INFO] Only {len(scraped)} clean deals (raw {len(raw_records)}); "
            f"keeping existing {kept} deals."
        )

    with open(DEALS_FILE, "w", encoding="utf-8") as f:
        json.dump(current_data, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
