# Mississauga Grocery Deals · 密西沙加超市特价雷达

自动追踪密西沙加（邮编 L5B1M2）5 家超市的每周特价，中英双语展示，支持按门店筛选、购物清单勾选（本地持久化）与一键复制。

目标超市：No Frills、Food Basics、FreshCo、大统华 T&T、Oceans。

## 文件职责

| 文件 | 作用 |
|---|---|
| `index.html` | 静态单页前端。读取 `deals.json` 渲染，门店筛选、搜索、购物清单（存 localStorage）、复制清单。 |
| `deals.json` | **前端消费的正式数据**。每周由脚本覆盖写入。结构是 `{validPeriod, updatedAt, deals:[{id, store, cn, en, price, unit, sourceUrl}]}`。 |
| `raw_items.json` | **抓取原始快照（调试/溯源用）**。记录每条命中的商品、来源、以及被拒原因（`rejectReason`）。判断"为什么某商品没上/上错了"看这里。 |
| `scripts/fetch_deals.py` | Python 抓取脚本，零第三方依赖，标准库即可运行。 |
| `.github/workflows/update-deals.yml` | 定时任务：每周四 13:00 UTC（多伦多周四早 8/9 点）自动抓取并提交；也支持在 Actions 页面手动 `Run workflow`。 |

## 数据从哪里来、怎么保证不抓错

数据源是 Flipp / Wishabi 的公开接口：

- 传单列表：`/flipp/flyers?locale=en-ca&postal_code=L5B1M2`
- 商品搜索：`/flipp/items/search?locale=en-ca&postal_code=L5B1M2&q=<关键词>`

早期版本按关键词在全区域搜索、再靠商家名称字符串匹配门店，导致混入大量跨区域门店、宠物食品、调料和半成品。**现在的核心机制**：

1. **动态 flyer 白名单**：每次运行先从传单列表接口读出 5 家目标门店当期 flyer 的 `flyer_id`，只保留 `flyer_id` 在白名单内的商品——从根上挡掉非目标门店（实测一次抓取挡掉 699 条）。
2. **多重净化**：食品大类（`_L1`）校验 + 有效期校验 + 扩展黑名单（宠物/调料/加工品/奶粉饮料等）+ 异常价格 + 去重。
3. **防覆盖保护**：只有净化后条目 ≥ 3 条才覆盖 `deals.json`，否则保留上一次数据，并在日志里说明。批量抓到多少、保留多少、每条被拒原因都写进 `raw_items.json`。

## 本地运行

```bash
python3 scripts/fetch_deals.py
```

会在当前目录重写 `deals.json` 和 `raw_items.json`。想不改正式数据地调试，可先备份 `deals.json`。

## 日常维护

- 页面与数据托管在 Cloudflare Workers（`https://mississauga-deals.gszy84858.workers.dev`），推送到 `main` 后自动部署。
- 本地长期维护：`git pull` 同步脚本生成的 `deals.json` / `raw_items.json` 后再改代码。
- 发现某条特价不对：先查 `raw_items.json` 里该商品名和 `rejectReason`，判断是过滤规则问题还是数据源本身的问题。
- 想加超市：在 `scripts/fetch_deals.py` 的 `MERCHANT_MAP` 里加商家名映射即可。

## 已知限制

- `cn` 字段是基于词典的**尽力翻译**：常见食材/部位已中文化，但品牌名、规格和生僻词仍保留英文，属于中英混排，不是完整中文。要全中文需接入翻译 API 或人工维护完整词表。
- 数据源依赖 Flipp 公开接口的字段结构；若其改版（`_L1`、`valid_to`、`flyer_id` 等字段变化），抓取可能失效，看 `raw_items.json` 和 Actions 日志排查。
