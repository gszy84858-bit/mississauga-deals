import json
from datetime import datetime, timedelta, timezone

DEALS_FILE = "deals.json"

def get_timestamps():
    est = timezone(timedelta(hours=-5))
    now = datetime.now(est)
    days_since_thu = (now.weekday() - 3) % 7
    thu = now - timedelta(days=days_since_thu)
    wed = thu + timedelta(days=6)
    valid_period = f"{thu.strftime('%b %d')} – {wed.strftime('%b %d, %Y')}"
    updated_at = now.strftime("%Y-%m-%d %H:%M EST")
    return valid_period, updated_at

def main():
    valid_period, updated_at = get_timestamps()
    try:
        with open(DEALS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {"deals": []}

    data["validPeriod"] = valid_period
    data["updatedAt"] = updated_at
    if "deals" not in data or not isinstance(data["deals"], list):
        data["deals"] = []

    with open(DEALS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"[OK] Synced metadata at {updated_at}, current deals count: {len(data['deals'])}")

if __name__ == "__main__":
    main()