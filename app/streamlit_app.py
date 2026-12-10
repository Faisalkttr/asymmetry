# app/streamlit_app.py — ASYM-X · COMMAND DECK (fast + security-hardened)
# Speed: single boot connection, no separate online probe, non-blocking fonts,
#        lazy page queries, 300s cache.
# Security: all user/DB text escaped via _esc(); no DDL in app; dispatch gated.
# Secrets: NEON_DSN, GH_REPO, GH_PAT (fine-grained, Actions read+write, this repo only).

import html as _html
import json
import time as _time
import datetime as dt
import streamlit as st
import pandas as pd
import requests

st.set_page_config(page_title="ASYM-X · Command Deck", page_icon="◮",
                   layout="wide", initial_sidebar_state="collapsed")

def _esc(s):
    return _html.escape("" if s is None else str(s), quote=True)

# Non-blocking fonts (display=swap paints text immediately in fallback).
st.markdown(
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?'
    'family=Space+Grotesk:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600'
    '&display=swap">', unsafe_allow_html=True)

CSS = """
:root{
  --ink:#0a0d13; --ink2:#0e131c; --surface:#141a26; --surface2:#1a2231;
  --line:#26334a; --text:#f4efe6; --muted:#94a1b6;
  --up:#54f28a; --up2:#19c37d; --loss:#ff4d4d; --warn:#ffb020;
  --info:#38c7ff; --opt:#ff4fd8; --gold:#e8c15a; --peri:#7aa2ff;
}
html,body,.stApp{background:var(--ink);color:var(--text);
  font-family:'Space Grotesk',system-ui,sans-serif;}
.stApp{background:
  radial-gradient(1100px 520px at 88% -10%, rgba(25,195,125,.16), transparent 60%),
  radial-gradient(900px 480px at -12% 8%, rgba(56,199,255,.13), transparent 60%),
  radial-gradient(760px 420px at 55% 112%, rgba(255,79,216,.10), transparent 62%),
  linear-gradient(180deg,var(--ink) 0%,var(--ink2) 100%);}
.stApp::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:0;opacity:.05;
  background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='140' height='140'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='140' height='140' filter='url(%23n)'/%3E%3C/svg%3E");}
#MainMenu,footer{visibility:hidden;}
header[data-testid="stHeader"]{background:transparent;}
*::-webkit-scrollbar{width:10px;height:10px;}
*::-webkit-scrollbar-track{background:var(--ink2);border-radius:8px;}
*::-webkit-scrollbar-thumb{background:linear-gradient(180deg,var(--up2),var(--info));
  border-radius:8px;border:2px solid var(--ink2);}
*{scrollbar-width:thin;scrollbar-color:var(--up2) var(--ink2);}

.brand{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap;margin:2px 0 4px;}
.brand h1{font-size:clamp(26px,4vw,38px);font-weight:700;letter-spacing:-.5px;margin:0;}
.brand h1 em{font-style:normal;color:var(--up);}
.tagline{color:var(--muted);font-size:14px;max-width:760px;line-height:1.5;}
.chip{display:inline-flex;align-items:center;gap:7px;padding:4px 12px;border-radius:999px;
  font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.12em;
  border:1px solid var(--line);background:var(--surface);color:var(--muted);}
.chip.live{border-color:rgba(84,242,138,.5);color:var(--up);}
.chip.live i{width:7px;height:7px;border-radius:50%;background:var(--up);
  box-shadow:0 0 10px var(--up);animation:pulse 1.6s infinite;}
.chip.snap{border-color:rgba(255,176,32,.5);color:var(--warn);}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}

div[role="radiogroup"]{display:flex;gap:8px;overflow-x:auto;padding:6px 2px 10px;}
div[role="radiogroup"] label{flex:0 0 auto;padding:8px 18px;border-radius:999px;
  border:1px solid var(--line);background:var(--surface);cursor:pointer;
  font-weight:600;font-size:14px;color:var(--muted);transition:all .18s;}
div[role="radiogroup"] label:hover{border-color:var(--info);color:var(--text);}
div[role="radiogroup"] label:has(input:checked){background:linear-gradient(120deg,
  rgba(25,195,125,.22),rgba(56,199,255,.18));border-color:var(--up);color:var(--text);
  box-shadow:0 0 18px rgba(84,242,138,.18);}
div[role="radiogroup"] label p{font-size:14px;}

.stButton>button{background:linear-gradient(140deg,var(--surface2),var(--surface));
  border:1px solid var(--line);color:var(--text);border-radius:12px;font-weight:600;
  font-family:'Space Grotesk';padding:8px 18px;transition:all .18s;}
.stButton>button:hover{border-color:var(--up);box-shadow:0 0 16px rgba(84,242,138,.22);
  transform:translateY(-1px);}
.stButton>button:disabled{opacity:.45;cursor:not-allowed;}
.stTextInput input,.stTextArea textarea,.stSelectbox div[data-baseweb="select"]>div,
.stMultiSelect div[data-baseweb="select"]>div{background:var(--surface)!important;
  border:1px solid var(--line)!important;border-radius:12px!important;color:var(--text)!important;}
.stSlider div[data-baseweb="slider"]>div>div{background:var(--up2)!important;}

.metric-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));gap:14px;}
.card{background:linear-gradient(160deg,var(--surface),var(--surface2));
  border:1px solid var(--line);border-radius:18px;padding:20px;position:relative;overflow:hidden;}
.card::after{content:"";position:absolute;top:0;left:0;right:0;height:3px;
  background:linear-gradient(90deg,var(--acc,var(--up)),transparent);}
.card .lbl{font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.16em;
  color:var(--muted);text-transform:uppercase;}
.card .num{font-family:'IBM Plex Mono',monospace;font-weight:600;
  font-size:clamp(30px,4.6vw,46px);letter-spacing:-1.5px;margin:6px 0 2px;color:var(--text);}
.card .sub{font-size:12.5px;color:var(--muted);}
.card.up{--acc:var(--up);} .card.info{--acc:var(--info);}
.card.gold{--acc:var(--gold);} .card.opt{--acc:var(--opt);}

.prog{height:12px;background:var(--surface2);border-radius:8px;overflow:hidden;
  border:1px solid var(--line);}
.prog>i{display:block;height:100%;border-radius:8px;
  background:linear-gradient(90deg,var(--up2),var(--up),var(--info));
  box-shadow:0 0 14px rgba(84,242,138,.4);}
.panel{background:var(--surface);border:1px solid var(--line);border-radius:18px;padding:20px;}
.panel h3{margin:0 0 12px;font-size:17px;font-weight:600;}
.bar-row{display:grid;grid-template-columns:120px 1fr 74px;gap:12px;align-items:center;
  padding:7px 0;border-bottom:1px dashed var(--line);}
.bar-row:last-child{border-bottom:none;}
.bar-row .f{font-family:'IBM Plex Mono',monospace;font-size:12px;color:var(--muted);}
.bar-row .v{font-family:'IBM Plex Mono',monospace;font-size:12px;text-align:right;color:var(--text);}
.bar{height:10px;border-radius:6px;}
.phases{display:flex;gap:10px;overflow-x:auto;padding-bottom:6px;}
.phase{flex:0 0 auto;min-width:158px;border:1px solid var(--line);border-radius:14px;
  padding:12px 14px;background:var(--surface);}
.phase b{display:block;font-size:13px;}
.phase span{font-size:11.5px;color:var(--muted);}
.phase.live{border-color:var(--up);box-shadow:0 0 18px rgba(84,242,138,.15);}
.phase.live b{color:var(--up);}
.phase.next{border-color:var(--info);} .phase.next b{color:var(--info);}
.rule{border-left:3px solid var(--up);background:var(--surface);border-radius:0 12px 12px 0;
  padding:12px 16px;margin:8px 0;font-size:14px;}
.rule.red{border-left-color:var(--loss);} .rule.amber{border-left-color:var(--warn);}
.tbl{width:100%;border-collapse:collapse;font-family:'IBM Plex Mono',monospace;font-size:12.5px;}
.tbl th{text-align:left;color:var(--muted);font-weight:500;letter-spacing:.1em;font-size:10.5px;
  text-transform:uppercase;padding:8px 10px;border-bottom:1px solid var(--line);}
.tbl td{padding:9px 10px;border-bottom:1px dashed var(--line);}
.tbl tr:hover td{background:rgba(56,199,255,.06);}
.tblwrap{overflow-x:auto;border:1px solid var(--line);border-radius:14px;background:var(--surface);}
.pill{display:inline-block;padding:2px 10px;border-radius:999px;font-size:11px;
  font-family:'IBM Plex Mono',monospace;border:1px solid var(--line);}
.pill.up{color:var(--up);border-color:rgba(84,242,138,.45);}
.pill.loss{color:var(--loss);border-color:rgba(255,77,77,.45);}
.pill.warn{color:var(--warn);border-color:rgba(255,176,32,.45);}
.pill.info{color:var(--info);border-color:rgba(56,199,255,.45);}
.pill.opt{color:var(--opt);border-color:rgba(255,79,216,.45);}
.drawer{border:1px solid var(--line);border-left:4px solid var(--info);border-radius:14px;
  background:linear-gradient(150deg,var(--surface2),var(--surface));padding:18px;}
.empty{border:1px dashed var(--line);border-radius:16px;padding:26px;text-align:center;
  color:var(--muted);background:rgba(20,26,38,.6);}
.empty b{color:var(--text);}
a{color:var(--info);}
.jcard{border:1px solid var(--line);border-radius:14px;background:var(--surface);
  padding:14px 16px;margin:10px 0;}
.jcard h4{margin:0 0 4px;font-size:15px;}
.jcard .meta{font-family:'IBM Plex Mono',monospace;font-size:11px;color:var(--muted);}
.jcard p{font-size:13.5px;color:var(--text);line-height:1.55;margin:8px 0 4px;
  white-space:pre-wrap;word-break:break-word;}
@media(max-width:720px){
  [data-testid="column"]{width:100%!important;flex:1 1 100%!important;min-width:100%!important;}
  .bar-row{grid-template-columns:88px 1fr 60px;}
}
"""
st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)

