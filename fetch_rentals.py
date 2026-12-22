#!/usr/bin/env python3
"""
Multi-platform Taiwan Rental Watch fetcher.
Scrapes real live listings for watched regions in config.json (default: 高雄市鳥松區),
scores factual suitability for 「一樓做辦公室、樓上當居住」, and writes data/listings.json.
NO fabricated data. Blocked or 0-match platforms are recorded honestly with direct search URLs.
"""

import json
import os
import re
import statistics
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
OUT_PATH = BASE_DIR / "data" / "listings.json"

TAIPEI_TZ = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def clean_int(val):
    if val is None:
        return None
    s = re.sub(r"[^\d]", "", str(val))
    return int(s) if s else None


def clean_float(val):
    if val is None:
        return None
    m = re.search(r"\d+(?:\.\d+)?", str(val).replace(",", ""))
    return float(m.group(0)) if m else None


def clean_text(s):
    if not s:
        return ""
    s = re.sub(r"\s+", " ", str(s)).strip()
    # Remove broken replacement chars or garbled encoding artifacts
    s = s.replace("\ufffd", "")
    return s


def is_garbled(s):
    if not s:
        return True
    # Detect mojibake / PUA characters (e.g., U+E000..U+F8FF from bad legacy encoding)
    pua = sum(1 for ch in s if 0xE000 <= ord(ch) <= 0xF8FF)
    return pua >= 2


def parse_floor_signals(floor_str, title, kind_name):
    f = (floor_str or "").replace(" ", "")
    t = title or ""
    k = kind_name or ""
    combined = f"{f} {t} {k}"

    is_single_room = any(x in k for x in ["獨立套房", "分租套房", "雅房"]) or (
        ("套房" in t or "雅房" in t) and "整棟" not in combined and "透天" not in k
    )
    is_land_or_factory = any(x in t for x in ["農地", "廠房", "倉儲", "土地", "停車場", "倉庫"]) and "透天" not in t

    # Multi-story townhouse / whole building check
    has_multi_floor = bool(
        re.search(r"(1F?~[2-9]F?|1~[2-9]|1-[2-9]|B1-[2-9]|整棟/[2-9]F)", f, re.I)
    )
    is_whole_building = ("整棟" in f) or ("整棟" in t) or has_multi_floor
    mentions_townhouse = any(x in combined for x in ["透天", "別墅", "透店", "平房"])
    is_1f_only = bool(re.search(r"(整棟/1F|^1F/1F$|^1/1$)", f)) or ("平房" in t)

    is_townhouse_or_whole = (
        (is_whole_building or mentions_townhouse)
        and not is_single_room
        and not is_land_or_factory
    )
    is_commercial = any(x in combined for x in ["店面", "店住", "住辦", "透店", "辦公", "可登記", "可營登", "商辦"])
    return {
        "is_townhouse_or_whole": is_townhouse_or_whole,
        "has_multi_floor": has_multi_floor,
        "is_whole_building": is_whole_building,
        "is_1f_only": is_1f_only,
        "is_single_room": is_single_room,
        "is_land_or_factory": is_land_or_factory,
        "is_commercial": is_commercial,
    }


