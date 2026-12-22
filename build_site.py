#!/usr/bin/env python3
"""
Static site generator for 租屋觀測網 (web10.subsidyking.tw).
Reads data/listings.json and generates index.html, CNAME, robots.txt, sitemap.xml, and llms.txt.
"""

import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "data" / "listings.json"


def generate_html(data):
    cfg = data["config"]
    s = data["summary"]
    updated = data["updated_at_taipei"]
    domain = cfg["domain"]
    ga_id = cfg["ga_id"]

    strict_cnt = s["strict_count"]
    store_cnt = s.get("under_budget_store_count", 0)
    mf_cnt = s["multi_floor_townhouse_count"]
    mf_min = f"{s['multi_floor_min_rent']:,}" if s.get("multi_floor_min_rent") else "—"
    mf_med = f"{s['multi_floor_median_rent']:,}" if s.get("multi_floor_median_rent") else "—"
    under20_total = strict_cnt + store_cnt + s["under_budget_other_count"]

    insight_html = (
        f"<strong>即時市場觀測摘要（高雄市鳥松區）：</strong>本次掃描 {s['platforms_total']} 個公開租屋來源（成功連線 {s['platforms_connected']} 個、掃描區內 {s['raw_district_scanned']} 筆租件）。"
        f"目前 <strong>20,000 元以下整棟／平房</strong>僅有 <strong>{strict_cnt} 筆</strong>（單層 1F 平房 6,000 元），另查獲 <strong>{store_cnt} 筆</strong> 20,000 元以下一樓店面（14,500～15,000 元）。"
        f"若需<strong>多樓層整棟透天（真正一樓辦公＋樓上居住）</strong>，目前鳥松區市場起租價為 <strong>{mf_min} 元/月</strong>（中位數 {mf_med} 元/月，共觀測到 {mf_cnt} 筆）。"
        "以下清單預設優先列出符合預算與透天住辦行情，所有物件皆直連原平台，絕無虛構資料。"
    )

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>租屋觀測網｜高雄市鳥松區 20,000 元以下透天住辦觀測</title>
  <meta name="description" content="追蹤 591 與台灣各公開租屋平台，即時觀測高雄市鳥松區 20,000 元以下透天厝與一樓辦公、樓上居住之住辦租件行情。維護：仁禾管理顧問。" />
  <link rel="canonical" href="https://{domain}/" />
  <meta property="og:title" content="租屋觀測網｜高雄市鳥松區透天住辦即時觀測" />
  <meta property="og:description" content="整合 591、好房網、信義、永慶、5168、租租通等公開租屋平台，追蹤高雄市鳥松區 20,000 元以下透天厝與住辦行情。" />
  <meta property="og:type" content="website" />
  <meta property="og:url" content="https://{domain}/" />
  <link rel="stylesheet" href="./styles.css" />
  <!-- Google tag (gtag.js) -->
  <script async src="https://www.googletagmanager.com/gtag/js?id={ga_id}"></script>
  <script>
    window.dataLayer = window.dataLayer || [];
    function gtag(){{dataLayer.push(arguments);}}
    gtag('js', new Date());
    gtag('config', '{ga_id}');
  </script>
