import json
import os
import subprocess
import sys
import urllib.request
import webbrowser
from datetime import datetime
from zoneinfo import ZoneInfo

# Auto-install required packages if missing (useful in Colab or fresh environments)
for pkg in ("yfinance", "pandas"):
    try:
        __import__(pkg)
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", pkg])

import pandas as pd
import yfinance as yf

START_FETCH = "2023-12-20"
START_OUTPUT = "2023-12-29"
OUTPUT_FILE = "na_indexes_dashboard.html"

TICKERS = {
    "spx":  "^GSPC",    # S&P 500
    "rui":  "^RUI",     # Russell 1000
    "ixic": "^IXIC",    # Nasdaq Composite
    "rut":  "^RUT",     # Russell 2000
    "tsx":  "^GSPTSE",  # S&P/TSX Composite
}


def fetch_yf_close(symbol: str) -> pd.Series:
    hist = yf.Ticker(symbol).history(start=START_FETCH, auto_adjust=False)
    if hist.empty or "Close" not in hist:
        raise RuntimeError(f"No data returned for {symbol}")
    s = hist["Close"].dropna().copy()
    s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
    s = s[~s.index.duplicated(keep="last")]
    return s


def fetch_boc_usdcad() -> pd.Series:
    url = f"https://www.bankofcanada.ca/valet/observations/FXUSDCAD/json?start_date={START_FETCH}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        rows = {}
        for obs in payload.get("observations", []):
            val = obs.get("FXUSDCAD", {}).get("v")
            if val is not None:
                rows[pd.Timestamp(obs["d"])] = float(val)
        return pd.Series(rows, dtype="float64").sort_index()
    except Exception as e:
        print(f"Note: Bank of Canada Valet unavailable ({e}); using Yahoo Finance CAD=X.")
        return pd.Series(dtype="float64")