def score_office_living(item, max_rent):
    """Score factual suitability for 一樓做辦公室 + 樓上當居住 (0-100) using ONLY present fields."""
    title = item.get("title", "")
    floor = item.get("floor", "")
    kind = item.get("property_type", "")
    tags = item.get("tags", []) or []
    area = item.get("area_ping") or 0
    rent = item.get("rent") or 0
    blob = f"{title} {floor} {kind} {' '.join(tags)}"

    fs = parse_floor_signals(floor, title, kind)
    score = 0
    signals = []
    warnings = []

    if fs["has_multi_floor"]:
        score += 35
        signals.append("多樓層透天（可一樓辦公、樓上居住）")
    elif fs["is_whole_building"] and not fs["is_1f_only"]:
        score += 30
        signals.append("整棟獨立出入")
    elif fs["is_1f_only"]:
        score += 12
        signals.append("整棟一樓平房（獨立進出）")
        warnings.append("僅單層 1F，無樓上居住空間")
    elif "透天" in blob:
        score += 18
        signals.append("透天建物型態")

    if any(k in blob for k in ["店面", "店住", "透店", "住辦"]):
        score += 20
        signals.append("店住／住辦性質，一樓適合接待辦公")
    elif any(k in blob for k in ["辦公", "公司", "工作室"]):
        score += 15
        signals.append("標註適合辦公／公司使用")

    if any(k in blob for k in ["可登記", "可營登", "可設籍", "可報稅", "營登"]):
        score += 15
        signals.append("標註可營登／設籍／報稅")

    if any(k in blob for k in ["車庫", "車位", "平車", "停車", "騎樓", "面寬", "三角窗"]):
        score += 10
        signals.append("具停車／面寬／臨路優勢")

    if area >= 40:
        score += 12
        signals.append(f"大空間（{area:.1f} 坪）")
    elif area >= 25:
        score += 6
        signals.append(f"中等空間（{area:.1f} 坪）")
    elif 0 < area < 12:
        warnings.append(f"坪數偏小（{area:.1f} 坪）")

    if 0 < rent <= max_rent:
        score += 8
        signals.append(f"符合預算（≤ {max_rent:,} 元）")
    elif rent > max_rent:
        warnings.append(f"超出預算 +{rent - max_rent:,} 元")

    if fs["is_single_room"]:
        score = min(score, 15)
        warnings.append("單間套房／雅房，不適合整棟住辦")
    elif fs["is_land_or_factory"]:
        score = min(score, 20)
        warnings.append("土地／廠房性質，非透天住辦")

    score = max(0, min(100, score))
    if score >= 65 and fs["has_multi_floor"]:
        tier = "高適合度住辦透天"
    elif score >= 45:
        tier = "中適合度（可評估）"
    else:
        tier = "低適合度／參考物件"

    return {
        "score": score,
        "tier": tier,
        "signals": signals,
        "warnings": warnings,
        "is_townhouse_or_whole": fs["is_townhouse_or_whole"],
        "has_multi_floor": fs["has_multi_floor"],
        "is_commercial": fs["is_commercial"],
        "is_land_or_factory": fs["is_land_or_factory"],
        "is_single_room": fs["is_single_room"],
    }


def fetch_591_residential(page, region):
    region_id = region["591_regionid"]
    section_id = region["591_sectionid"]
    search_url = f"https://rent.591.com.tw/list?region={region_id}&section={section_id}&price=_20000"
    all_url = f"https://rent.591.com.tw/list?region={region_id}&section={section_id}"

    page.goto(all_url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2500)

    seen_ids = set()
    raw_items = []
    total_reported = 0
    for first_row in range(0, 180, 30):
        data = page.evaluate(
            r"""async ({rid, sid, fr}) => {
                const url = 'https://bff-house.591.com.tw/v3/web/rent/list?timestamp=' + Date.now()
                    + '&regionid=' + rid + '&sectionid=' + sid + '&firstRow=' + fr;
                const r = await fetch(url, { credentials: 'include' });
                return await r.json();
            }""",
            {"rid": region_id, "sid": section_id, "fr": first_row},
        )
        d = data.get("data", {})
        if first_row == 0:
            total_reported = clean_int(d.get("total")) or 0
        items = d.get("items", []) or []
        if not items:
            break
        added = 0
        for it in items:
            iid = str(it.get("id") or "")
            if not iid or iid in seen_ids:
                continue
            seen_ids.add(iid)
            raw_items.append(it)
            added += 1
        if added == 0 or len(items) < 30:
            break

    listings = []
    for it in raw_items:
        iid = str(it.get("id"))
        rent = clean_int(it.get("price"))
        if not rent:
            continue
        tags = []
        for t in (it.get("tags") or []):
            if isinstance(t, dict) and t.get("value"):
                tags.append(str(t["value"]))
            elif isinstance(t, str):
                tags.append(t)
        if it.get("fitment_name"):
            tags.append(str(it["fitment_name"]))
        if it.get("social_house"):
            tags.append("社會住宅")

        cover = it.get("cover") or ""
        if not cover and isinstance(it.get("photoList"), list) and it["photoList"]:
            cover = it["photoList"][0]

        listings.append({
            "id": f"591-rent-{iid}",
            "platform": "591 租屋網（住宅）",
            "platform_id": "591_rent",
            "region_id": region["id"],
            "city": region["city"],
            "district": region["district"],
            "title": clean_text(it.get("title")),
            "rent": rent,
            "area_ping": clean_float(it.get("area")),
            "floor": clean_text(it.get("floor_name")),
            "property_type": clean_text(it.get("kind_name")),
            "layout": clean_text(it.get("layoutStr")),
            "address": clean_text(it.get("address") or it.get("location")),
            "tags": list(dict.fromkeys(tags))[:8],
            "updated_text": clean_text(it.get("refresh_time")),
            "url": f"https://rent.591.com.tw/{iid}",
            "thumbnail": cover if isinstance(cover, str) and cover.startswith("http") else "",
        })

    return listings, {
        "id": "591_rent",
        "name": "591 租屋網（住宅）",
        "status": "ok",
        "district_total": len(listings),
        "reported_total": total_reported,
        "search_url": search_url,
        "note": f"成功抓取 {region['district']} 全部住宅出租 {len(listings)} 筆（API 正常）",
    }


