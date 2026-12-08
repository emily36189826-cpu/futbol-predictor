const state = {
  leagues: [],
  fixtures: [],
  bestPicks: [],
};

function showToast(message) {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.classList.remove("hidden");
  setTimeout(() => toast.classList.add("hidden"), 2600);
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function setupTabs() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");

      if (btn.dataset.tab === "history") {
        loadHistory();
      }
    });
  });
}

async function loadHealth() {
  const res = await fetch("/api/health");
  const data = await res.json();
  const badge = document.getElementById("modeBadge");
  const storageTag = data.storage === "postgres" ? "Cloud DB" : "Temporal";
  if (data.data_mode === "live") {
    badge.textContent = `${data.live_fixtures} partidos reales · ${storageTag}`;
    badge.style.color = "#22c55e";
  } else {
    badge.textContent = `Sin partidos cargados · ${storageTag}`;
    badge.style.color = "#38bdf8";
  }
  if (data.odds_requests_remaining) {
    document.getElementById("syncStatus").textContent =
      `Cuotas disponibles este mes: ${data.odds_requests_remaining}. Los partidos guardados no gastan tokens al abrir la app.`;
  }
}

async function syncSelectedLeague() {
  const btn = document.getElementById("syncBtn");
  const statusEl = document.getElementById("syncStatus");
  const leagueId = document.getElementById("syncLeagueSelect").value;

  btn.disabled = true;
  btn.textContent = "Sincronizando...";
  statusEl.textContent = "Consultando hoy + 3 días, últimos 10 juegos, cuotas y noticias...";

  try {
    const res = await fetch("/api/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ league_id: leagueId, max_fixtures: 4, days_ahead: 3 }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || "No se pudo sincronizar.");
    }

    const quotaTxt = data.odds_requests_remaining
      ? ` · Cuotas restantes: ${data.odds_requests_remaining}`
      : "";
    const pendingTxt = data.pending_to_sync > 0
      ? ` · Quedan ${data.pending_to_sync} partidos más en estos 3 días (pulsa de nuevo en 60s si quieres cargarlos).`
      : "";
    const warnTxt = data.warnings?.length ? ` · Avisos: ${data.warnings.join(" | ")}` : "";
    statusEl.textContent = `Sincronizados ${data.synced_count} partidos nuevos (de ${data.upcoming_found} próximos)${quotaTxt}${pendingTxt}${warnTxt}`;

    document.getElementById("leagueFilter").value = leagueId === "ALL" ? "" : leagueId;
    await loadHealth();
    await loadBestBets();
    showToast(`Sincronizados ${data.synced_count} partidos reales.`);
  } catch (err) {
    statusEl.textContent = `Error: ${err.message}`;
    showToast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Sincronizar próximos 3 días";
  }
}

async function loadLeagues() {
  const res = await fetch("/api/leagues");
  state.leagues = await res.json();
  const select = document.getElementById("leagueFilter");
  select.innerHTML = '<option value="">Todas las ligas</option>';
  state.leagues.forEach((lg) => {
    const opt = document.createElement("option");
    opt.value = lg.id;
    opt.textContent = `${lg.name} (${lg.source_mode === "auto" ? "Auto" : "Manual"})`;
    select.appendChild(opt);
  });
}

async function loadBestBets() {
  const leagueId = document.getElementById("leagueFilter").value;
  const market = document.getElementById("marketFilter").value;
  const params = new URLSearchParams();
  if (leagueId) params.set("league_id", leagueId);
  if (market) params.set("market", market);

  const res = await fetch(`/api/best-bets?${params.toString()}`);
  const data = await res.json();
  state.bestPicks = data.best_picks;
  state.fixtures = data.fixtures;
  renderBestPicks();
  renderFixtures();
}