</head>
<body>
  <header class="site-header">
    <div class="container header-inner">
      <div>
        <div class="brand-eyebrow">TAIWAN RENTAL WATCH · 公開租屋平台即時觀測</div>
        <h1>租屋觀測網</h1>
        <p class="site-subtitle">鎖定目標：高雄市鳥松區｜月租 20,000 元以下透天厝（一樓辦公、樓上居住）</p>
      </div>
      <div class="header-badges">
        <span class="header-pill">觀測區域：高雄市鳥松區</span>
        <span class="header-pill">預算基準：≤ 20,000 元/月</span>
        <span class="header-pill">更新：{updated}</span>
      </div>
    </div>
  </header>

  <main class="container">
    <section class="kpi-strip" aria-label="觀測摘要指標">
      <div class="kpi-card">
        <div class="kpi-label">符合「≤2萬整棟／平房」</div>
        <div class="kpi-value accent">{strict_cnt} 筆</div>
        <div class="kpi-sub">另含 ≤2萬一樓店面 {store_cnt} 筆</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">鳥松多樓層透天起租行情</div>
        <div class="kpi-value">{mf_min} 元</div>
        <div class="kpi-sub">共觀測 {mf_cnt} 筆多樓層透天（中位數 {mf_med} 元）</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">成功連線抓取平台</div>
        <div class="kpi-value">{s['platforms_connected']} / {s['platforms_total']}</div>
        <div class="kpi-sub">{s['platforms_blocked']} 個受防爬蟲限制（附一鍵直連）</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">最後更新（台北時間）</div>
        <div class="kpi-value" style="font-size:1.15rem;padding-top:6px;">{updated}</div>
        <div class="kpi-sub">本次掃描鳥松區共 {s['raw_district_scanned']} 筆租件</div>
      </div>
    </section>

    <div class="insight-banner">
      {insight_html}
    </div>

    <section class="filter-panel" aria-label="篩選與排序工具">
      <div class="mode-tabs" role="tablist">
        <button class="mode-tab active" data-mode="all" type="button">全部精選觀測（{s['total_displayed']}）</button>
        <button class="mode-tab" data-mode="strict" type="button">嚴格符合 ≤2萬整棟／平房（{strict_cnt}）</button>
        <button class="mode-tab" data-mode="under20k" type="button">所有 ≤2萬物件含店面與整層（{under20_total}）</button>
        <button class="mode-tab" data-mode="townhouse" type="button">鳥松透天／店住全價位行情（{s['townhouse_total_count']}）</button>
      </div>
      <div class="filter-grid">
        <div class="filter-group">
          <label for="filterRegion">觀測地區</label>
          <select id="filterRegion">
            <option value="all">全部已設定區域</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="filterRent">月租上限</label>
          <select id="filterRent">
            <option value="0" selected>不限（依分類優先排序）</option>
            <option value="20000">≤ 20,000 元（目標預算）</option>
            <option value="30000">≤ 30,000 元（含近預算透天）</option>
            <option value="40000">≤ 40,000 元</option>
            <option value="60000">≤ 60,000 元</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="filterSuitability">住辦適合度篩選</label>
          <select id="filterSuitability">
            <option value="all">全部適合度</option>
            <option value="high">高度適合住辦（≥ 65 分）</option>
            <option value="multifloor">多樓層透天（1F辦公＋樓上居住）</option>
            <option value="commercial">含店面／住辦／可登記屬性</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="filterPlatform">來源平台</label>
          <select id="filterPlatform">
            <option value="all">全部來源平台</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="filterKeyword">關鍵字（路名／特色）</label>
          <input id="filterKeyword" type="search" placeholder="如：文前路、本館路、可登記、車位" />
        </div>
        <div class="filter-group">
          <label for="filterSort">排序方式</label>
          <select id="filterSort">
            <option value="recommended">預設（符合條件＋住辦適合度）</option>
            <option value="rent_asc">月租：由低到高</option>
            <option value="rent_desc">月租：由高到低</option>
            <option value="area_desc">坪數：由大到小</option>
            <option value="score_desc">住辦適合度：由高到低</option>
          </select>
        </div>
      </div>
    </section>

    <div class="results-meta">
      <div id="resultCount">載入即時觀測資料中…</div>
      <button id="resetFilters" class="btn-reset" type="button">重設篩選條件</button>
    </div>

    <section id="listingGrid" class="listing-grid" aria-live="polite"></section>

    <section class="section-panel" id="platforms">
      <h2>各平台抓取狀態與一鍵直連</h2>
      <p class="section-desc">每次更新皆實測各公開租屋平台之連線與區內待租筆數。綠點代表成功抓取資料、琥珀點代表連線正常但目前區內 0 筆符合、磚紅點代表平台 WAF 防爬蟲阻擋（可直接點右側按鈕以瀏覽器開啟預篩搜尋頁）。</p>
      <div id="platformGrid" class="platform-grid"></div>
    </section>

    <section class="section-panel" id="criteria">
      <h2>觀測條件說明與擴充方式</h2>
      <div class="criteria-grid">
        <div class="criteria-box">
          <h3>目前鎖定條件</h3>
          <ul>
            <li><strong>地區：</strong>高雄市鳥松區（郵遞區號 833）</li>
            <li><strong>預算基準：</strong>月租 20,000 元以下</li>
            <li><strong>建物需求：</strong>透天厝／整棟／店住透天</li>
            <li><strong>使用情境：</strong>一樓作為辦公室、樓上作為居住空間</li>
          </ul>
        </div>
        <div class="criteria-box">
          <h3>住辦適合度評分依據</h3>
          <p>評分僅依據各平台原物件欄位之客觀訊號加權，絕不捏造屬性：包含是否為多樓層透天（1F~3F/4F 或整棟）、是否具店面／住辦性質、是否標註可營登／設籍／報稅、是否含車位／面寬、以及坪數與預算符合度。</p>
        </div>
        <div class="criteria-box">
          <h3>如何新增其他觀測地區</h3>
          <p>本站在專案根目錄透過 <code>config.json</code> 管理 <code>watched_regions</code> 陣列，只要新增縣市、行政區與 591 區域代碼並執行更新腳本，即可自動納入前端地區切換選單與多平台抓取清單。</p>
        </div>
      </div>
    </section>
  </main>

  <footer class="site-footer">
    <div class="container footer-inner">
      <div>
        <strong>租屋觀測網</strong>｜維護：仁禾管理顧問｜所有物件資料與價格以原租屋平台最新公告為準。
      </div>
      <div>
        聯絡信箱：<a href="mailto:{cfg['contact_email']}">{cfg['contact_email']}</a> ｜
        LINE：<a href="{cfg['contact_line']}" target="_blank" rel="noopener noreferrer">加 LINE 洽詢</a>
      </div>
    </div>
  </footer>

  <script src="./app.js"></script>
</body>
</html>
"""


def main():
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    domain = data["config"]["domain"]
    updated_date = data["updated_at_iso"][:10]

    (BASE_DIR / "index.html").write_text(generate_html(data), encoding="utf-8")
    (BASE_DIR / "CNAME").write_text(f"{domain}\n", encoding="utf-8")
    (BASE_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: https://{domain}/sitemap.xml\n",
        encoding="utf-8",
    )
    (BASE_DIR / "sitemap.xml").write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://{domain}/</loc>
    <lastmod>{updated_date}</lastmod>
    <changefreq>daily</changefreq>
    <priority>1.0</priority>
  </url>
</urlset>
""",
        encoding="utf-8",
    )
    (BASE_DIR / "llms.txt").write_text(
        f"""# 租屋觀測網（https://{domain}/）
> 追蹤 591 與台灣各公開租屋平台，即時觀測高雄市鳥松區 20,000 元以下透天厝（一樓辦公、樓上居住）與住辦行情。

- 維護：仁禾管理顧問
- 聯絡信箱：tommyliu2009@gmail.com
- LINE：https://line.me/ti/p/~tommyliu2009
- 最後更新：{data['updated_at_taipei']}
- 資料來源 JSON：https://{domain}/data/listings.json
""",
        encoding="utf-8",
    )
    print(f"[OK] Built static site for https://{domain}/ ({data['summary']['total_displayed']} listings).")


if __name__ == "__main__":
    main()