# ─────────────────────────── data layer (READ/WRITE only, no DDL) ───────────────────────────
SNAPSHOT = {"candidates": 6013, "universe": 0, "facts": 248423, "filings": 1476}
SNAP_FORMS = [("4", 516), ("424B2", 279), ("8-K", 155), ("144", 149), ("6-K", 100),
              ("FWP", 40), ("SCHEDULE 13G/A", 22), ("3", 18), ("SCHEDULE 13D/A", 17),
              ("10-Q", 14)]
REV_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")
HUES = ["#54f28a", "#38c7ff", "#ffb020", "#ff4fd8", "#e8c15a", "#ff4d4d", "#7aa2ff",
        "#4dd0e1", "#19c37d", "#94a1b6"]
LAST_ERROR = ""

def dsn():
    try:
        return st.secrets["NEON_DSN"]
    except Exception:
        return ""

def _run(sql, params=None, attempts=2, timeout=20):
    import psycopg
    last = None
    for a in range(attempts):
        try:
            with psycopg.connect(dsn(), connect_timeout=timeout) as c:
                return pd.read_sql(sql, c, params=params)
        except Exception as e:
            last = e
    raise last

def execute(sql, params=None):
    _run(sql, params, attempts=2, timeout=15)

@st.cache_data(ttl=300, show_spinner=False)
def boot():
    """ONE connection, all header queries. Returns None if DB unreachable."""
    import psycopg
    if not dsn():
        return None
    try:
        with psycopg.connect(dsn(), connect_timeout=20) as c:
            h = pd.read_sql("""SELECT (SELECT COUNT(*) FROM companies) candidates,
                 (SELECT COUNT(*) FROM companies WHERE active) universe,
                 (SELECT COUNT(*) FROM facts) facts,
                 (SELECT COUNT(*) FROM filings) filings,
                 (SELECT MAX(filed) FROM filings) latest""", c).iloc[0]
            f = pd.read_sql("""SELECT form, COUNT(*) n FROM filings
                 GROUP BY form ORDER BY n DESC LIMIT 10""", c)
            try:
                q = pd.read_sql("""SELECT status, reason_code, COUNT(*) n
                     FROM qualification_log WHERE as_of=CURRENT_DATE
                     GROUP BY status, reason_code ORDER BY n DESC""", c)
            except Exception:
                q = pd.DataFrame(columns=["status", "reason_code", "n"])
            try:
                b = pd.read_sql("""SELECT day, provider, calls, tokens FROM llm_budget
                     ORDER BY day DESC, provider""", c)
            except Exception:
                b = pd.DataFrame(columns=["day", "provider", "calls", "tokens"])
        return {"candidates": int(h.candidates), "universe": int(h.universe),
                "facts": int(h.facts), "filings": int(h.filings),
                "latest": str(h.latest)[:10] if h.latest is not None else None,
                "forms": [(r.form, int(r.n)) for r in f.itertuples()],
                "qual": q, "budget": b}
    except Exception:
        return None