function renderBestPicks() {
  const grid = document.getElementById("bestPicksGrid");
  if (!state.bestPicks.length) {
    grid.innerHTML = `
      <div class="card" style="grid-column: 1 / -1;">
        <p class="muted" style="margin:0 0 12px;">No hay partidos cargados todavía para hoy y los próximos 3 días.</p>
        <button type="button" class="btn-primary" onclick="syncSelectedLeague()">Cargar partidos reales (Hoy + 3 días)</button>
      </div>
    `;
    return;
  }

  grid.innerHTML = state.bestPicks
    .map((p, idx) => {
      const hasEv = p.ev_pct !== null && p.ev_pct !== undefined;
      const evPositive = hasEv && p.ev_pct > 0;
      const badgeText = hasEv ? `EV ${p.ev_pct > 0 ? "+" : ""}${p.ev_pct}%` : p.confidence;

      return `
        <article class="pick-card">
          <div class="pick-top">
            <div>
              <span class="pill-league">${escapeHtml(p.league_name)}</span>
              <span class="pill-source ${p.is_demo ? "demo" : "real"}">${p.is_demo ? "DEMO" : "REAL"}</span>
            </div>
            <span class="pill-ev ${evPositive ? "positive" : "neutral"}">${escapeHtml(badgeText)}</span>
          </div>
          <div>
            <div class="match-name">${escapeHtml(p.home_team)} vs ${escapeHtml(p.away_team)}</div>
            <div class="kickoff">${escapeHtml(p.kickoff_iso)} · xG: ${p.expected_goals.home} - ${p.expected_goals.away}</div>
          </div>
          <div class="pick-selection">
            <div class="pick-market">${escapeHtml(p.market)}</div>
            <div class="pick-label">${escapeHtml(p.selection)}</div>
          </div>
          <div class="metrics-row">
            <div class="metric-box">
              <div class="metric-val">${p.model_prob}%</div>
              <div class="metric-lbl">Prob. Modelo</div>
            </div>
            <div class="metric-box">
              <div class="metric-val">${p.market_odd ?? "-"}</div>
              <div class="metric-lbl">Cuota Casa</div>
            </div>
            <div class="metric-box">
              <div class="metric-val">${p.fair_odd}</div>
              <div class="metric-lbl">Cuota Justa</div>
            </div>
          </div>
          <div class="card-actions">
            <button class="btn-small" onclick="openFixtureModal(${p.fixture_id})">Ver detalle</button>
            <button class="btn-small save" onclick="saveBestPick(${idx})">Guardar</button>
          </div>
        </article>
      `;
    })
    .join("");
}

function renderFixtures() {
  const grid = document.getElementById("fixturesGrid");
  if (!state.fixtures.length) {
    grid.innerHTML = '<div class="card muted">Sin partidos en esta vista.</div>';
    return;
  }
  grid.innerHTML = state.fixtures
    .map((fx) => {
      const m = fx.markets;
      const recsHtml = (fx.recommendations || [])
        .map(
          (r) =>
            `<div class="pick-selection" style="margin-bottom:6px;padding:7px 10px;">
              <div class="pick-market">${escapeHtml(r.market)} · ${r.model_prob}% ${r.market_odd ? `· Cuota ${r.market_odd}` : `(Justa ${r.fair_odd})`}</div>
              <div class="pick-label" style="font-size:0.88rem;">${escapeHtml(r.selection)}</div>
            </div>`
        )
        .join("");

      return `
        <article class="fixture-card">
          <div class="pick-top">
            <div>
              <span class="pill-league">${escapeHtml(fx.league_name)}</span>
              <span class="pill-source real">REAL</span>
            </div>
            <span class="kickoff">${escapeHtml(fx.kickoff_iso)}</span>
          </div>
          <div class="match-name" style="margin: 8px 0 6px;">
            ${escapeHtml(fx.home_team)} vs ${escapeHtml(fx.away_team)}
          </div>
          ${recsHtml}
          <div class="muted" style="margin: 6px 0 10px; font-size:0.78rem;">
            1X2: ${m["1x2"].home_win}% / ${m["1x2"].draw}% / ${m["1x2"].away_win}% · +2.5: ${m.totals.over_2_5}% · BTTS: ${m.btts.yes}%
          </div>
          <button class="btn-small" style="width:100%;" onclick="openFixtureModal(${fx.id})">
            Ver últimos 10 juegos, H2H y noticias
          </button>
        </article>
      `;
    })
    .join("");
}