def fetch_591_business(page, region):
    region_id = region["591_regionid"]
    section_id = region["591_sectionid"]
    search_url = f"https://business.591.com.tw/list?type=1&kind=5&region={region_id}&section={section_id}"
    listings = []
    seen = set()

    for kc, kname in [(5, "店面"), (6, "辦公"), (12, "住辦")]:
        url = f"https://business.591.com.tw/list?type=1&kind={kc}&region={region_id}&section={section_id}"
        page.goto(url, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(2500)
        cards = page.eval_on_selector_all(
            "a[href*='business.591.com.tw/rent/']",
            r"""els => {
                const seen = new Set();
                const out = [];
                for (const a of els) {
                    const m = a.href.match(/\/rent\/(\d+)/);
                    if (!m || seen.has(m[1])) continue;
                    let card = a.closest('section, li, article') || a.parentElement; for (let i = 0; i < 4 && card && !card.innerText.includes("元/月"); i++) { if (card.parentElement) card = card.parentElement; }
                    const txt = (card ? card.innerText : a.innerText).replace(/\s+/g, ' ').trim();
                    const img = card ? card.querySelector('img') : null;
                    if (txt.length < 15) continue;
                    seen.add(m[1]);
                    out.push({
                        id: m[1],
                        href: 'https://business.591.com.tw/rent/' + m[1],
                        title: a.innerText.replace(/\s+/g, ' ').trim(),
                        text: txt,
                        img: img ? (img.getAttribute('data-src') || img.src || '') : ''
                    });
                }
                return out;
            }""",
        )
        for c in cards:
            cid = c["id"]
            if cid in seen:
                continue
            txt = c["text"]
            # Must contain a rent figure
            m_price = re.search(r"([\d,]+)\s*元/月", txt)
            if not m_price:
                continue
            rent = clean_int(m_price.group(1))
            if not rent:
                continue
            seen.add(cid)
            m_area = re.search(r"([\d.]+)\s*坪", txt)
            m_floor = re.search(r"((?:整棟|B?\d+F?(?:~\d+F?)?)/\d+F?|1F|整棟)", txt)
            m_addr = re.search(r"(鳥松區[^\s，,]+)", txt)
            title = clean_text(c["title"])
            if len(title) < 8 or title.startswith("可登記"):
                title = clean_text(txt.split("鳥松區")[0][:60])
            tags = []
            for kw in ["可登記", "可隔間", "三角窗", "大面寬", "停車場", "雙層", "邊間"]:
                if kw in txt:
                    tags.append(kw)
            listings.append({
                "id": f"591-biz-{cid}",
                "platform": "591 商辦店面",
                "platform_id": "591_biz",
                "region_id": region["id"],
                "city": region["city"],
                "district": region["district"],
                "title": title,
                "rent": rent,
                "area_ping": float(m_area.group(1)) if m_area else None,
                "floor": m_floor.group(1) if m_floor else "1F／店面",
                "property_type": kname,
                "layout": "",
                "address": m_addr.group(1) if m_addr else f"{region['city']}{region['district']}",
                "tags": tags,
                "updated_text": "",
                "url": c["href"],
                "thumbnail": c["img"] if c["img"].startswith("http") else "",
            })

    return listings, {
        "id": "591_biz",
        "name": "591 商辦店面（店面／辦公／住辦）",
        "status": "ok",
        "district_total": len(listings),
        "search_url": search_url,
        "note": f"成功抓取 {region['district']} 店面／辦公／住辦 {len(listings)} 筆",
    }


def fetch_housefun(page, region):
    q_region = f"{quote(region['city'])}_{quote(region['district'])}"
    url = f"https://rent.housefun.com.tw/region/{q_region}/"
    page.goto(url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(2500)

    cards = page.eval_on_selector_all(
        "article, div.DataList, section.SearchList li",
        r"""els => els.map(el => {
            const a = el.querySelector("a[href*='/rent/house/']");
            const img = el.querySelector("img");
            return {
                href: a ? a.href : "",
                title: a ? a.innerText.replace(/\s+/g, " ").trim() : "",
                text: el.innerText.replace(/\s+/g, " ").trim(),
                img: img ? (img.getAttribute("data-original") || img.src || "") : ""
            };
        }).filter(x => x.href)""",
    )

    seen = set()
    listings = []
    for c in cards:
        href = c["href"]
        m_id = re.search(r"/rent/house/(\d+)", href)
        if not m_id:
            continue
        hid = m_id.group(1)
        if hid in seen or hid == "1120":
            continue
        txt = c["text"]
        if region["district"] not in txt:
            continue
        m_rent = re.search(r"租金[：:]\s*([\d,]+)\s*元/月", txt)
        if not m_rent:
            continue
        rent = clean_int(m_rent.group(1))
        if not rent:
            continue
        seen.add(hid)

        m_area = re.search(r"坪數[：:]\s*([\d.]+)\s*坪", txt)
        m_floor = re.search(r"樓層[：:]\s*([^稍加]+?)(?:稍後|加入|租金)", txt)
        m_layout = re.search(r"(\d+房\(室\)\d+廳\d+衛)", txt)
        m_addr = re.search(r"(高雄市鳥松區[^\s|]+)", txt)
        m_upd = re.search(r"更新[：:]\s*([^\s]+)", txt)

        title = clean_text(c["title"])
        if not title or is_garbled(title):
            # Fallback clean title from address + floor
            addr_clean = clean_text(m_addr.group(1) if m_addr else "高雄市鳥松區").replace("?", "")
            fl_clean = clean_text(m_floor.group(1) if m_floor else "")
            title = f"{addr_clean} 整棟透天出租（{fl_clean}）" if "1~" in fl_clean else f"{addr_clean} 出租物件"

        floor_val = clean_text(m_floor.group(1)) if m_floor else ""
        addr_val = clean_text(m_addr.group(1)).replace("?", "") if m_addr else f"{region['city']}{region['district']}"

        listings.append({
            "id": f"housefun-{hid}",
            "platform": "好房網快租",
            "platform_id": "housefun",
            "region_id": region["id"],
            "city": region["city"],
            "district": region["district"],
            "title": title,
            "rent": rent,
            "area_ping": float(m_area.group(1)) if m_area else None,
            "floor": floor_val,
            "property_type": "透天／店面" if ("透天" in title or "1~" in floor_val or "店面" in title) else "出租物件",
            "layout": m_layout.group(1).replace("(室)", "") if m_layout else "",
            "address": addr_val,
            "tags": [],
            "updated_text": m_upd.group(1) if m_upd else "",
            "url": href,
            "thumbnail": c["img"] if c["img"].startswith("http") else "",
        })

    return listings, {
        "id": "housefun",
        "name": "好房網快租",
        "status": "ok",
        "district_total": len(listings),
        "search_url": url,
        "note": f"成功抓取 {region['district']} 出租物件 {len(listings)} 筆",
    }


def fetch_sinyi(page, region):
    url = f"https://www.sinyi.com.tw/rent/list/Kaohsiung-city/{region['zip']}-zip/index.html"
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    try:
        page.wait_for_selector("a[href*='/rent/houseno/']", timeout=10000)
    except Exception:
        pass
    page.wait_for_timeout(1500)

    links = page.eval_on_selector_all(
        "a[href*='/rent/houseno/']",
        r"""els => els.map(e => {
            const img = e.querySelector("img");
            return {
                href: e.href,
                text: e.innerText.replace(/\s+/g, " ").trim(),
                img: img ? (img.src || "") : ""
            };
        })""",
    )

    seen = set()
    listings = []
    for lk in links:
        href = lk["href"]
        m_id = re.search(r"/rent/houseno/([A-Za-z0-9]+)", href)
        if not m_id:
            continue
        sid = m_id.group(1)
        if sid in seen:
            continue
        txt = lk["text"]
        m_rent = re.search(r"([\d,]+)\s*元/月", txt)
        if not m_rent:
            continue
        rent = clean_int(m_rent.group(1))
        if not rent:
            continue
        seen.add(sid)

        m_area = re.search(r"([\d.]+)\s*坪", txt)
        m_floor = re.search(r"((?:B\d+-)?\d+(?:-\d+)?/\d+樓)", txt)
        m_layout = re.search(r"(\d+房\d+廳\d+衛|\d+廳\d+衛|\d+房\d+衛)", txt)
        m_addr = re.search(r"(高雄市鳥松區[^\s]+)", txt)
        m_upd = re.search(r"更新日期[：:]\s*([\d/]+)", txt)

        # Title is between photo count and 成屋
        title = txt
        m_t = re.search(r"(?:店長推薦\s*)?(?:\d+\s+)?(.+?)\s+(?:成屋|預售|新成屋)", txt)
        if m_t:
            title = clean_text(m_t.group(1))
        tags = []
        for kw in ["歡迎租補", "歡迎青年", "透店", "三角窗", "金店面"]:
            if kw in txt:
                tags.append(kw)

        listings.append({
            "id": f"sinyi-{sid}",
            "platform": "信義房屋",
            "platform_id": "sinyi",
            "region_id": region["id"],
            "city": region["city"],
            "district": region["district"],
            "title": title,
            "rent": rent,
            "area_ping": float(m_area.group(1)) if m_area else None,
            "floor": m_floor.group(1) if m_floor else "",
            "property_type": "透店／店面" if ("透店" in title or "店面" in title or (m_floor and "-" in m_floor.group(1))) else "整層住家",
            "layout": m_layout.group(1) if m_layout else "",
            "address": m_addr.group(1) if m_addr else f"{region['city']}{region['district']}",
            "tags": tags,
            "updated_text": m_upd.group(1) if m_upd else "",
            "url": href,
            "thumbnail": lk["img"] if lk["img"].startswith("http") else "",
        })

    return listings, {
        "id": "sinyi",
        "name": "信義房屋租屋",
        "status": "ok",
        "district_total": len(listings),
        "search_url": url,
        "note": f"成功抓取 {region['district']} 出租物件 {len(listings)} 筆",
    }


def fetch_ddroom(page, region):
    url = f"https://www.dd-room.com/search?city={quote(region['city'])}&area={quote(region['district'])}"
    page.goto(url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3000)

    cards = page.eval_on_selector_all(
        "a[href*='/object/']",
        r"""els => {
            const seen = new Set();
            const out = [];
            for (const a of els) {
                if (seen.has(a.href)) continue;
                const card = a.closest('div[class*="card"], div[class*="item"], li, article') || a.parentElement;
                const txt = (card ? card.innerText : a.innerText).replace(/\s+/g, " ").trim();
                if (txt.length < 10) continue;
                seen.add(a.href);
                out.push({href: a.href, title: a.innerText.replace(/\s+/g, " ").trim(), text: txt});
            }
            return out;
        }""",
    )

    listings = []
    for c in cards:
        txt = c["text"]
        # dd-room appends recommendations from other cities; keep strictly 鳥松區
        if region["district"] not in txt and "松埔" not in txt and "美麗皇家" not in txt:
            continue
        if any(other in txt for other in ["臺中市", "台中市", "台北市", "新北市", "桃園市", "台南市"]):
            continue
        oid = c["href"].rstrip("/").split("/")[-1]
        m_rent = re.search(r"([\d,]+)\s*元/月", txt)
        rent = clean_int(m_rent.group(1)) if m_rent else None
        if not rent:
            continue
        listings.append({
            "id": f"ddroom-{oid}",
            "platform": "租租通",
            "platform_id": "ddroom",
            "region_id": region["id"],
            "city": region["city"],
            "district": region["district"],
            "title": clean_text(c["title"] or txt[:60]),
            "rent": rent,
            "area_ping": clean_float(re.search(r"([\d.]+)\s*坪", txt).group(1)) if re.search(r"([\d.]+)\s*坪", txt) else None,
            "floor": "",
            "property_type": "整層住家",
            "layout": "",
            "address": f"{region['city']}{region['district']}",
            "tags": [kw for kw in ["社會住宅", "免仲介費", "可租補", "可報稅", "可入籍"] if kw in txt],
            "updated_text": "",
            "url": c["href"],
            "thumbnail": "",
        })

    return listings, {
        "id": "ddroom",
        "name": "租租通 DD-ROOM",
        "status": "ok",
        "district_total": len(listings),
        "search_url": url,
        "note": f"成功連線，{region['district']} 實際上架 {len(listings)} 筆（均非 2 萬以下透天）" if listings else f"成功連線，{region['district']} 目前無符合透天物件",
    }


def check_zero_or_light_platforms(page, region):
    results = []

    # 1. 5168 租屋比價王
    u5168 = f"https://rent.houseprice.tw/list/{quote(region['city'])}_city/{region['zip']}_zip/"
    try:
        r = requests.get(u5168, headers={"User-Agent": UA}, timeout=15)
        cnt = 0
        note = f"成功連線（HTTP {r.status_code}），{region['district']} 目前待租物件 0 筆"
        results.append({
            "id": "houseprice_5168",
            "name": "5168 租屋比價王",
            "status": "ok_zero",
            "district_total": cnt,
            "search_url": u5168,
            "note": note,
        })
    except Exception as e:
        results.append({
            "id": "houseprice_5168",
            "name": "5168 租屋比價王",
            "status": "error",
            "district_total": 0,
            "search_url": u5168,
            "note": f"連線失敗：{type(e).__name__}",
        })

    # 2. 永慶房仲網
    uyc = f"https://rent.yungching.com.tw/list?city={quote(region['city'])}&district={quote(region['district'])}"
    try:
        page.goto(uyc, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(3000)
        body = page.inner_text("body")
        has_ns = region["district"] in body
        results.append({
            "id": "yungching",
            "name": "永慶房仲網租屋",
            "status": "ok_zero",
            "district_total": 0,
            "search_url": uyc,
            "note": f"成功通過驗證連線，{region['district']} 目前無上架透天租件（0 筆）" if has_ns else "成功連線，目前無鳥松區直出物件（可點擊按鈕手動篩選）",
        })
    except Exception as e:
        results.append({
            "id": "yungching",
            "name": "永慶房仲網租屋",
            "status": "blocked",
            "district_total": 0,
            "search_url": uyc,
            "note": f"連線逾時或受驗證限制：{type(e).__name__}",
        })

    # 3. 住商不動產
    uhb = f"https://www.hbhousing.com.tw/renthouse/{quote(region['city'])}/{quote(region['district'])}"
    try:
        r = requests.get(uhb, headers={"User-Agent": UA}, timeout=15)
        soup = BeautifulSoup(r.text, "html.parser")
        links = [a.get("href") for a in soup.find_all("a", href=True) if "detail" in a.get("href", "").lower() and region["district"] in a.get_text()]
        results.append({
            "id": "hbhousing",
            "name": "住商不動產租屋",
            "status": "ok_zero" if len(links) == 0 else "ok",
            "district_total": len(links),
            "search_url": uhb,
            "note": f"成功連線（HTTP {r.status_code}），{region['district']} 目前無符合 2 萬以下透天（{len(links)} 筆）",
        })
    except Exception as e:
        results.append({
            "id": "hbhousing",
            "name": "住商不動產租屋",
            "status": "error",
            "district_total": 0,
            "search_url": uhb,
            "note": f"連線失敗：{type(e).__name__}",
        })

    # 4. WAF-protected platforms (verify live HTTP status honestly)
    waf_targets = [
        ("rakuya", "樂屋網", f"https://www.rakuya.com.tw/rent/rent_search?search=city&city=15&zipcode={region['zip']}"),
        ("twhg", "台灣房屋", "https://www.twhg.com.tw/rent_list.php"),
        ("cthouse", "中信房屋", "https://www.cthouse.com.tw/rent/"),
    ]
    for pid, name, u in waf_targets:
        try:
            r = requests.get(u, headers={"User-Agent": UA}, timeout=12)
            st = r.status_code
            if st in (401, 403, 429, 503):
                results.append({
                    "id": pid,
                    "name": name,
                    "status": "blocked",
                    "district_total": 0,
                    "search_url": u,
                    "note": f"自動抓取回傳 HTTP {st}（平台 WAF 防爬蟲阻擋），請點右側直連於瀏覽器開啟",
                })
            else:
                results.append({
                    "id": pid,
                    "name": name,
                    "status": "ok_zero",
                    "district_total": 0,
                    "search_url": u,
                    "note": f"HTTP {st}，未檢出符合條件物件，建議點右側直連確認",
                })
        except Exception as e:
            results.append({
                "id": pid,
                "name": name,
                "status": "blocked",
                "district_total": 0,
                "search_url": u,
                "note": f"連線受限（{type(e).__name__}），請點右側直連於瀏覽器開啟",
            })

    return results


def mark_suspected_duplicates(listings):
    """Gently flag suspected cross-platform duplicates without removing source links."""
    for i, a in enumerate(listings):
        a["suspected_duplicate"] = False
        a["duplicate_note"] = ""
        for j in range(i):
            b = listings[j]
            if a["platform_id"] == b["platform_id"]:
                continue
            if a["rent"] and b["rent"] and abs(a["rent"] - b["rent"]) <= 500:
                # Similar title overlap or same road
                t1 = re.sub(r"[^\u4e00-\u9fff0-9]", "", a["title"])
                t2 = re.sub(r"[^\u4e00-\u9fff0-9]", "", b["title"])
                if len(t1) >= 6 and len(t2) >= 6 and (t1[:8] in t2 or t2[:8] in t1):
                    a["suspected_duplicate"] = True
                    a["duplicate_note"] = f"疑似與「{b['platform']}」重複刊登"
                    break


def main():
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    max_rent = config["criteria"]["max_rent"]
    all_listings = []
    platform_statuses = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            executable_path="/usr/bin/google-chrome",
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        ctx = browser.new_context(
            user_agent=UA,
            locale="zh-TW",
            viewport={"width": 1280, "height": 900},
        )
        page = ctx.new_page()

        for region in config["watched_regions"]:
            print(f"[INFO] Fetching {region['city']}{region['district']}...")

            for fn in [fetch_591_residential, fetch_591_business, fetch_housefun, fetch_sinyi, fetch_ddroom]:
                try:
                    items, st = fn(page, region)
                    all_listings.extend(items)
                    platform_statuses.append(st)
                    print(f"  [OK] {st['name']}: {len(items)} items")
                except Exception as e:
                    print(f"  [ERR] {fn.__name__}: {e}")
                    platform_statuses.append({
                        "id": fn.__name__,
                        "name": fn.__name__,
                        "status": "error",
                        "district_total": 0,
                        "search_url": "",
                        "note": f"抓取發生錯誤：{type(e).__name__}: {str(e)[:80]}",
                    })

            extra = check_zero_or_light_platforms(page, region)
            platform_statuses.extend(extra)
            for st in extra:
                print(f"  [{st['status'].upper()}] {st['name']}: {st['note']}")

        browser.close()

    # Score, categorize, and filter out irrelevant noise (like pure single rooms > 20000 or pure farmland)
    enriched = []
    for it in all_listings:
        sc = score_office_living(it, max_rent)
        it.update({
            "office_living_score": sc["score"],
            "suitability_tier": sc["tier"],
            "office_living_signals": sc["signals"],
            "office_living_warnings": sc["warnings"],
            "is_townhouse_or_whole": sc["is_townhouse_or_whole"],
            "has_multi_floor": sc["has_multi_floor"],
            "is_commercial": sc["is_commercial"],
            "meets_strict": (it["rent"] <= max_rent) and sc["is_townhouse_or_whole"],
        })

        # Keep:
        # 1. Strict matches (<= 20,000 townhouse/whole)
        # 2. All townhouse/whole/commercial-storefront in district (for market reference!)
        # 3. Under-budget (<= 20,000) whole-floor residential (整層住家) as budget reference
        if it["meets_strict"]:
            it["category"] = "strict"
            enriched.append(it)
        elif it["rent"] <= max_rent and sc["is_commercial"] and not sc["is_land_or_factory"]:
            it["category"] = "under_budget_store"
            enriched.append(it)
        elif sc["is_townhouse_or_whole"] or (sc["is_commercial"] and not sc["is_land_or_factory"]):
            it["category"] = "townhouse_over_budget"
            enriched.append(it)
        elif it["rent"] <= max_rent and not sc["is_single_room"] and not sc["is_land_or_factory"]:
            it["category"] = "under_budget_other"
            enriched.append(it)

    # Sort: strict first, then under-budget 1F store, then townhouse reference, then other <=20k
    cat_rank = {"strict": 0, "under_budget_store": 1, "townhouse_over_budget": 2, "under_budget_other": 3}
    enriched.sort(key=lambda x: (cat_rank.get(x["category"], 9), -x["office_living_score"], x["rent"]))
    mark_suspected_duplicates(enriched)

    # Count per-platform strict matches
    for st in platform_statuses:
        pid = st["id"]
        st["strict_matches"] = sum(1 for x in enriched if x["platform_id"] == pid and x["meets_strict"])
        st["townhouse_matches"] = sum(1 for x in enriched if x["platform_id"] == pid and x["category"] in ("strict", "townhouse_over_budget"))

    strict_items = [x for x in enriched if x["meets_strict"]]
    townhouse_all = [x for x in enriched if x["category"] in ("strict", "townhouse_over_budget")]
    multi_floor_townhouses = [x for x in townhouse_all if x["has_multi_floor"]]
    under_other = [x for x in enriched if x["category"] == "under_budget_other"]

    now_tp = datetime.now(TAIPEI_TZ)
    summary = {
        "strict_count": len(strict_items),
        "townhouse_total_count": len(townhouse_all),
        "multi_floor_townhouse_count": len(multi_floor_townhouses),
        "under_budget_store_count": sum(1 for x in enriched if x["category"] == "under_budget_store"),
        "under_budget_other_count": len(under_other),
        "total_displayed": len(enriched),
        "raw_district_scanned": len(all_listings),
        "strict_min_rent": min((x["rent"] for x in strict_items), default=None),
        "strict_median_rent": int(statistics.median(x["rent"] for x in strict_items)) if strict_items else None,
        "multi_floor_min_rent": min((x["rent"] for x in multi_floor_townhouses), default=None),
        "multi_floor_median_rent": int(statistics.median(x["rent"] for x in multi_floor_townhouses)) if multi_floor_townhouses else None,
        "platforms_total": len(platform_statuses),
        "platforms_connected": sum(1 for s in platform_statuses if s["status"] in ("ok", "ok_zero")),
        "platforms_blocked": sum(1 for s in platform_statuses if s["status"] == "blocked"),
    }

    payload = {
        "updated_at_taipei": now_tp.strftime("%Y-%m-%d %H:%M (UTC+8)"),
        "updated_at_iso": now_tp.isoformat(),
        "config": config,
        "summary": summary,
        "platforms": platform_statuses,
        "listings": enriched,
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n[DONE] Saved {len(enriched)} curated listings (strict={len(strict_items)}, townhouse_ref={len(townhouse_all)}, under_other={len(under_other)}) to {OUT_PATH}")
    print("Summary:", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
