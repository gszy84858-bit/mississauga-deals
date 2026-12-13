import json
import urllib.request
import urllib.parse
from datetime import datetime, timedelta, timezone

# 密西沙加市中心邮编 (Square One 附近)
POSTAL_CODE = "L5B1M2"

# 目标超市及展示名称映射
TARGET_STORES = {
    "no frills": "No Frills",
    "food basics": "Food Basics",
    "freshco": "FreshCo",
    "t&t supermarket": "大统华 T&T",
    "oceans fresh food market": "元明 Oceans"
}

# 高频食材关键词库：(搜索词, 中文通用名)
KEYWORDS = [
    ("chicken breast", "去骨去皮鸡胸肉"),
    ("chicken wings", "鸡翅"),
    ("pork", "精选猪肉"),
    ("beef", "精选牛肉"),
    ("salmon", "三文鱼"),
    ("milk 4l", "牛奶 4L"),
    ("eggs", "大号鸡蛋"),
    ("tomatoes", "新鲜番茄"),
    ("potatoes", "土豆"),
    ("onions", "洋葱"),
    ("apples", "新鲜苹果"),
    ("bok choy", "上海青 / 青江菜"),
    ("cabbage", "卷心菜"),
    ("rice", "优质大米")
]

def get_current_week_range():
    # 安省超市大多在周四换新传单
    est = timezone(timedelta(hours=-5))
    now = datetime.now(est)
    # 计算最近的周四 (weekday: Mon=0 ... Thu=3)
    days_since_thu = (now.weekday() - 3) % 7
    thu = now - timedelta(days=days_since_thu)
    wed = thu + timedelta(days=6)
    return f"{thu.strftime('%b %d')} – {wed.strftime('%b %d, %Y')}", now.strftime("%Y-%m-%d %H:%M EST")

def fetch_flipp_items(query):
    url = f"https://backflipp.wishabi.com/flipp/items/search?locale=en-ca&postal_code={POSTAL_CODE}&q={urllib.parse.quote(query)}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("items", [])
    except Exception as e:
        print(f"[WARN] Failed query '{query}': {e}")
        return []

def main():
    valid_period, updated_at = get_current_week_range()
    collected = []
    seen_keys = set()
    next_id = 1

    for kw, cn_hint in KEYWORDS:
        items = fetch_flipp_items(kw)
        for item in items:
            merchant = (item.get("merchant_name") or "").strip().lower()
            store_label = None
            for k, v in TARGET_STORES.items():
                if k in merchant:
                    store_label = v
                    break
            if not store_label:
                continue

            price_val = item.get("current_price")
            name_en = (item.get("name") or "").strip()
            if not price_val or not name_en:
                continue

            dedup_key = (store_label, name_en.lower())
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            post_text = (item.get("post_price_text") or "").strip()
            unit_str = f"/ {post_text}" if post_text else "/ ea"

            collected.append({
                "id": next_id,
                "store": store_label,
                "cn": f"{cn_hint} · {name_en[:24]}",
                "en": name_en,
                "price": f"${float(price_val):.2f}",
                "unit": unit_str
            })
            next_id += 1

    # 保护机制：如果外部接口返回过少（例如网络波动），保留原有 deals.json 数据不覆盖为空
    if len(collected) < 5:
        print(f"[INFO] Only {len(collected)} items fetched; keeping existing deals.json.")
        return

    # 按超市排序
    collected.sort(key=lambda x: x["store"])
    for idx, d in enumerate(collected, start=1):
        d["id"] = idx

    output = {
        "validPeriod": valid_period,
        "updatedAt": updated_at,
        "deals": collected
    }

    with open("deals.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"[SUCCESS] Updated deals.json with {len(collected)} items.")

if __name__ == "__main__":
    main()