@st.cache_data(ttl=300, show_spinner=False)
def universe_rows():
    global LAST_ERROR
    tags = list(REV_TAGS)
    try:
        d = _run("""
            SELECT c.cik, c.ticker, c.name, c.exchange,
                   lr.val AS revenue, lr.period_end AS period,
                   COALESCE(q.n, 0) AS quarters
            FROM companies c
            LEFT JOIN LATERAL (
                SELECT f.val, f.period_end FROM facts f
                WHERE f.cik = c.cik AND f.tag = ANY(%s)
                ORDER BY f.period_end DESC LIMIT 1) lr ON TRUE
            LEFT JOIN LATERAL (
                SELECT COUNT(DISTINCT f.period_end) AS n FROM facts f
                WHERE f.cik = c.cik AND f.tag = ANY(%s) AND f.val > 0) q ON TRUE
            WHERE c.active ORDER BY c.ticker""", (tags, tags))
        LAST_ERROR = ""
        return d, True
    except Exception as e:
        LAST_ERROR = str(e)[:300]
        return pd.DataFrame(columns=["cik", "ticker", "name", "exchange",
                                     "revenue", "period", "quarters"]), False

@st.cache_data(ttl=60, show_spinner=False)
def watchlist():
    try:
        return set(_run("SELECT cik FROM watchlist").cik.astype(str))
    except Exception:
        return set()

@st.cache_data(ttl=60, show_spinner=False)
def saved_views():
    try:
        return _run("SELECT name, payload FROM views ORDER BY name")
    except Exception:
        return pd.DataFrame(columns=["name", "payload"])

@st.cache_data(ttl=60, show_spinner=False)
def journal_rows():
    try:
        return _run("SELECT id, created, title, ticker, stance, body "
                    "FROM journal ORDER BY id DESC")
    except Exception:
        return pd.DataFrame(columns=["id", "created", "title", "ticker", "stance", "body"])

# ─────────────────────────── chrome ───────────────────────────
B = boot()
LIVE = B is not None
H = {k: B[k] for k in SNAPSHOT} if LIVE else dict(SNAPSHOT)
F = B["forms"] if LIVE else list(SNAP_FORMS)
FRESH = B["latest"] if LIVE else None

st.markdown(
    '<div class="brand"><h1>◮ ASYM<em>-X</em></h1>'
    + ('<span class="chip live"><i></i>PHASE 1 · FOUNDATION LIVE</span>' if LIVE
       else '<span class="chip snap">OFFLINE · LAST SNAPSHOT</span>')
    + f'<span class="chip">{dt.date.today():%d %b %Y}</span>'
    + (f'<span class="chip">filings thru {_esc(FRESH)}</span>' if FRESH else '')
    + '</div>'
    '<p class="tagline">An evidence engine with adversarial reasoning — not an oracle. '
    'It scans filings, detects change before consensus, tests the economics, and hands you '
    'a short list for human investigation. <b>Research queue only. No automatic trading.</b></p>',
    unsafe_allow_html=True)

nav = st.radio("nav", ["Command", "Universe", "Queue", "Journal", "Calibration"],
               horizontal=True, label_visibility="collapsed", key="nav")

