(async function () {
  const res = await fetch("./data/listings.json?v=" + Date.now());
  const payload = await res.json();
  const listings = payload.listings || [];
  const platforms = payload.platforms || [];
  const regions = (payload.config && payload.config.watched_regions) || [];

  const regionSelect = document.getElementById("filterRegion");
  regions.forEach((r) => {
    const opt = document.createElement("option");
    opt.value = r.id;
    opt.textContent = r.city + r.district;
    regionSelect.appendChild(opt);
  });

  const platformSelect = document.getElementById("filterPlatform");
  const seenPlat = new Set();
  listings.forEach((x) => {
    if (!seenPlat.has(x.platform_id)) {
      seenPlat.add(x.platform_id);
      const opt = document.createElement("option");
      opt.value = x.platform_id;
      opt.textContent = x.platform;
      platformSelect.appendChild(opt);
    }
  });

  let activeMode = "all";
  const modeTabs = document.querySelectorAll(".mode-tab");
  const rentSelect = document.getElementById("filterRent");
  const suitSelect = document.getElementById("filterSuitability");
  const searchInput = document.getElementById("filterKeyword");
  const sortSelect = document.getElementById("filterSort");
  const resetBtn = document.getElementById("resetFilters");
  const grid = document.getElementById("listingGrid");
  const countLabel = document.getElementById("resultCount");

  function esc(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function catBadge(cat) {
    if (cat === "strict") return '<span class="badge badge-strict">符合 ≤2萬整棟／平房</span>';
    if (cat === "under_budget_store") return '<span class="badge badge-store">≤2萬一樓店面參考</span>';
    if (cat === "townhouse_over_budget") return '<span class="badge badge-ref">鳥松透天／店住行情</span>';
    return '<span class="badge badge-ref">≤2萬整層住家備選</span>';
  }

  function renderListings() {
    const regionVal = regionSelect.value;
    const maxRentVal = Number(rentSelect.value || 0);
    const suitVal = suitSelect.value;
    const platVal = platformSelect.value;
    const kw = (searchInput.value || "").trim().toLowerCase();
    const sortVal = sortSelect.value;

    let items = listings.filter((x) => {
      if (regionVal !== "all" && x.region_id !== regionVal) return false;
      if (activeMode === "strict" && x.category !== "strict") return false;
      if (activeMode === "under20k" && x.rent > 20000) return false;
      if (activeMode === "townhouse" && !(x.category === "strict" || x.category === "townhouse_over_budget")) return false;
      if (maxRentVal > 0 && x.rent > maxRentVal) return false;
      if (suitVal === "high" && x.office_living_score < 65) return false;
      if (suitVal === "multifloor" && !x.has_multi_floor) return false;
      if (suitVal === "commercial" && !x.is_commercial) return false;
      if (platVal !== "all" && x.platform_id !== platVal) return false;
      if (kw) {
        const hay = [x.title, x.address, x.floor, x.property_type, x.platform, ...(x.tags || []), ...(x.office_living_signals || [])].join(" ").toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });

    const catRank = { strict: 0, under_budget_store: 1, townhouse_over_budget: 2, under_budget_other: 3 };
    if (sortVal === "recommended") {
      items.sort((a, b) => (catRank[a.category] - catRank[b.category]) || (b.office_living_score - a.office_living_score) || (a.rent - b.rent));
    } else if (sortVal === "rent_asc") {
      items.sort((a, b) => a.rent - b.rent);
    } else if (sortVal === "rent_desc") {
      items.sort((a, b) => b.rent - a.rent);
    } else if (sortVal === "area_desc") {
      items.sort((a, b) => (b.area_ping || 0) - (a.area_ping || 0));
    } else if (sortVal === "score_desc") {
      items.sort((a, b) => b.office_living_score - a.office_living_score || a.rent - b.rent);
    }

    countLabel.textContent = "目前顯示 " + items.length + " 筆物件（共觀測 " + listings.length + " 筆精選物件）";

    if (!items.length) {
      grid.innerHTML = '<div class="empty-state"><strong>目前篩選條件下無符合的即時物件。</strong><br>高雄市鳥松區 20,000 元以下多樓層整棟透天目前市場稀缺，可點選上方「鳥松透天／店住行情」或放寬租金上限查看最新行情。</div>';
      return;
    }

    grid.innerHTML = items.map((x) => {
      const areaText = x.area_ping ? (x.area_ping + " 坪") : "未標示";
      const signalsHtml = (x.office_living_signals || []).map((s) => '<span class="signal-chip">' + esc(s) + '</span>').join("");
      const warnsHtml = (x.office_living_warnings || []).map((w) => '<span class="warn-chip">' + esc(w) + '</span>').join("");
      const dupHtml = x.suspected_duplicate ? '<span class="badge badge-dup">' + esc(x.duplicate_note) + '</span>' : "";
      const layoutHtml = x.layout ? '<span>格局：<strong>' + esc(x.layout) + '</strong></span>' : "";
      const updText = x.updated_text ? ("平台更新：" + esc(x.updated_text)) : "即時抓取自原平台";
      return '<article class="card ' + (x.category === "strict" ? "strict-card" : "") + '">'
        + '<div class="card-top"><div class="badges-row">' + catBadge(x.category) + '<span class="badge badge-platform">' + esc(x.platform) + '</span>' + dupHtml + '</div>'
        + '<div class="rent-box"><div class="rent-num">' + Number(x.rent).toLocaleString() + '</div><div class="rent-unit">元 / 月</div></div></div>'
        + '<h3 class="card-title">' + esc(x.title) + '</h3>'
        + '<div class="specs-row"><span>坪數：<strong>' + esc(areaText) + '</strong></span><span>樓層：<strong>' + esc(x.floor || "未標示") + '</strong></span><span>型態：<strong>' + esc(x.property_type || "出租") + '</strong></span>' + layoutHtml + '<span>地址：<strong>' + esc(x.address || (x.city + x.district)) + '</strong></span></div>'
        + '<div class="score-block"><div class="score-head"><span>一樓辦公＋樓上居住適合度：' + esc(x.suitability_tier) + '</span><span>' + x.office_living_score + ' / 100</span></div>'
        + '<div class="score-bar"><div class="score-fill" style="width:' + x.office_living_score + '%"></div></div>'
        + '<div class="signals-list">' + signalsHtml + warnsHtml + '</div></div>'
        + '<div class="card-footer"><span class="updated-note">' + updText + '</span>'
        + '<a class="btn-link" href="' + esc(x.url) + '" target="_blank" rel="noopener noreferrer">前往原平台查看 →</a></div></article>';
    }).join("");
  }

  function renderPlatforms() {
    const pGrid = document.getElementById("platformGrid");
    pGrid.innerHTML = platforms.map((p) => {
      const dotClass = p.status === "ok" ? "dot-ok" : (p.status === "ok_zero" ? "dot-zero" : "dot-blocked");
      const statusText = p.status === "ok" ? "連線正常" : (p.status === "ok_zero" ? "連線正常（0 筆符合）" : "防爬蟲阻擋");
      const btn = p.search_url ? '<a class="btn-outline" href="' + esc(p.search_url) + '" target="_blank" rel="noopener noreferrer">一鍵直連鳥松區搜尋 ↗</a>' : "";
      return '<div class="platform-item"><div class="platform-head"><div class="platform-name"><span class="status-dot ' + dotClass + '" title="' + statusText + '"></span>' + esc(p.name) + '</div>'
        + '<div class="platform-counts">區內 ' + (p.district_total || 0) + ' 筆｜嚴格 ' + (p.strict_matches || 0) + ' 筆</div></div>'
        + '<p class="platform-note">' + esc(p.note) + '</p><div class="platform-action">' + btn + '</div></div>';
    }).join("");
  }

  modeTabs.forEach((btn) => {
    btn.addEventListener("click", () => {
      modeTabs.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      activeMode = btn.dataset.mode;
      if (activeMode === "strict" || activeMode === "under20k") {
        rentSelect.value = "20000";
      } else {
        rentSelect.value = "0";
      }
      renderListings();
    });
  });

  [regionSelect, rentSelect, suitSelect, platformSelect, sortSelect].forEach((el) => el.addEventListener("change", renderListings));
  searchInput.addEventListener("input", renderListings);
  resetBtn.addEventListener("click", () => {
    activeMode = "all";
    modeTabs.forEach((b) => b.classList.toggle("active", b.dataset.mode === "all"));
    regionSelect.value = "all";
    rentSelect.value = "0";
    suitSelect.value = "all";
    platformSelect.value = "all";
    searchInput.value = "";
    sortSelect.value = "recommended";
    renderListings();
  });

  renderPlatforms();
  renderListings();
})();
