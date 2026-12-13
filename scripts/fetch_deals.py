import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen

DEALS_FILE = "deals.json"
POSTAL_CODE = "L5B1M2"  # Mississauga 常用邮编，可按你常去的区域调整

TARGET_STORES = {
    "no frills": "No Frills",
    "food basics": "Food Basics",
    "freshco": "FreshCo",
    "t&t": "大统华 T&T",
    "oceans": "Oceans",
}

KEYWORDS = [
    "chicken", "beef", "pork", "milk", "eggs", "bread",
    "potatoes", "apples", "carrots", "onions", "rice", "oil"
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

        items = payload.get("items") or []
        for item in items:
            store_label = normalize_store(item.get("merchant_name", ""))
            if not store_label:
                continue

            en_name = (item.get("name") or "").strip()
            price_val = item.get("current_price")
            if not en_name or price_val is None:
                continue

            try:
                price_str = f"${float(price_val):.2f}"
            except (ValueError, TypeError):
                continue

            unit_raw = (item.get("price_text") or item.get("unit") or "").strip()
            unit_match = re.search(r"(/\s*(?:lb|kg|ea|pk|bag|box|can|l|ml))", unit_raw, re.I)
            unit_str = unit_match.group(1).lower() if unit_match else "/ ea"

            dedup_key = (store_label, en_name.lower(), price_str)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            results.append({
                "id": next_id,
                "store": store_label,
                "cn": en_name,
                "en": en_name,
                "price": price_str,
                "unit": unit_str,
            })
            next_id += 1

    return results


def main():
    valid_period, updated_at = get_timestamps()
    scraped = scrape_deals()

    try:
        with open(DEALS_FILE, "r", encoding="utf-8") as f:
            current_data = json.load(f)
    except Exception:
        current_data = {"deals": []}

    current_data["validPeriod"] = valid_period
    current_data["updatedAt"] = updated_at

    if len(scraped) >= 5:
        current_data["deals"] = scraped
        print(f"[SUCCESS] Scraped {len(scraped)} deals for {POSTAL_CODE}.")
    else:
        print(f"[INFO] Only {len(scraped)} deals scraped; keeping existing {len(current_data.get('deals', []))} deals.")

    with open(DEALS_FILE, "w", encoding="utf-8") as f:
        json.dump(current_data, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()