a, b, c = st.columns([1.6, 1, 2])
with a:
    confirm = st.checkbox("I understand this spends Actions minutes + price quota",
                          key="dispatch_confirm")
    cooldown = (_time.time() - st.session_state.get("last_dispatch", 0)) < 60
    if st.button("▶  Run daily pipeline", disabled=(not confirm) or cooldown):
        try:
            r = requests.post(
                f"https://api.github.com/repos/{st.secrets['GH_REPO']}"
                f"/actions/workflows/daily.yml/dispatches",
                headers={"Authorization": f"Bearer {st.secrets['GH_PAT']}",
                         "Accept": "application/vnd.github+json"},
                json={"ref": "main"}, timeout=20)
            if r.status_code == 204:
                st.session_state["last_dispatch"] = _time.time()
                st.toast("Pipeline dispatched ✓", icon="✅")
            else:
                st.toast(f"Dispatch failed ({r.status_code}) — check GH_REPO / GH_PAT",
                         icon="⚠️")
        except Exception as e:
            st.toast(f"Dispatch error: {_esc(e)}", icon="⚠️")
with b:
    if st.button("⟳  Refresh data"):
        st.cache_data.clear()
        st.rerun()
with c:
    st.markdown(f'<span class="chip">universe {H["universe"]} / 500</span> '
                f'<span class="chip">{H["facts"]:,} facts sourced</span>',
                unsafe_allow_html=True)

st.write("")