function renderMarketsBlock(markets, topScores) {
  const m1x2 = markets["1x2"];
  const dc = markets.double_chance;
  const tot = markets.totals;
  const btts = markets.btts;

  return `
    <div class="detail-grid" style="margin-top: 12px;">
      <div class="card">
        <h3>1X2 &amp; Doble Oportunidad</h3>
        ${probBar("Gana Local (1)", m1x2.home_win, true)}
        ${probBar("Empate (X)", m1x2.draw, false)}
        ${probBar("Gana Visita (2)", m1x2.away_win, false)}
        <p class="muted" style="margin-top:10px;">
          1X: <strong>${dc["1X"]}%</strong> · X2: <strong>${dc["X2"]}%</strong> · 12: <strong>${dc["12"]}%</strong>
        </p>
      </div>
      <div class="card">
        <h3>Goles &amp; Ambos Anotan</h3>
        ${probBar("Más de 2.5 goles", tot.over_2_5, true)}
        ${probBar("Menos de 2.5 goles", tot.under_2_5, false)}
        ${probBar("Ambos anotan: Sí", btts.yes, true)}
        <p class="muted" style="margin-top:10px;">
          Marcadores top: ${topScores.map((s) => `${s.score} (${s.probability}%)`).join(" · ")}
        </p>
      </div>
    </div>
  `;
}

function probBar(label, value, green) {
  return `
    <div class="prob-bar-row">
      <div class="prob-bar-head">
        <span>${escapeHtml(label)}</span>
        <strong>${value}%</strong>
      </div>
      <div class="prob-track">
        <div class="prob-fill ${green ? "green" : ""}" style="width: ${Math.min(100, value)}%;"></div>
      </div>
    </div>
  `;
}

async function openFixtureModal(fixtureId) {
  const res = await fetch(`/api/fixtures/${fixtureId}`);
  const fx = await res.json();

  document.getElementById("modalLeague").textContent = fx.league_name;
  document.getElementById("modalTitle").textContent = `${fx.home_team} vs ${fx.away_team}`;

  const renderFormPills = (form) =>
    form.map((f) => `<span class="form-pill ${f}">${f}</span>`).join("");

  const renderMatchList = (list) =>
    list
      .slice(0, 10)
      .map(
        (m) =>
          `<li>${m.is_home ? "L" : "V"} vs ${escapeHtml(m.opponent)}: <strong>${m.goals_for}-${m.goals_against}</strong></li>`
      )
      .join("");

  const h2hHtml = fx.h2h.length
    ? fx.h2h
        .map((h) => `<li>${escapeHtml(h.date || "H2H")}: ${escapeHtml(fx.home_team)} ${h.home_team_goals} - ${h.away_team_goals} ${escapeHtml(fx.away_team)}</li>`)
        .join("")
    : "<li>Sin historial H2H cargado</li>";

  const newsHtml = fx.news.length
    ? fx.news.map((n) => `<li>${escapeHtml(n.title)}</li>`).join("")
    : "<li>Sin noticias registradas</li>";

  document.getElementById("modalBody").innerHTML = `
    <p class="muted">Goles esperados (Poisson): <strong>${fx.expected_goals.home}</strong> vs <strong>${fx.expected_goals.away}</strong></p>
    ${renderMarketsBlock(fx.markets, fx.top_scores)}

    <div class="detail-grid" style="margin-top: 14px;">
      <div class="card">
        <h3>Últimos ${fx.home_summary.count} · ${escapeHtml(fx.home_team)}</h3>
        <div class="form-pills">${renderFormPills(fx.home_summary.form)}</div>
        <p class="muted">Prom. GF: ${fx.home_summary.avg_gf} · GC: ${fx.home_summary.avg_ga}</p>
        <ul class="muted" style="padding-left:18px; margin:6px 0 0;">${renderMatchList(fx.home_last_10)}</ul>
      </div>
      <div class="card">
        <h3>Últimos ${fx.away_summary.count} · ${escapeHtml(fx.away_team)}</h3>
        <div class="form-pills">${renderFormPills(fx.away_summary.form)}</div>
        <p class="muted">Prom. GF: ${fx.away_summary.avg_gf} · GC: ${fx.away_summary.avg_ga}</p>
        <ul class="muted" style="padding-left:18px; margin:6px 0 0;">${renderMatchList(fx.away_last_10)}</ul>
      </div>
    </div>

    <div class="detail-grid" style="margin-top: 14px;">
      <div class="card">
        <h3>Confrontamientos directos (H2H)</h3>
        <ul class="muted" style="padding-left:18px; margin:6px 0 0;">${h2hHtml}</ul>
      </div>
      <div class="card">
        <h3>Noticias y contexto</h3>
        <ul class="muted" style="padding-left:18px; margin:6px 0 0;">${newsHtml}</ul>
      </div>
    </div>
  `;

  document.getElementById("detailModal").classList.remove("hidden");
}