def build_dataset():
    print("Fetching daily closes from Yahoo Finance...")
    series_map = {}
    for key, sym in TICKERS.items():
        print(f"  -> {key.upper()} ({sym})")
        series_map[key] = fetch_yf_close(sym)

    print("Fetching daily USD/CAD (Bank of Canada Valet + Yahoo CAD=X fallback)...")
    boc_fx = fetch_boc_usdcad()
    yf_fx = fetch_yf_close("CAD=X")

    df = pd.DataFrame(series_map).sort_index()
    fx_combined = boc_fx.reindex(df.index).combine_first(yf_fx.reindex(df.index))
    df["fx"] = fx_combined

    # Carry forward across US/Canada mismatched holidays only (LOCF), never interpolate
    df = df.ffill().dropna()
    df = df[df.index >= pd.Timestamp(START_OUTPUT)]

    # Exclude today's incomplete intraday bar if run before 4:15 PM ET on a weekday
    now_et = datetime.now(ZoneInfo("America/Toronto"))
    today_ts = pd.Timestamp(now_et.strftime("%Y-%m-%d"))
    before_close = (now_et.weekday() < 5) and (
        now_et.hour < 16 or (now_et.hour == 16 and now_et.minute < 15)
    )
    if before_close and len(df) > 1:
        df = df[df.index < today_ts]

    records = []
    for dt, row in df.iterrows():
        records.append({
            "d":    dt.strftime("%Y-%m-%d"),
            "spx":  round(float(row["spx"]), 2),
            "rui":  round(float(row["rui"]), 2),
            "ixic": round(float(row["ixic"]), 2),
            "rut":  round(float(row["rut"]), 2),
            "tsx":  round(float(row["tsx"]), 2),
            "fx":   round(float(row["fx"]), 5),
        })

    meta = {
        "generatedAt": now_et.strftime("%Y-%m-%d %I:%M %p %Z"),
        "lastDate": records[-1]["d"],
        "firstDate": records[0]["d"],
        "totalDays": len(records),
        "fxSource": "Bank of Canada (FXUSDCAD) + Yahoo CAD=X" if len(boc_fx) else "Yahoo Finance (CAD=X)",
    }
    return records, meta


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>North American Equity Indexes — Weekly NAV Benchmark Dashboard</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.4/dist/chart.umd.min.js"></script>
  <style>
    :root {
      --bg: #0b1120; --panel: #111827; --panel-2: #1e293b; --border: #273549;
      --text: #f1f5f9; --muted: #94a3b8; --pos: #22c55e; --neg: #ef4444;
      --accent: #38bdf8; --amber: #f59e0b;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; padding: 24px; background: var(--bg); color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      line-height: 1.45;
    }
    .container { max-width: 1280px; margin: 0 auto; }
    header {
      display: flex; flex-wrap: wrap; justify-content: space-between;
      align-items: flex-end; gap: 14px; margin-bottom: 16px;
    }
    h1 { margin: 0; font-size: 1.5rem; letter-spacing: -0.02em; }
    .subtitle { color: var(--muted); font-size: 0.87rem; margin-top: 4px; }
    .badge-row { display: flex; flex-wrap: wrap; gap: 8px; }
    .badge {
      display: inline-flex; align-items: center; gap: 6px; padding: 5px 11px;
      border-radius: 999px; font-size: 0.78rem; font-weight: 600;
      background: rgba(56,189,248,0.14); color: var(--accent); border: 1px solid rgba(56,189,248,0.35);
    }
    .badge.ok { background: rgba(34,197,94,0.14); color: #4ade80; border-color: rgba(34,197,94,0.35); }
    .nav-banner {
      background: rgba(34,197,94,0.08); border: 1px solid rgba(34,197,94,0.28);
      border-radius: 10px; padding: 10px 14px; margin-bottom: 16px;
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px;
      font-size: 0.84rem;
    }
    .nav-banner strong { color: #4ade80; }
    .nav-banner .next-info { color: var(--muted); }
    .controls-panel {
      background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
      padding: 16px; margin-bottom: 18px; display: flex; flex-direction: column; gap: 14px;
    }
    .controls-row {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 14px;
    }
    .controls-divider { height: 1px; background: var(--border); opacity: 0.7; }
    .group { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; }
    .group-label {
      font-size: 0.72rem; color: var(--muted); text-transform: uppercase;
      letter-spacing: 0.05em; font-weight: 700; margin-bottom: 5px; display: block;
    }
    label.date-label {
      display: flex; flex-direction: column; gap: 5px; font-size: 0.72rem;
      color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; font-weight: 700;
    }
    input[type="date"] {
      background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 8px 10px; font-size: 0.88rem; color-scheme: dark;
    }
    .btn-row { display: flex; flex-wrap: wrap; gap: 6px; }
    button {
      background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 8px 11px; font-size: 0.81rem; font-weight: 600;
      cursor: pointer; transition: all 0.15s ease;
    }
    button:hover { border-color: var(--accent); color: var(--accent); }
    button.active { background: var(--accent); color: #0b1120; border-color: var(--accent); }
    button.nav-active { background: #22c55e; color: #052e16; border-color: #22c55e; }
    .kpi-grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 12px; margin-bottom: 18px;
    }
    .kpi {
      background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
    }
    .kpi-label { font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }
    .kpi-val { font-size: 1.35rem; font-weight: 700; margin-top: 4px; }
    .kpi-sub { font-size: 0.78rem; color: var(--muted); margin-top: 2px; }
    .card {
      background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
      padding: 18px; margin-bottom: 18px;
    }
    .bar {
      display: flex; flex-wrap: wrap; justify-content: space-between;
      align-items: center; gap: 12px; margin-bottom: 12px;
    }
    .series-pills { display: flex; flex-wrap: wrap; gap: 8px; }
    .pill {
      display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px;
      border-radius: 999px; font-size: 0.8rem; font-weight: 600;
      border: 1px solid var(--border); background: var(--panel-2); cursor: pointer; user-select: none;
    }
    .pill.off { opacity: 0.38; }
    .dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
    .chart-wrap { position: relative; height: 390px; width: 100%; }
    .note-bar {
      display: flex; flex-wrap: wrap; justify-content: space-between;
      gap: 8px; margin-top: 10px; font-size: 0.79rem; color: var(--muted);
    }
    .table-wrap { overflow-x: auto; max-height: 460px; overflow-y: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 0.87rem; }
    th, td { padding: 10px 12px; border-bottom: 1px solid var(--border); text-align: right; white-space: nowrap; }
    th:first-child, td:first-child { text-align: left; }
    #summaryTable th:last-child, #summaryTable td:last-child { text-align: left; }
    th {
      position: sticky; top: 0; background: var(--panel); color: var(--muted);
      font-size: 0.73rem; text-transform: uppercase; letter-spacing: 0.04em;
      cursor: pointer; user-select: none;
    }
    th:hover { color: var(--accent); }
    tr:hover td { background: rgba(255,255,255,0.025); }
    .pos { color: var(--pos); font-weight: 600; }
    .neg { color: var(--neg); font-weight: 600; }
    .sub { display: block; font-size: 0.74rem; color: var(--muted); font-weight: 400; }
    .status-pill { display: inline-block; padding: 3px 8px; border-radius: 6px; font-size: 0.75rem; font-weight: 600; }
    .status-settled { background: rgba(34,197,94,0.15); color: #4ade80; border: 1px solid rgba(34,197,94,0.35); }
    .status-pending { background: rgba(245,158,11,0.16); color: #fbbf24; border: 1px solid rgba(245,158,11,0.35); }
    .status-close { background: rgba(148,163,184,0.14); color: #cbd5e1; border: 1px solid rgba(148,163,184,0.28); }
    footer {
      color: var(--muted); font-size: 0.76rem; text-align: center;
      margin-top: 10px; padding: 8px 0 18px;
    }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>North American Equity Indexes — Weekly NAV Benchmark Dashboard</h1>
        <div class="subtitle" id="metaSubtitle"></div>
      </div>
      <div class="badge-row">
        <span class="badge ok" id="dataBadge"></span>
        <span class="badge" id="fxBadge"></span>
      </div>
    </header>

    <div class="nav-banner" id="navBanner"></div>

    <div class="controls-panel">
      <!-- Row 1: End Date (NAV Alignment) + Display Toggles -->
      <div class="controls-row">
        <div class="group">
          <label class="date-label">
            End Date (NAV Alignment)
            <input type="date" id="endDate" />
          </label>
          <div>
            <span class="group-label">End Date Quick Presets</span>
            <div class="btn-row" id="endPresets">
              <button data-end="SETTLED" class="nav-active" id="btnSettled">Settled NAV</button>
              <button data-end="LATEST_FRI" id="btnLatestFri">Latest Friday</button>
              <button data-end="PRIOR_EOM">Prior Month-End</button>
              <button data-end="LATEST_CLOSE">Latest Close</button>
            </div>
          </div>
        </div>
        <div class="group">
          <div>
            <span class="group-label">Currency</span>
            <div class="btn-row">
              <button id="currCad" class="active">CAD (Converted)</button>
              <button id="currNative">Native (USD / CAD)</button>
            </div>
          </div>
        </div>
      </div>

      <div class="controls-divider"></div>

      <!-- Row 2: Inception Date (Lookback anchored to selected End Date) + Chart Toggles -->
      <div class="controls-row">
        <div class="group">
          <label class="date-label">
            Fixed Inception Date
            <input type="date" id="startDate" />
          </label>
          <div>
            <span class="group-label">Lookback Window (Relative to End Date)</span>
            <div class="btn-row" id="lookbackPresets">
              <button data-lb="MTD">MTD</button>
              <button data-lb="QTD">QTD</button>
              <button data-lb="YTD">YTD</button>
              <button data-lb="1Y">1Y</button>
              <button data-lb="2Y">2Y</button>
              <button data-lb="MAX" class="active">Max</button>
            </div>
          </div>
        </div>
        <div class="group">
          <div>
            <span class="group-label">Chart Sampling</span>
            <div class="btn-row">
              <button id="plotEom" class="active">EOM Points</button>
              <button id="plotDaily">Daily Path</button>
            </div>
          </div>
          <div>
            <span class="group-label">Chart Scale</span>
            <div class="btn-row">
              <button id="modePct" class="active">Return (%)</button>
              <button id="modeGrowth">Growth of $10,000</button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="kpi-grid" id="kpiGrid"></div>

    <div class="card">
      <div class="bar">
        <div class="series-pills" id="seriesPills"></div>
        <div style="font-size:0.82rem;color:var(--muted);" id="rangeInfo"></div>
      </div>
      <div class="chart-wrap"><canvas id="perfChart"></canvas></div>
      <div class="note-bar">
        <span id="compoundingNote"></span>
        <span>Method: Daily compounding (LOCF on non-trading dates) &middot; EOM presentation</span>
      </div>
    </div>

    <div class="card">
      <div class="bar">
        <strong>Performance Summary Table</strong>
        <button id="exportSummaryCsv">Download Summary CSV</button>
      </div>
      <div class="table-wrap">
        <table id="summaryTable">
          <thead>
            <tr>
              <th data-sort="name">Index</th>
              <th data-sort="level">End Level</th>
              <th data-sort="mtd">MTD</th>
              <th data-sort="qtd">QTD</th>
              <th data-sort="ytd">YTD</th>
              <th data-sort="itd">Inception to Date</th>
              <th data-sort="status">Status</th>
            </tr>
          </thead>
          <tbody id="summaryBody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="bar">
        <div>
          <strong>End-of-Month (EOM) Compounded Schedule</strong>
          <span style="font-size:0.8rem;color:var(--muted);margin-left:8px;">Fixed Start + Monthly EOM Closes + Fixed End</span>
        </div>
        <div class="btn-row">
          <button id="eomTabCum" class="active">Cumulative (%)</button>
          <button id="eomTabPer">Period / Monthly (%)</button>
          <button id="eomTabVal">Growth of $10,000</button>
          <button id="exportEomCsv">Download EOM CSV</button>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Date</th>
              <th>S&amp;P 500</th>
              <th>Russell 1000</th>
              <th>Nasdaq Composite</th>
              <th>Russell 2000</th>
              <th>S&amp;P/TSX Composite</th>
              <th>USD/CAD</th>
            </tr>
          </thead>
          <tbody id="eomBody"></tbody>
        </table>
      </div>
    </div>

    <footer>
      For internal informational use during client discussions. Index levels are price returns (excluding dividends) sourced from Yahoo Finance; USD/CAD rates sourced from Bank of Canada Valet API (FXUSDCAD).
    </footer>
  </div>

  <script>
    const PAYLOAD = __PAYLOAD_JSON__;
    const DATA = PAYLOAD.records;
    const META = PAYLOAD.meta;

    const SERIES = [
      { key: "spx",  name: "S&P 500",           ticker: "^GSPC",   native: "USD", color: "#38bdf8", on: true },
      { key: "rui",  name: "Russell 1000",      ticker: "^RUI",    native: "USD", color: "#a78bfa", on: true },
      { key: "ixic", name: "Nasdaq Composite",  ticker: "^IXIC",   native: "USD", color: "#f472b6", on: true },
      { key: "rut",  name: "Russell 2000",      ticker: "^RUT",    native: "USD", color: "#f59e0b", on: true },
      { key: "tsx",  name: "S&P/TSX Composite", ticker: "^GSPTSE", native: "CAD", color: "#22c55e", on: true }
    ];

    // --- Date Helpers (UTC-safe) ---
    function addDays(dateStr, delta) {
      const dt = new Date(dateStr + "T00:00:00Z");
      dt.setUTCDate(dt.getUTCDate() + delta);
      return dt.toISOString().slice(0, 10);
    }

    function fmtPretty(dateStr) {
      const dt = new Date(dateStr + "T00:00:00Z");
      return dt.toLocaleDateString("en-US", {
        weekday: "short", month: "short", day: "numeric", year: "numeric", timeZone: "UTC"
      });
    }

    function findIdxOnOrBefore(dateStr) {
      let idx = 0;
      for (let i = 0; i < DATA.length; i++) {
        if (DATA[i].d <= dateStr) idx = i;
        else break;
      }
      return idx;
    }

    function findIdxStrictlyBefore(dateStr) {
      let idx = null;
      for (let i = 0; i < DATA.length; i++) {
        if (DATA[i].d < dateStr) idx = i;
        else break;
      }
      return idx;
    }

    // --- Weekly NAV Settlement Schedule ---
    // Rule: Friday NAV is finalized/available at closing on the following Wednesday (Fri + 5 days).
    // Most recent completed Wednesday on or before META.lastDate determines the active Settled NAV.
    function computeNavDates(lastCloseStr) {
      const lastDt = new Date(lastCloseStr + "T00:00:00Z");
      const dow = lastDt.getUTCDay(); // 0=Sun, 1=Mon, 2=Tue, 3=Wed, 4=Thu, 5=Fri, 6=Sat

      const daysSinceWed = (dow - 3 + 7) % 7;
      const settledWedStr = addDays(lastCloseStr, -daysSinceWed);
      const settledFriTarget = addDays(settledWedStr, -5);
      const settledNavDate = DATA[findIdxOnOrBefore(settledFriTarget)].d;

      const nextSettleWedStr = addDays(settledWedStr, 7);
      const nextNavFriTarget = addDays(nextSettleWedStr, -5);

      const daysSinceFri = (dow - 5 + 7) % 7;
      const latestFriTarget = addDays(lastCloseStr, -daysSinceFri);
      const latestFriDate = DATA[findIdxOnOrBefore(latestFriTarget)].d;

      const priorEomIdx = findIdxStrictlyBefore(`${lastCloseStr.slice(0, 7)}-01`);
      const priorEomDate = DATA[priorEomIdx ?? 0].d;

      return {
        settledNavDate,
        settledWedStr,
        nextNavFriTarget,
        nextSettleWedStr,
        latestFriDate,
        priorEomDate,
        latestCloseDate: lastCloseStr
      };
    }

    const NAV = computeNavDates(META.lastDate);

    // State
    let currencyMode = "CAD";
    let plotMode = "EOM";
    let chartMode = "PCT";
    let eomTab = "CUM";
    let activeLookback = "MAX";
    let sortState = { col: "itd", dir: -1 };
    let chart = null;
    let latestSummary = [];
    let latestEomRows = [];

    const startInput = document.getElementById("startDate");
    const endInput = document.getElementById("endDate");
    startInput.min = META.firstDate; startInput.max = META.lastDate;
    endInput.min = META.firstDate;   endInput.max = META.lastDate;

    // Default to Active Settled Weekly NAV + Max lookback
    endInput.value = NAV.settledNavDate;
    startInput.value = META.firstDate;

    // Populate header & NAV banner
    document.getElementById("metaSubtitle").textContent =
      `Updated ${META.generatedAt} · Latest Market Close: ${META.lastDate} · FX: ${META.fxSource}`;
    document.getElementById("dataBadge").textContent =
      `Verified Daily Closes: ${META.totalDays} days`;

    document.getElementById("btnSettled").textContent = `Settled NAV (${NAV.settledNavDate.slice(5)})`;
    document.getElementById("btnLatestFri").textContent =
      NAV.latestFriDate > NAV.settledNavDate
        ? `Pending Fri (${NAV.latestFriDate.slice(5)})`
        : `Latest Fri (${NAV.latestFriDate.slice(5)})`;

    document.getElementById("navBanner").innerHTML = `
      <div>
        <strong>Active Settled Weekly NAV:</strong> ${fmtPretty(NAV.settledNavDate)}
        <span style="color:var(--muted);">(finalized ${fmtPretty(NAV.settledWedStr)} close)</span>
      </div>
      <div class="next-info">
        Next rollover: <strong>${fmtPretty(NAV.nextNavFriTarget)}</strong> NAV settles at closing on <strong>${fmtPretty(NAV.nextSettleWedStr)}</strong>
      </div>
    `;

    const valAt = (row, s) => (currencyMode === "CAD" && s.native === "USD") ? row[s.key] * row.fx : row[s.key];
    const fmtNum = (n) => n.toLocaleString("en-CA", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const fmtPct = (v) => v == null ? "—" : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(2)}%`;

    function compoundWealth(sIdx, eIdx, s) {
      let w = 1.0;
      const out = [{ idx: sIdx, d: DATA[sIdx].d, w: 1.0 }];
      for (let i = sIdx + 1; i <= eIdx; i++) {
        const r = (valAt(DATA[i], s) / valAt(DATA[i - 1], s)) - 1;
        w = w * (1 + r);
        out.push({ idx: i, d: DATA[i].d, w });
      }
      return out;
    }

    function isEomIdx(i, sIdx, eIdx) {
      if (i === sIdx || i === eIdx) return true;
      if (i + 1 < DATA.length && DATA[i].d.slice(0, 7) !== DATA[i + 1].d.slice(0, 7)) return true;
      return false;
    }

    function shiftYears(dateStr, yearsBack) {
      const y = +dateStr.slice(0, 4) - yearsBack;
      const m = +dateStr.slice(5, 7);
      const d = +dateStr.slice(8, 10);
      const lastDayOfMonth = new Date(Date.UTC(y, m, 0)).getUTCDate();
      const clampedDay = Math.min(d, lastDayOfMonth);
      return `${y}-${String(m).padStart(2, "0")}-${String(clampedDay).padStart(2, "0")}`;
    }

    function applyLookback(lb) {
      activeLookback = lb;
      document.querySelectorAll("#lookbackPresets button").forEach(b =>
        b.classList.toggle("active", b.dataset.lb === lb)
      );
      const ed = endInput.value;
      const ey = +ed.slice(0, 4);
      const em = +ed.slice(5, 7);
      let target = META.firstDate;
      if (lb === "MAX") {
        target = META.firstDate;
      } else if (lb === "MTD") {
        const idx = findIdxStrictlyBefore(`${ed.slice(0, 7)}-01`);
        target = DATA[idx ?? 0].d;
      } else if (lb === "QTD") {
        const qm = String(Math.floor((em - 1) / 3) * 3 + 1).padStart(2, "0");
        const idx = findIdxStrictlyBefore(`${ey}-${qm}-01`);
        target = DATA[idx ?? 0].d;
      } else if (lb === "YTD") {
        const idx = findIdxStrictlyBefore(`${ey}-01-01`);
        target = DATA[idx ?? 0].d;
      } else if (lb === "1Y") {
        target = shiftYears(ed, 1);
      } else if (lb === "2Y") {
        target = shiftYears(ed, 2);
      }
      if (target < META.firstDate) target = META.firstDate;
      startInput.value = target;
    }

    function renderPills() {
      const el = document.getElementById("seriesPills");
      el.innerHTML = "";
      SERIES.forEach(s => {
        const btn = document.createElement("div");
        btn.className = "pill" + (s.on ? "" : " off");
        btn.innerHTML = `<span class="dot" style="background:${s.color}"></span>${s.name}`;
        btn.onclick = () => { s.on = !s.on; render(); };
        el.appendChild(btn);
      });
    }

    function render() {
      renderPills();
      const fixedStart = startInput.value;
      const fixedEnd = endInput.value;
      let sIdx = findIdxOnOrBefore(fixedStart);
      let eIdx = findIdxOnOrBefore(fixedEnd);
      if (sIdx >= eIdx) {
        if (eIdx > 0) sIdx = eIdx - 1; else eIdx = Math.min(DATA.length - 1, sIdx + 1);
      }

      const startRow = DATA[sIdx];
      const endRow = DATA[eIdx];
      const tradingDaysCount = eIdx - sIdx + 1;
      const fxChange = (endRow.fx / startRow.fx) - 1;

      document.getElementById("fxBadge").textContent =
        `USD/CAD: ${startRow.fx.toFixed(4)} → ${endRow.fx.toFixed(4)} (${fmtPct(fxChange)})`;

      const startNote = fixedStart !== startRow.d ? `${fixedStart} (LOCF ${startRow.d})` : fixedStart;
      const endNote = fixedEnd !== endRow.d ? `${fixedEnd} (LOCF ${endRow.d})` : fixedEnd;
      document.getElementById("rangeInfo").textContent =
        `${startNote} → ${endNote} · ${currencyMode === "CAD" ? "CAD" : "Native"}`;
      document.getElementById("compoundingNote").textContent =
        `Compounded across ${tradingDaysCount} daily trading closes (${startRow.d} to ${endRow.d})`;

      // Daily compounding for all series
      const compoundedMap = {};
      SERIES.forEach(s => { compoundedMap[s.key] = compoundWealth(sIdx, eIdx, s); });

      const datasets = SERIES.filter(s => s.on).map(s => {
        const pts = compoundedMap[s.key].filter(p => plotMode === "DAILY" || isEomIdx(p.idx, sIdx, eIdx));
        return {
          label: s.name,
          data: pts.map(p => ({
            x: Date.parse(p.d + "T00:00:00Z"),
            y: chartMode === "PCT" ? (p.w - 1) * 100 : p.w * 10000,
            d: p.d
          })),
          borderColor: s.color,
          backgroundColor: s.color,
          borderWidth: 2.3,
          pointRadius: plotMode === "EOM" ? 3.2 : 0,
          pointHoverRadius: 5,
          tension: 0.08
        };
      });

      const ctx = document.getElementById("perfChart").getContext("2d");
      if (chart) chart.destroy();
      chart = new Chart(ctx, {
        type: "line",
        data: { datasets },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          interaction: { mode: "nearest", axis: "x", intersect: false },
          plugins: {
            legend: { display: false },
            tooltip: {
              backgroundColor: "#0f172a", borderColor: "#334155", borderWidth: 1,
              callbacks: {
                title: (items) => items[0]?.raw?.d || "",
                label: (c) => chartMode === "PCT"
                  ? ` ${c.dataset.label}: ${c.parsed.y >= 0 ? "+" : ""}${c.parsed.y.toFixed(2)}%`
                  : ` ${c.dataset.label}: $${c.parsed.y.toLocaleString("en-CA", { maximumFractionDigits: 0 })}`
              }
            }
          },
          scales: {
            x: {
              type: "linear",
              min: Date.parse(startRow.d + "T00:00:00Z"),
              max: Date.parse(endRow.d + "T00:00:00Z"),
              ticks: {
                color: "#94a3b8",
                maxTicksLimit: 10,
                callback: (v) => new Date(v).toISOString().slice(0, 10)
              },
              grid: { color: "rgba(148,163,184,0.08)" }
            },
            y: {
              ticks: {
                color: "#94a3b8",
                callback: (v) => chartMode === "PCT" ? `${v >= 0 ? "+" : ""}${Number(v).toFixed(0)}%` : `$${Number(v).toLocaleString()}`
              },
              grid: { color: "rgba(148,163,184,0.1)" }
            }
          }
        }
      });

      // Summary metrics
      const ey = +endRow.d.slice(0, 4);
      const em = +endRow.d.slice(5, 7);
      const qStartM = String(Math.floor((em - 1) / 3) * 3 + 1).padStart(2, "0");
      const mtdIdx = findIdxStrictlyBefore(`${endRow.d.slice(0, 7)}-01`);
      const qtdIdx = findIdxStrictlyBefore(`${ey}-${qStartM}-01`);
      const ytdIdx = findIdxStrictlyBefore(`${ey}-01-01`);
      const days = (Date.parse(endRow.d + "T00:00:00Z") - Date.parse(startRow.d + "T00:00:00Z")) / 86400000;
      const years = days / 365.25;

      // Status classification relative to Weekly Settled NAV
      let statusText, statusClass;
      if (endRow.d === NAV.settledNavDate) {
        statusText = `Settled NAV (${endRow.d})`;
        statusClass = "status-settled";
      } else if (endRow.d > NAV.settledNavDate) {
        statusText = `Unsettled · Ahead of NAV (${endRow.d})`;
        statusClass = "status-pending";
      } else {
        statusText = `Final Close (${endRow.d})`;
        statusClass = "status-close";
      }

      latestSummary = SERIES.map(s => {
        const endVal = valAt(endRow, s);
        const seriesPts = compoundedMap[s.key];
        const itd = seriesPts[seriesPts.length - 1].w - 1;
        const cagr = years > 1 ? Math.pow(1 + itd, 1 / years) - 1 : null;
        const mtd = mtdIdx != null ? compoundWealth(mtdIdx, eIdx, s).slice(-1)[0].w - 1 : null;
        const qtd = qtdIdx != null ? compoundWealth(qtdIdx, eIdx, s).slice(-1)[0].w - 1 : null;
        const ytd = ytdIdx != null ? compoundWealth(ytdIdx, eIdx, s).slice(-1)[0].w - 1 : null;
        return {
          s, level: endVal, curr: currencyMode === "CAD" ? "CAD" : s.native,
          mtd, qtd, ytd, itd, cagr, status: statusText, statusClass
        };
      });

      // KPI Strip
      const byItd = [...latestSummary].sort((a, b) => b.itd - a.itd);
      const top = byItd[0];
      const bot = byItd[byItd.length - 1];
      const tsxRow = latestSummary.find(r => r.s.key === "tsx");
      const spxRow = latestSummary.find(r => r.s.key === "spx");
      const spread = tsxRow.itd - spxRow.itd;
      const cls = (v) => v == null ? "" : (v >= 0 ? "pos" : "neg");

      document.getElementById("kpiGrid").innerHTML = `
        <div class="kpi">
          <div class="kpi-label">Top Performer (ITD)</div>
          <div class="kpi-val ${cls(top.itd)}">${fmtPct(top.itd)}</div>
          <div class="kpi-sub">${top.s.name} (${currencyMode})</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Lowest Performer (ITD)</div>
          <div class="kpi-val ${cls(bot.itd)}">${fmtPct(bot.itd)}</div>
          <div class="kpi-sub">${bot.s.name} (${currencyMode})</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">TSX vs. S&amp;P 500 Spread</div>
          <div class="kpi-val ${cls(spread)}">${fmtPct(spread)}</div>
          <div class="kpi-sub">${spread >= 0 ? "Canada outperforming US" : "US outperforming Canada"}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">USD/CAD FX Impact</div>
          <div class="kpi-val ${cls(fxChange)}">${fmtPct(fxChange)}</div>
          <div class="kpi-sub">${startRow.fx.toFixed(4)} → ${endRow.fx.toFixed(4)}</div>
        </div>
      `;

      // Sort & render summary table
      latestSummary.sort((a, b) => {
        const col = sortState.col;
        const av = col === "name" ? a.s.name : (col === "status" ? a.status : (a[col] ?? -999));
        const bv = col === "name" ? b.s.name : (col === "status" ? b.status : (b[col] ?? -999));
        return typeof av === "string" ? av.localeCompare(bv) * sortState.dir : (av - bv) * sortState.dir;
      });

      document.getElementById("summaryBody").innerHTML = latestSummary.map(r => `
        <tr>
          <td><span class="dot" style="background:${r.s.color};margin-right:8px;"></span><strong>${r.s.name}</strong><span class="sub">${r.s.ticker} &middot; Native ${r.s.native}</span></td>
          <td><strong>${fmtNum(r.level)}</strong><span class="sub">${r.curr}</span></td>
          <td class="${cls(r.mtd)}">${fmtPct(r.mtd)}</td>
          <td class="${cls(r.qtd)}">${fmtPct(r.qtd)}</td>
          <td class="${cls(r.ytd)}">${fmtPct(r.ytd)}</td>
          <td class="${cls(r.itd)}">${fmtPct(r.itd)}${r.cagr != null ? `<span class="sub">${fmtPct(r.cagr)} ann.</span>` : ""}</td>
          <td><span class="status-pill ${r.statusClass}">${r.status}</span></td>
        </tr>
      `).join("");

      // EOM Compounded Schedule
      const eomIndices = [];
      for (let i = sIdx; i <= eIdx; i++) {
        if (isEomIdx(i, sIdx, eIdx)) eomIndices.push(i);
      }

      latestEomRows = eomIndices.map((idx, pos) => {
        const prevIdx = pos > 0 ? eomIndices[pos - 1] : null;
        const rowObj = { d: DATA[idx].d, fx: DATA[idx].fx, vals: {} };
        SERIES.forEach(s => {
          const wNow = compoundedMap[s.key][idx - sIdx].w;
          const wPrev = prevIdx != null ? compoundedMap[s.key][prevIdx - sIdx].w : null;
          rowObj.vals[s.key] = {
            cum: wNow - 1,
            per: wPrev != null ? (wNow / wPrev) - 1 : null,
            val: wNow * 10000
          };
        });
        return rowObj;
      });

      document.getElementById("eomBody").innerHTML = latestEomRows.map(r => {
        const cell = (k) => {
          const obj = r.vals[k];
          if (eomTab === "CUM") return `<td class="${cls(obj.cum)}">${fmtPct(obj.cum)}</td>`;
          if (eomTab === "PER") return `<td class="${cls(obj.per)}">${fmtPct(obj.per)}</td>`;
          return `<td>$${fmtNum(obj.val)}</td>`;
        };
        return `<tr><td><strong>${r.d}</strong></td>${SERIES.map(s => cell(s.key)).join("")}<td>${r.fx.toFixed(4)}</td></tr>`;
      }).join("");
    }

    // --- Event Listeners ---
    function syncEndPresetHighlight() {
      const val = endInput.value;
      document.querySelectorAll("#endPresets button").forEach(b => {
        b.classList.remove("nav-active", "active");
        const k = b.dataset.end;
        if (k === "SETTLED" && val === NAV.settledNavDate) b.classList.add("nav-active");
        else if (k === "LATEST_FRI" && val === NAV.latestFriDate && val !== NAV.settledNavDate) b.classList.add("active");
        else if (k === "PRIOR_EOM" && val === NAV.priorEomDate) b.classList.add("active");
        else if (k === "LATEST_CLOSE" && val === NAV.latestCloseDate && val !== NAV.settledNavDate) b.classList.add("active");
      });
    }

    document.querySelectorAll("#endPresets button").forEach(btn => {
      btn.addEventListener("click", () => {
        const k = btn.dataset.end;
        if (k === "SETTLED") endInput.value = NAV.settledNavDate;
        else if (k === "LATEST_FRI") endInput.value = NAV.latestFriDate;
        else if (k === "PRIOR_EOM") endInput.value = NAV.priorEomDate;
        else if (k === "LATEST_CLOSE") endInput.value = NAV.latestCloseDate;
        syncEndPresetHighlight();
        if (activeLookback) applyLookback(activeLookback);
        render();
      });
    });

    endInput.addEventListener("change", () => {
      syncEndPresetHighlight();
      if (activeLookback) applyLookback(activeLookback);
      render();
    });

    startInput.addEventListener("change", () => {
      activeLookback = null;
      document.querySelectorAll("#lookbackPresets button").forEach(b => b.classList.remove("active"));
      render();
    });

    document.querySelectorAll("#lookbackPresets button").forEach(btn => {
      btn.addEventListener("click", () => {
        applyLookback(btn.dataset.lb);
        render();
      });
    });

    const wireToggle = (a, b, fn) => {
      document.getElementById(a).onclick = () => { document.getElementById(a).classList.add("active"); document.getElementById(b).classList.remove("active"); fn(a); render(); };
      document.getElementById(b).onclick = () => { document.getElementById(b).classList.add("active"); document.getElementById(a).classList.remove("active"); fn(b); render(); };
    };
    wireToggle("currCad", "currNative", (id) => { currencyMode = id === "currCad" ? "CAD" : "NATIVE"; });
    wireToggle("plotEom", "plotDaily",  (id) => { plotMode = id === "plotEom" ? "EOM" : "DAILY"; });
    wireToggle("modePct", "modeGrowth", (id) => { chartMode = id === "modePct" ? "PCT" : "GROWTH"; });

    ["eomTabCum", "eomTabPer", "eomTabVal"].forEach(id => {
      document.getElementById(id).onclick = () => {
        ["eomTabCum", "eomTabPer", "eomTabVal"].forEach(x => document.getElementById(x).classList.remove("active"));
        document.getElementById(id).classList.add("active");
        eomTab = id === "eomTabCum" ? "CUM" : (id === "eomTabPer" ? "PER" : "VAL");
        render();
      };
    });

    document.querySelectorAll("#summaryTable th[data-sort]").forEach(th => {
      th.addEventListener("click", () => {
        const col = th.dataset.sort;
        if (sortState.col === col) sortState.dir *= -1;
        else { sortState.col = col; sortState.dir = col === "name" ? 1 : -1; }
        render();
      });
    });

    function downloadCsv(filename, csvText) {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([csvText], { type: "text/csv;charset=utf-8;" }));
      a.download = filename;
      a.click();
    }

    document.getElementById("exportSummaryCsv").onclick = () => {
      const header = ["Index","Ticker","Currency","End Level","MTD","QTD","YTD","Inception to Date","CAGR","Status"];
      const rows = latestSummary.map(r => [
        `"${r.s.name}"`, r.s.ticker, r.curr, r.level.toFixed(2),
        fmtPct(r.mtd), fmtPct(r.qtd), fmtPct(r.ytd), fmtPct(r.itd), fmtPct(r.cagr), `"${r.status}"`
      ].join(","));
      downloadCsv(`summary-${endInput.value}-${currencyMode.toLowerCase()}.csv`, [header.join(","), ...rows].join("\n"));
    };

    document.getElementById("exportEomCsv").onclick = () => {
      const header = ["Date", ...SERIES.map(s => `"${s.name}"`), "USD/CAD"];
      const rows = latestEomRows.map(r => [r.d, ...SERIES.map(s => {
        const o = r.vals[s.key];
        return eomTab === "CUM" ? fmtPct(o.cum) : (eomTab === "PER" ? fmtPct(o.per) : o.val.toFixed(2));
      }), r.fx.toFixed(4)].join(","));
      downloadCsv(`eom-schedule-${endInput.value}-${currencyMode.toLowerCase()}.csv`, [header.join(","), ...rows].join("\n"));
    };

    syncEndPresetHighlight();
    render();
  </script>
</body>
</html>
"""


def main():
    records, meta = build_dataset()
    payload_json = json.dumps({"records": records, "meta": meta}, separators=(",", ":"))
    html = HTML_TEMPLATE.replace("__PAYLOAD_JSON__", payload_json)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write(html)

    abs_path = os.path.abspath(OUTPUT_FILE)
    print(f"\nDone! Wrote {len(records)} daily closes ({meta['firstDate']} -> {meta['lastDate']}) to:\n  {abs_path}")

    # Auto-download in Google Colab; auto-open browser locally (suppressed in GitHub Actions)
    try:
        from google.colab import files  # type: ignore
        files.download(OUTPUT_FILE)
    except ImportError:
        if os.environ.get("GITHUB_ACTIONS") != "true":
            webbrowser.open(f"file://{abs_path}")


if __name__ == "__main__":
    main()
