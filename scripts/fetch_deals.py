import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen

DEALS_FILE = "deals.json"
RAW_FILE = "raw_items.json"
POSTAL_CODE = "L5B1M2"

TARGET_STORES = {
    "no frills": "No Frills",
    "food basics": "Food Basics",
    "freshco": "FreshCo",
    "t&t": "大统华 T&T",
    "oceans": "Oceans",
}

KEYWORDS = [
    "chicken breast", "chicken", "beef", "pork",
    "milk", "eggs", "bread", "potatoes",
    "apples", "carrots", "onions", "rice"
]

BLOCKLIST = [
    "treat", "dog", "cat", "pet", "toy", "food coloring",
    "bouillon", "broth", "stock", "gravy", "marinade",
    "jerky", "nugget", "strip", "wing", "tender", "pie", "pot pie"
]


def get_timestamps():
    est = timezone(timedelta(hours=-5))
    now = datetime.now(est)
    days_since_thu = (now.weekday() - 3) % 7
    thu = now - timedelta(days=days_since_thu)
    wed = thu + timedelta(days=6)
    valid_period = f"{thu.strftime('%b %d')} – {wed.strftime('%b %d, %Y')}"
    updated_at = now.strftime("%Y-%m-%d %H:%M EST")
    return valid_period, updated_at


def normalize_store(merchant_name: str):
    low = (merchant_name or "").strip().lower()
    for key, label in TARGET_STORES.items():
        if key in low:
            return label
    return None


def is_noisy_item(en_name: str, price_val: float) -> bool:
    if price_val <= 0.1 or price_val >= 80:
        return True
    low = en_name.lower()
    return any(bad in low for bad in BLOCKLIST)


def extract_source_url(item: dict) -> str:
    for key in ("flyer_url", "url", "item_url", "web_url", "share_url"):
        val = item.get(key)
        if isinstance(val, str) and val.startswith("http"):
            return val
    flyer_id = item.get("flyer_id")
    if flyer_id:
        return f"https://flipp.com/flyers/{flyer_id}"
    return ""


def fetch_json(url: str):
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
            "Accept": "application/json, text/plain, */*",
        },
    )
    with urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def scrape_deals():
    seen = set()
    results = []
    raw_records = []
    next_id = 1

    for kw in KEYWORDS:
        url = (
            f"https://backflipp.wishabi.com/flipp/items/search"
            f"?locale=en-ca&postal_code={quote(POSTAL_CODE)}&q={quote(kw)}"
        )
        try:
            payload = fetch_json(url)
        except Exception as exc:
            print(f"[WARN] Query '{kw}' failed: {exc}")
            continue

        for item in payload.get("items") or []:
            merchant_raw = (item.get("merchant_name") or "").strip()
            store_label = normalize_store(merchant_raw)
            if not store_label:
                continue

            en_name = re.sub(r"\s+", " ", (item.get("name") or "").strip())
            raw_price = item.get("current_price")
            if not en_name or raw_price is None:
                continue

            try:
                price_val = float(raw_price)
            except (ValueError, TypeError):
                continue

            source_url = extract_source_url(item)
            filtered_out = is_noisy_item(en_name, price_val)

            raw_records.append({
                "keyword": kw,
                "merchant_raw": merchant_raw,
                "store": store_label,
                "name": en_name,
                "price": price_val,
                "price_text": (item.get("price_text") or "").strip(),
                "flyer_id": item.get("flyer_id"),
                "sourceUrl": source_url,
                "filteredOut": filtered_out,
            })

            if filtered_out:
                continue

            price_str = f"${price_val:.2f}"
            unit_raw = (item.get("price_text") or item.get("unit") or "").strip()
            unit_match = re.search(r"(/\s*(?:lb|kg|ea|pk|bag|box|can|l|ml))", unit_raw, re.I)
            unit_str = unit_match.group(1).lower() if unit_match else "/ ea"

            dedup_key = (store_label, en_name.lower(), price_str)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            entry = {
                "id": next_id,
                "store": store_label,
                "cn": en_name,
                "en": en_name,
                "price": price_str,
                "unit": unit_str,
            }
            if source_url:
                entry["sourceUrl"] = source_url

            results.append(entry)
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

    if len(scraped) >= 3:
        current_data["deals"] = scraped
        print(f"[SUCCESS] Scraped {len(scraped)} filtered deals (raw: {len(raw_records)}) for {POSTAL_CODE}.")
    else:
        print(f"[INFO] Only {len(scraped)} filtered deals scraped (raw: {len(raw_records)}); keeping existing {len(current_data.get('deals', []))} deals.")

    with open(DEALS_FILE, "w", encoding="utf-8") as f:
        json.dump(current_data, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()