function closeModal() {
  document.getElementById("detailModal").classList.add("hidden");
}

function parseScoresInput(rawText, defaultIsHome) {
  if (!rawText.trim()) return [];
  return rawText
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean)
    .slice(0, 10)
    .map((token) => {
      const parts = token.split("-").map((n) => parseInt(n.trim(), 10));
      if (parts.length !== 2 || Number.isNaN(parts[0]) || Number.isNaN(parts[1])) {
        throw new Error(`Formato inválido en "${token}". Usa formato 2-1, 0-0.`);
      }
      return {
        opponent: "Rival",
        goals_for: parts[0],
        goals_against: parts[1],
        is_home: defaultIsHome,
      };
    });
}

function parseH2HInput(rawText) {
  if (!rawText.trim()) return [];
  return rawText
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean)
    .slice(0, 10)
    .map((token) => {
      const parts = token.split("-").map((n) => parseInt(n.trim(), 10));
      if (parts.length !== 2 || Number.isNaN(parts[0]) || Number.isNaN(parts[1])) {
        throw new Error(`Formato H2H inválido en "${token}".`);
      }
      return {
        date: "H2H",
        home_team_goals: parts[0],
        away_team_goals: parts[1],
      };
    });
}

async function handleCustomSubmit(e) {
  e.preventDefault();
  try {
    const homeLast10 = parseScoresInput(document.getElementById("homeScores").value, true);
    const awayLast10 = parseScoresInput(document.getElementById("awayScores").value, false);
    const h2hMatches = parseH2HInput(document.getElementById("h2hScores").value);
    const [impactHome, impactAway] = document.getElementById("newsImpact").value.split(",").map(Number);

    const odds = {};
    const oddMap = [
      ["oddHome", "home"],
      ["oddDraw", "draw"],
      ["oddAway", "away"],
      ["oddOver25", "over_2_5"],
      ["oddUnder25", "under_2_5"],
      ["oddBttsYes", "btts_yes"],
    ];
    oddMap.forEach(([elId, key]) => {
      const val = parseFloat(document.getElementById(elId).value);
      if (!Number.isNaN(val) && val > 1.01) odds[key] = val;
    });

    const payload = {
      league_name: document.getElementById("customLeague").value.trim(),
      home_team: document.getElementById("customHome").value.trim(),
      away_team: document.getElementById("customAway").value.trim(),
      home_last_10: homeLast10,
      away_last_10: awayLast10,
      h2h_matches: h2hMatches,
      news_impact_home: impactHome,
      news_impact_away: impactAway,
      news_note: document.getElementById("newsNote").value.trim(),
      odds,
    };

    const res = await fetch("/api/analyze-custom", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error("Error al calcular el partido");
    const result = await res.json();
    renderCustomResult(result);
  } catch (err) {
    showToast(err.message);
  }
}

function renderCustomResult(res) {
  const container = document.getElementById("customResult");
  const top = res.recommendations[0];
  container.classList.remove("hidden");
  container.innerHTML = `
    <div class="card">
      <div class="pick-top">
        <span class="pill-league">${escapeHtml(res.league_name)}</span>
        <span class="pill-ev positive">xG ${res.expected_goals.home} - ${res.expected_goals.away}</span>
      </div>
      <h3 style="margin:8px 0 4px;">${escapeHtml(res.home_team)} vs ${escapeHtml(res.away_team)}</h3>
      <p class="muted">Mejor opción sugerida: <strong style="color:var(--accent)">${escapeHtml(top.selection)}</strong> (${top.model_prob}% · Cuota justa ${top.fair_odd})</p>
      ${renderMarketsBlock(res.markets, res.top_scores)}
      <button class="btn-primary" style="margin-top:14px;" id="saveCustomBtn">Guardar mejor opción en Historial</button>
    </div>
  `;

  document.getElementById("saveCustomBtn").addEventListener("click", async () => {
    await postHistory({
      league_name: res.league_name,
      home_team: res.home_team,
      away_team: res.away_team,
      market: top.market,
      selection: top.selection,
      model_prob: top.model_prob,
      market_odd: top.market_odd,
      ev_pct: top.ev_pct,
      notes: res.news_note || "Análisis manual",
    });
  });
}

async function saveBestPick(index) {
  const p = state.bestPicks[index];
  if (!p) return;
  await postHistory({
    league_name: p.league_name,
    home_team: p.home_team,
    away_team: p.away_team,
    market: p.market,
    selection: p.selection,
    model_prob: p.model_prob,
    market_odd: p.market_odd,
    ev_pct: p.ev_pct,
    notes: "Lista automática",
  });
}

async function postHistory(payload) {
  const res = await fetch("/api/history", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (res.ok) {
    showToast("Pronóstico guardado en tu historial.");
  } else {
    showToast("No se pudo guardar el pronóstico.");
  }
}

async function loadHistory() {
  const res = await fetch("/api/history");
  const data = await res.json();
  const s = data.stats;

  document.getElementById("historyKpis").innerHTML = `
    <div class="card"><div class="metric-val">${s.total}</div><div class="metric-lbl">Total</div></div>
    <div class="card"><div class="metric-val" style="color:var(--accent)">${s.won}</div><div class="metric-lbl">Aciertos</div></div>
    <div class="card"><div class="metric-val" style="color:var(--red)">${s.lost}</div><div class="metric-lbl">Fallos</div></div>
    <div class="card"><div class="metric-val" style="color:var(--blue)">${s.hit_rate}%</div><div class="metric-lbl">% Acierto</div></div>
  `;

  const list = document.getElementById("historyList");
  if (!data.items.length) {
    list.innerHTML = '<div class="card muted">Aún no has guardado pronósticos.</div>';
    return;
  }

  list.innerHTML = data.items
    .map(
      (item) => `
      <div class="history-item">
        <div>
          <span class="pill-league">${escapeHtml(item.league_name)}</span>
          <div class="match-name" style="margin-top:4px;">${escapeHtml(item.home_team)} vs ${escapeHtml(item.away_team)}</div>
          <div class="muted">${escapeHtml(item.market)}: <strong>${escapeHtml(item.selection)}</strong> · ${item.model_prob}% ${item.market_odd ? `· Cuota ${item.market_odd}` : ""}</div>
        </div>
        <div class="status-actions">
          <button class="btn-small ${item.status === "won" ? "save" : ""}" onclick="setHistoryStatus(${item.id}, 'won')">Ganada</button>
          <button class="btn-small" onclick="setHistoryStatus(${item.id}, 'lost')">Perdida</button>
        </div>
      </div>
    `
    )
    .join("");
}

async function setHistoryStatus(id, status) {
  await fetch(`/api/history/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
  loadHistory();
}

function fillPreset() {
  document.getElementById("customLeague").value = "Copa América";
  document.getElementById("customHome").value = "Argentina";
  document.getElementById("customAway").value = "Colombia";
  document.getElementById("homeScores").value = "2-0, 1-0, 3-0, 1-1, 2-1, 2-0, 1-0, 4-1, 2-0, 1-0";
  document.getElementById("awayScores").value = "1-0, 2-1, 1-1, 2-0, 1-0, 3-0, 1-1, 2-1, 0-0, 1-0";
  document.getElementById("h2hScores").value = "1-0, 1-2, 1-1, 1-0";
  document.getElementById("oddHome").value = "1.78";
  document.getElementById("oddDraw").value = "3.45";
  document.getElementById("oddAway").value = "4.80";
  document.getElementById("oddOver25").value = "2.15";
  document.getElementById("oddUnder25").value = "1.70";
  document.getElementById("oddBttsYes").value = "2.10";
}

document.addEventListener("DOMContentLoaded", async () => {
  setupTabs();
  document.getElementById("leagueFilter").addEventListener("change", loadBestBets);
  document.getElementById("marketFilter").addEventListener("change", loadBestBets);
  document.getElementById("closeModalBtn").addEventListener("click", closeModal);
  document.getElementById("modalBackdrop").addEventListener("click", closeModal);
  document.getElementById("customForm").addEventListener("submit", handleCustomSubmit);
  document.getElementById("fillPresetBtn").addEventListener("click", fillPreset);
  document.getElementById("syncBtn").addEventListener("click", syncSelectedLeague);

  await loadHealth();
  await loadLeagues();
  await loadBestBets();
});