# ─────────────────────────── COMMAND ───────────────────────────
if nav == "Command":
    pct = min(100, round(H["universe"] / 500 * 100))
    st.markdown(f"""
    <div class="metric-grid">
      <div class="card info"><div class="lbl">Candidates</div>
        <div class="num">{H['candidates']:,}</div>
        <div class="sub">US-listed pool under surveillance</div></div>
      <div class="card up"><div class="lbl">Universe · target 500</div>
        <div class="num">{H['universe']:,}</div>
        <div class="sub">qualified: liquidity · cap · ≥8 operating quarters</div></div>
      <div class="card gold"><div class="lbl">Financial facts</div>
        <div class="num">{H['facts']:,}</div>
        <div class="sub">XBRL rows, each with accession + filed date</div></div>
      <div class="card opt"><div class="lbl">Filings stored</div>
        <div class="num">{H['filings']:,}</div>
        <div class="sub">insider · offerings · events · financials</div></div>
    </div>
    <div style="height:16px"></div>
    <div class="panel"><h3>Universe fill — {pct}%</h3>
      <div class="prog"><i style="width:{pct}%"></i></div>
      <p style="color:var(--muted);font-size:13px;margin:10px 0 0">
      The free price feed admits 8 symbols/minute, so the universe fills across several daily
      runs. Every admitted company already carries its audited fact history.</p></div>
    """, unsafe_allow_html=True)

    st.write("")
    left, right = st.columns([1.25, 1])
    with left:
        mx = max(n for _, n in F) or 1
        rows = ""
        for i, (form, n) in enumerate(F):
            w = max(3, round(n / mx * 100))
            rows += (f'<div class="bar-row"><span class="f">{_esc(form)}</span>'
                     f'<span class="bar" style="width:{w}%;background:linear-gradient(90deg,'
                     f'{HUES[i % len(HUES)]}88,{HUES[i % len(HUES)]})"></span>'
                     f'<span class="v">{n:,}</span></div>')
        st.markdown(f'<div class="panel"><h3>Filings by type — what the engine is reading</h3>'
                    f'{rows}</div>', unsafe_allow_html=True)
    with right:
        st.markdown("""
        <div class="panel"><h3>Delivery roadmap</h3><div class="phases">
          <div class="phase live"><b>1 · Foundation</b><span>live — ingestion self-feeding</span></div>
          <div class="phase next"><b>2 · Engines</b><span>next — deterministic scores</span></div>
          <div class="phase"><b>3 · Analysts</b><span>bull / bear / forensic</span></div>
          <div class="phase"><b>4 · Backtest</b><span>point-in-time only</span></div>
          <div class="phase"><b>5 · Paper</b><span>journal + calibration</span></div>
        </div>
        <h3 style="margin-top:18px">Permanent rules</h3>
        <div class="rule">No claim without evidence.</div>
        <div class="rule red">No upside case without an independently constructed bear case.</div>
        <div class="rule amber">No investment decision made automatically.</div>
        </div>""", unsafe_allow_html=True)

    st.write("")
    st.markdown('<div class="panel"><h3>Qualification decisions today</h3>',
                unsafe_allow_html=True)
    Q = B["qual"] if LIVE else pd.DataFrame(columns=["status", "reason_code", "n"])
    if len(Q):
        tones = {"QUALIFIED": "up", "INELIGIBLE": "loss", "INDETERMINATE": "warn"}
        body = ""
        for r in Q.itertuples():
            tone = tones.get(r.status, "info")
            body += (f"<tr><td><span class='pill {tone}'>{_esc(r.status)}</span></td>"
                     f"<td>{_esc(r.reason_code) or '—'}</td><td>{int(r.n):,}</td></tr>")
        st.markdown(f'<div class="tblwrap"><table class="tbl"><thead><tr>'
                    f'<th>Status</th><th>Reason</th><th>Count</th></tr></thead>'
                    f'<tbody>{body}</tbody></table></div>', unsafe_allow_html=True)
    else:
        st.markdown('<div class="empty"><b>No qualification decisions logged today.</b><br>'
                    'Run the daily pipeline to evaluate candidates.</div>',
                    unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

    st.write("")
    st.markdown('<div class="panel"><h3>AI budget ledger</h3>', unsafe_allow_html=True)
    Bud = B["budget"] if LIVE else pd.DataFrame()
    if len(Bud):
        st.dataframe(Bud, use_container_width=True, hide_index=True)
    else:
        st.markdown('<div class="empty"><b>No model calls yet — and that is correct.</b><br>'
                    'Phase 1 is deterministic: Python reads every filing. The analyst team '
                    '(Gemini → Groq → OpenRouter, budgeted) wakes in Phase 3.</div>',
                    unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

# ─────────────────────────── UNIVERSE ───────────────────────────
elif nav == "Universe":
    U, u_live = universe_rows()
    WL = watchlist()
    V = saved_views()

    st.markdown('<div class="panel"><h3>Observation controls</h3>', unsafe_allow_html=True)
    k1, k2, k3, k4 = st.columns([2, 2, 1.6, 1.4])
    with k1:
        st.text_input("Search ticker / name", key="u_search", placeholder="e.g. VRT, Vertiv…")
    with k2:
        ex_opts = sorted(U.exchange.dropna().unique().tolist()) if len(U) else ["NYSE", "Nasdaq"]
        st.multiselect("Exchange", ex_opts, default=ex_opts, key="u_exch")
    with k3:
        st.selectbox("Sort by", ["ticker", "revenue", "quarters"], key="u_sort")
    with k4:
        st.selectbox("Order", ["desc", "asc"], key="u_order")
    k5, k6, k7, k8 = st.columns([1.6, 1.6, 1.2, 1.6])
    with k5:
        st.slider("Min operating quarters", 0, 40, 8, key="u_minq")
    with k6:
        st.slider("Min revenue ($M)", 0, 5000, 0, key="u_minrev")
    with k7:
        st.toggle("Watchlist only", key="u_staronly")
    with k8:
        st.selectbox("Rows", [25, 50, 100, 200], index=1, key="u_pagesize")
    v1, v2, v3, v4 = st.columns([2, 1, 1.4, 1])
    with v1:
        st.selectbox("Saved view", ["—"] + V.name.tolist(), key="u_view")
    with v2:
        if st.button("Load view"):
            row = V[V.name == st.session_state.u_view]
            if len(row):
                for k, val in json.loads(row.iloc[0].payload).items():
                    st.session_state[k] = val
                st.rerun()
    with v3:
        st.text_input("Save current as", key="u_viewname", placeholder="name…")
    with v4:
        if st.button("Save"):
            if st.session_state.u_viewname.strip():
                payload = {k: st.session_state.get(k) for k in
                           ["u_search", "u_exch", "u_sort", "u_order", "u_minq",
                            "u_minrev", "u_staronly", "u_pagesize"]}
                try:
                    execute("""INSERT INTO views(name,payload) VALUES(%s,%s)
                               ON CONFLICT(name) DO UPDATE SET payload=EXCLUDED.payload""",
                            (st.session_state.u_viewname.strip(), json.dumps(payload)))
                    st.cache_data.clear()
                    st.toast("View saved ✓", icon="💾")
                    st.rerun()
                except Exception as e:
                    st.toast(f"Save failed: {_esc(e)}", icon="⚠️")
    r1, r2 = st.columns([1, 3])
    with r1:
        if st.button("Reset filters"):
            for k in ["u_search", "u_exch", "u_sort", "u_order", "u_minq", "u_minrev",
                      "u_staronly", "u_pagesize", "u_view"]:
                st.session_state.pop(k, None)
            st.rerun()
    with r2:
        if st.button("Delete saved view") and st.session_state.u_view != "—":
            try:
                execute("DELETE FROM views WHERE name=%s", (st.session_state.u_view,))
                st.cache_data.clear()
                st.toast("View deleted", icon="🗑")
                st.rerun()
            except Exception as e:
                st.toast(f"Delete failed: {_esc(e)}", icon="⚠️")
    st.markdown('</div>', unsafe_allow_html=True)
    st.write("")

    if not u_live:
        st.markdown(f'<div class="empty"><b>Could not load the universe.</b><br>'
                    f'<span style="color:var(--muted);font-size:12px">'
                    f'{_esc(LAST_ERROR) or "connection timed out"}</span><br><br>'
                    f'Press <b>⟳ Refresh data</b> above. If the database was asleep, '
                    f'the second try usually works.</div>', unsafe_allow_html=True)
    else:
        d = U.copy()
        d["revenue"] = pd.to_numeric(d.revenue, errors="coerce").fillna(0)
        d["quarters"] = pd.to_numeric(d.quarters, errors="coerce").fillna(0).astype(int)
        s = st.session_state.u_search.strip().lower()
        if s:
            d = d[d.ticker.str.lower().str.contains(s) | d.name.str.lower().str.contains(s)]
        if st.session_state.u_exch:
            d = d[d.exchange.isin(st.session_state.u_exch)]
        d = d[d.quarters >= st.session_state.u_minq]
        d = d[d.revenue >= st.session_state.u_minrev * 1e6]
        if st.session_state.u_staronly:
            d = d[d.cik.astype(str).isin(WL)]
        d = d.sort_values(st.session_state.u_sort,
                          ascending=(st.session_state.u_order == "asc"))
        d = d.head(st.session_state.u_pagesize)

        st.markdown(f'<span class="chip live"><i></i>{len(d)} shown</span> '
                    f'<span class="chip">{len(WL)} on watchlist</span>',
                    unsafe_allow_html=True)
        st.write("")
        if not len(d):
            st.markdown('<div class="empty"><b>No companies match these filters.</b><br>'
                        'Loosen a control above — the universe is still filling toward 500.</div>',
                        unsafe_allow_html=True)
        else:
            body = ""
            for r in d.itertuples():
                star = "★" if str(r.cik) in WL else "☆"
                rev = f"${r.revenue/1e6:,.0f}M" if r.revenue else "—"
                body += (f"<tr><td>{star} {_esc(r.ticker)}</td><td>{_esc(r.name)}</td>"
                         f"<td>{_esc(r.exchange)}</td><td>{rev}</td>"
                         f"<td><span class='pill info'>{int(r.quarters)} qtrs</span></td>"
                         f"<td>{_esc(r.period) if r.period else '—'}</td></tr>")
            st.markdown(f'<div class="tblwrap"><table class="tbl"><thead><tr>'
                        f'<th>Ticker</th><th>Company</th><th>Exch</th><th>Latest revenue</th>'
                        f'<th>History</th><th>Period</th></tr></thead><tbody>{body}</tbody>'
                        f'</table></div>', unsafe_allow_html=True)

        st.write("")
        d1, d2 = st.columns([1.4, 2])
        with d1:
            pick = st.selectbox("Inspect company", ["—"] + d.ticker.tolist(), key="u_pick")
        with d2:
            bulk = st.multiselect("Bulk select", d.ticker.tolist(), key="u_bulk")
        b1, b2, b3 = st.columns([1.4, 1.4, 1])
        with b1:
            if st.button("★ Add selected to watchlist") and bulk:
                try:
                    for t in bulk:
                        cik = str(U[U.ticker == t].iloc[0].cik)
                        execute("INSERT INTO watchlist(cik,ticker) VALUES(%s,%s) "
                                "ON CONFLICT DO NOTHING", (cik, t))
                    st.cache_data.clear()
                    st.toast(f"{len(bulk)} added ✓", icon="★")
                    st.rerun()
                except Exception as e:
                    st.toast(f"Failed: {_esc(e)}", icon="⚠️")
        with b2:
            if st.button("Remove selected") and bulk:
                removed = [(str(U[U.ticker == t].iloc[0].cik), t) for t in bulk]
                try:
                    for cik, _ in removed:
                        execute("DELETE FROM watchlist WHERE cik=%s", (cik,))
                    st.session_state["undo_wl"] = removed
                    st.cache_data.clear()
                    st.toast(f"{len(removed)} removed", icon="🗑")
                    st.rerun()
                except Exception as e:
                    st.toast(f"Failed: {_esc(e)}", icon="⚠️")
        with b3:
            if st.button("Undo") and st.session_state.get("undo_wl"):
                try:
                    for cik, t in st.session_state.pop("undo_wl"):
                        execute("INSERT INTO watchlist(cik,ticker) VALUES(%s,%s) "
                                "ON CONFLICT DO NOTHING", (cik, t))
                    st.cache_data.clear()
                    st.toast("Restored ✓", icon="↩️")
                    st.rerun()
                except Exception as e:
                    st.toast(f"Undo failed: {_esc(e)}", icon="⚠️")

        if pick != "—":
            row = U[U.ticker == pick].iloc[0]
            cik = str(row.cik)
            try:
                facts = _run("""SELECT tag, val, unit, period_end, form, accession, filed
                                 FROM facts WHERE cik=%s
                                 ORDER BY period_end DESC LIMIT 24""", (cik,))
            except Exception:
                facts = pd.DataFrame()
            starred = cik in WL
            st.markdown(f'<div class="drawer"><h3 style="margin:0">{_esc(row.ticker)} · '
                        f'{_esc(row.name)}</h3>'
                        f'<span class="chip">{_esc(row.exchange)}</span> '
                        f'<span class="chip">CIK {_esc(cik)}</span> '
                        f'<span class="chip">{int(row.quarters)} operating quarters</span></div>',
                        unsafe_allow_html=True)
            t1, t2 = st.columns([1, 2])
            with t1:
                if st.button("☆ Remove from watchlist" if starred
                             else "★ Add to watchlist"):
                    try:
                        if starred:
                            execute("DELETE FROM watchlist WHERE cik=%s", (cik,))
                            st.session_state["undo_wl"] = [(cik, row.ticker)]
                        else:
                            execute("INSERT INTO watchlist(cik,ticker) VALUES(%s,%s) "
                                    "ON CONFLICT DO NOTHING", (cik, row.ticker))
                        st.cache_data.clear()
                        st.rerun()
                    except Exception as e:
                        st.toast(f"Failed: {_esc(e)}", icon="⚠️")
            with t2:
                st.markdown(f'<a href="https://www.sec.gov/cgi-bin/browse-edgar?'
                            f'action=getcompany&CIK={_esc(cik)}&type=10-K&dateb=&owner=include'
                            f'&count=40" target="_blank">'
                            f'Open this company’s filings on SEC EDGAR ↗</a>',
                            unsafe_allow_html=True)
            if len(facts):
                fb = ""
                for r in facts.itertuples():
                    acc = str(r.accession)
                    link = (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
                            f"{acc.replace('-', '')}/{_esc(acc)}-index.htm")
                    val = float(r.val)
                    vs = f"${val/1e6:,.1f}M" if abs(val) >= 1e6 else f"{val:,.0f}"
                    fb += (f"<tr><td>{_esc(r.tag)}</td><td>{vs}</td><td>{_esc(r.period_end)}</td>"
                           f"<td>{_esc(r.form)}</td>"
                           f"<td><a href='{link}' target='_blank'>{_esc(acc)}</a></td>"
                           f"<td>{_esc(r.filed)}</td></tr>")
                st.markdown(f'<div class="tblwrap"><table class="tbl"><thead><tr><th>Fact</th>'
                            f'<th>Value</th><th>Period</th><th>Form</th>'
                            f'<th>Accession (source)</th><th>Filed</th></tr></thead>'
                            f'<tbody>{fb}</tbody></table></div>', unsafe_allow_html=True)
            else:
                st.markdown('<div class="empty">No facts stored for this company yet.</div>',
                            unsafe_allow_html=True)

# ─────────────────────────── QUEUE ───────────────────────────
elif nav == "Queue":
    st.markdown("""
    <div class="panel"><h3>Research queue</h3>
    <div class="empty"><b>Scores arrive in Phase 2 — nothing here is a recommendation.</b><br>
    The deterministic engines (quality · inflection · valuation · expectations · risk caps)
    are being wired now. Until then the queue stays honestly empty rather than inventing
    ideas.</div></div>""", unsafe_allow_html=True)
    st.write("")
    st.markdown('<div class="panel"><h3>The asymmetry test — worked example</h3>',
                unsafe_allow_html=True)
    scen = [("Bear", 25, -60, -15.0, "loss"), ("Base", 45, 40, 18.0, "info"),
            ("Bull", 25, 250, 62.5, "up"), ("Outlier", 5, 700, 35.0, "opt")]
    rows = ""
    for name, p, ret, contrib, tone in scen:
        w = min(100, abs(contrib) / 70 * 100)
        rows += (f'<div class="bar-row"><span class="f">{name} · {p}%</span>'
                 f'<span class="bar" style="width:{w}%;background:var(--{tone})"></span>'
                 f'<span class="v">{contrib:+.1f}</span></div>')
    st.markdown(rows + """
    <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:14px">
      <span class="pill up">EV +100.5%</span>
      <span class="pill up">AR 6.5 → priority investigation</span>
      <span class="pill warn">challenge every assumption above AR 4</span>
    </div>
    <p style="color:var(--muted);font-size:13px;margin-top:12px">
    AR = (P·bull upside + P·outlier upside) ÷ (P·permanent loss). Permanent loss is an
    explicit, justified assumption — never silently equated to a drawdown. If it is unknown,
    the company is UNRANKED, not flattered.</p></div>""", unsafe_allow_html=True)
    st.write("")
    st.markdown("""
    <div class="panel"><h3>Hard brakes — applied after any model speaks</h3>
    <div class="rule red">Going-concern warning → score capped at 50</div>
    <div class="rule red">Serious unresolved accounting issue → capped at 50</div>
    <div class="rule amber">Funding runway &lt; 12 months (or unknown) → capped at 55</div>
    <div class="rule amber">Repeated promotional behaviour + dilution → capped at 55</div>
    <div class="rule amber">Dependence on one unverified customer → capped at 60</div>
    <div class="rule">Evidence coverage &lt; 70% → NO RANK at all</div>
    <div class="rule">No clear thesis-invalidation condition → REJECT</div>
    </div>""", unsafe_allow_html=True)

# ─────────────────────────── JOURNAL (XSS-safe) ───────────────────────────
elif nav == "Journal":
    st.markdown('<div class="panel"><h3>Decision journal</h3>'
                '<span class="chip snap">PRIVATE · never sent to free-tier models</span>'
                '<p style="color:var(--muted);font-size:13px;margin:10px 0 0">Record every '
                'thesis <i>before</i> outcomes are known. This is the raw material of '
                'calibration. All entries render as escaped text — never as code.</p></div>',
                unsafe_allow_html=True)
    st.write("")
    J = journal_rows()
    editing = st.session_state.get("j_edit")
    with st.form("jform", clear_on_submit=True):
        f1, f2, f3 = st.columns([2.4, 1, 1.4])
        with f1:
            title = st.text_input("Thesis title",
                                  value=editing["title"] if editing else "",
                                  placeholder="e.g. Grid-equipment bottleneck, 2nd-order supplier")
        with f2:
            ticker = st.text_input("Ticker", value=editing["ticker"] if editing else "")
        with f3:
            stances = ["Thesis forming", "Watching", "Invalidated", "Rejected"]
            stance = st.selectbox("Stance", stances,
                                  index=stances.index(editing["stance"]) if editing else 0)
        body = st.text_area("Evidence & reasoning (cite sources)",
                            value=editing["body"] if editing else "", height=110)
        s1, s2 = st.columns([1, 1])
        with s1:
            submitted = st.form_submit_button("Save entry" if not editing else "Update entry")
        with s2:
            cancelled = st.form_submit_button("Cancel edit")
        if cancelled:
            st.session_state.pop("j_edit", None)
            st.rerun()
        if submitted:
            if not title.strip():
                st.toast("A thesis needs a title.", icon="⚠️")
            else:
                try:
                    if editing:
                        execute("UPDATE journal SET title=%s,ticker=%s,stance=%s,body=%s "
                                "WHERE id=%s",
                                (title.strip(), ticker.strip().upper(), stance, body,
                                 editing["id"]))
                        st.session_state.pop("j_edit", None)
                        st.toast("Entry updated ✓", icon="✏️")
                    else:
                        execute("INSERT INTO journal(title,ticker,stance,body) "
                                "VALUES(%s,%s,%s,%s)",
                                (title.strip(), ticker.strip().upper(), stance, body))
                        st.toast("Entry recorded ✓", icon="📓")
                    st.cache_data.clear()
                    st.rerun()
                except Exception as e:
                    st.toast(f"Save failed: {_esc(e)}", icon="⚠️")

    js = st.text_input("Search journal", key="j_search",
                       placeholder="filter by title / ticker…")
    if len(J):
        if js.strip():
            m = (J.title.str.contains(js, case=False, na=False) |
                 J.ticker.str.contains(js, case=False, na=False))
            J = J[m]
        tones = {"Thesis forming": "info", "Watching": "warn",
                 "Invalidated": "loss", "Rejected": "loss"}
        for r in J.itertuples():
            tone = tones.get(r.stance, "info")
            st.markdown(f'<div class="jcard"><h4>{_esc(r.title)} '
                        f'<span class="pill {tone}">{_esc(r.stance)}</span> '
                        f'<span class="pill">{_esc(r.ticker) if r.ticker else "—"}</span></h4>'
                        f'<div class="meta">{_esc(str(r.created)[:16])}</div>'
                        f'<p>{_esc(r.body) if r.body else ""}</p></div>',
                        unsafe_allow_html=True)
            e1, e2, _ = st.columns([1, 1, 3])
            with e1:
                if st.button("Edit", key=f"je{r.id}"):
                    st.session_state["j_edit"] = {"id": int(r.id), "title": r.title,
                                                  "ticker": r.ticker or "",
                                                  "stance": r.stance, "body": r.body or ""}
                    st.rerun()
            with e2:
                if st.button("Delete", key=f"jd{r.id}"):
                    try:
                        execute("DELETE FROM journal WHERE id=%s", (int(r.id),))
                        st.session_state["undo_j"] = {"title": r.title, "ticker": r.ticker,
                                                      "stance": r.stance, "body": r.body}
                        st.cache_data.clear()
                        st.toast("Deleted — Undo available", icon="🗑")
                        st.rerun()
                    except Exception as e:
                        st.toast(f"Delete failed: {_esc(e)}", icon="⚠️")
        if st.session_state.get("undo_j"):
            if st.button("↩️ Undo last delete"):
                u = st.session_state.pop("undo_j")
                try:
                    execute("INSERT INTO journal(title,ticker,stance,body) "
                            "VALUES(%s,%s,%s,%s)",
                            (u["title"], u["ticker"], u["stance"], u["body"]))
                    st.cache_data.clear()
                    st.toast("Restored ✓", icon="↩️")
                    st.rerun()
                except Exception as e:
                    st.toast(f"Undo failed: {_esc(e)}", icon="⚠️")
    else:
        st.markdown('<div class="empty"><b>No entries yet.</b> Write the first thesis above — '
                    'before the outcome is known.</div>', unsafe_allow_html=True)

# ─────────────────────────── CALIBRATION ───────────────────────────
elif nav == "Calibration":
    try:
        P = _run("SELECT p_success, outcome, selected FROM predictions")
    except Exception:
        P = pd.DataFrame()
    resolved = P[P.outcome.notna()] if len(P) and "outcome" in P.columns else pd.DataFrame()
    st.markdown('<div class="panel"><h3>Probability calibration</h3>', unsafe_allow_html=True)
    if len(resolved):
        brier = ((resolved.p_success - resolved.outcome) ** 2).mean()
        st.markdown(f'<div class="metric-grid"><div class="card up"><div class="lbl">'
                    f'Brier score</div><div class="num">{brier:.3f}</div>'
                    f'<div class="sub">lower = better calibrated</div></div>'
                    f'<div class="card info"><div class="lbl">Resolved cases</div>'
                    f'<div class="num">{len(resolved)}</div>'
                    f'<div class="sub">selected + rejected</div></div></div>',
                    unsafe_allow_html=True)
    else:
        st.markdown(f'<div class="empty"><b>N/A — no resolved outcomes yet, and that is '
                    f'honest.</b><br>{len(P)} predictions logged so far. Candidates assigned '
                    f'20% success should succeed ~20% of the time; we will only claim '
                    f'calibration once outcomes resolve. Every rejected company is logged '
                    f'too — no survivorship bias.</div>', unsafe_allow_html=True)
    st.markdown("""
    <p style="color:var(--muted);font-size:13px;margin-top:14px">
    Brier = mean( (predicted − outcome)² ). Reliability bins and a comparison against simple
    factor baselines appear here as the paper record matures (Phase 5).</p></div>""",
                unsafe_allow_html=True)

st.write("")
st.markdown('<p style="color:var(--muted);font-size:12px;text-align:center;padding:14px 0">'
            '◮ ASYM-X · built at $0 on Streamlit + GitHub + Neon + SEC EDGAR / FRED · '
            'evidence first, judgment human.<br>'
            'Access is controlled by Streamlit Cloud private-app viewer auth — keep this app '
            'private. GH_PAT must be a fine-grained token scoped to Actions (read &amp; write) '
            'on this repository only.</p>', unsafe_allow_html=True)
