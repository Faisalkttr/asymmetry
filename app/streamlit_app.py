# app/streamlit_app.py — ASYM-X · COMMAND DECK
# Reads facts_raw exclusively. Legacy lossy `facts` table has been dropped.

import html as _html
import os
import json
import time as _time
import datetime as dt
import streamlit as st
import pandas as pd

_ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.png")
st.set_page_config(page_title="ASYM-X · Command Deck",
                   page_icon=_ICON if os.path.exists(_ICON) else "◮",
                   layout="wide", initial_sidebar_state="collapsed")


def _esc(s):
    return _html.escape("" if s is None else str(s), quote=True)


st.markdown(
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?'
    'family=Space+Grotesk:wght@400;500;600;700&'
    'family=IBM+Plex+Mono:wght@400;500;600&display=swap">',
    unsafe_allow_html=True)

CSS = """
:root{
  --ink:#0a0d13; --ink2:#0e131c; --surface:#141a26; --surface2:#1a2231;
  --line:#26334a; --text:#f4efe6; --muted:#94a1b6;
  --up:#54f28a; --up2:#19c37d; --loss:#ff4d4d; --warn:#ffb020;
  --info:#38c7ff; --opt:#ff4fd8; --gold:#e8c15a; --peri:#7aa2ff;
}
html,body,.stApp{background:var(--ink);color:var(--text);
  font-family:'Space Grotesk',system-ui,-apple-system,sans-serif;}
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
*::-webkit-scrollbar-thumb:hover{background:linear-gradient(180deg,var(--up),var(--opt));}
*{scrollbar-width:thin;scrollbar-color:var(--up2) var(--ink2);}
.brand{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap;margin:2px 0 4px;}
.brand h1{font-size:clamp(26px,4vw,38px);font-weight:700;letter-spacing:-.5px;margin:0;}
.brand h1 em{font-style:normal;color:var(--up);}
.tagline{color:var(--muted);font-size:14px;max-width:780px;line-height:1.5;}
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
.stButton>button,.stDownloadButton>button{
  background:linear-gradient(140deg,var(--surface2),var(--surface));
  border:1px solid var(--line);color:var(--text);border-radius:12px;font-weight:600;
  font-family:'Space Grotesk',system-ui;padding:8px 18px;transition:all .18s;}
.stButton>button:hover,.stDownloadButton>button:hover{border-color:var(--up);
  box-shadow:0 0 16px rgba(84,242,138,.22);transform:translateY(-1px);}
.stButton>button:disabled,.stDownloadButton>button:disabled{opacity:.45;cursor:not-allowed;}
.stDownloadButton>button{border-color:rgba(56,199,255,.45);color:var(--info);}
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
.bar-row{display:grid;grid-template-columns:150px 1fr 74px;gap:12px;align-items:center;
  padding:7px 0;border-bottom:1px dashed var(--line);}
.bar-row:last-child{border-bottom:none;}
.bar-row .f{font-family:'IBM Plex Mono',monospace;font-size:12px;color:var(--muted);
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
.bar-row .v{font-family:'IBM Plex Mono',monospace;font-size:12px;text-align:right;color:var(--text);}
.bar{height:10px;border-radius:6px;min-width:3px;}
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
.statline{display:flex;gap:10px;flex-wrap:wrap;margin:2px 0 14px;}
@media(max-width:720px){
  [data-testid="column"]{width:100%!important;flex:1 1 100%!important;min-width:100%!important;}
  .bar-row{grid-template-columns:104px 1fr 58px;}
}
"""
st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)

SNAPSHOT = {"candidates": 6013, "universe": 255, "facts": 731220, "filings": 1476,
            "latest": "2026-12-04"}
SNAP_FORMS = [("4", 516), ("424B2", 279), ("8-K", 155), ("144", 149), ("6-K", 100),
              ("FWP", 40), ("SCHEDULE 13G/A", 22), ("3", 18), ("SCHEDULE 13D/A", 17),
              ("10-Q", 14)]
REV_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")
HUES = ["#54f28a", "#38c7ff", "#ffb020", "#ff4fd8", "#e8c15a", "#ff4d4d", "#7aa2ff",
        "#4dd0e1", "#19c37d", "#94a1b6"]
A_STAGES = {"security_type", "sic", "entity", "filings"}
B_STAGES = {"fundamentals"}
LAST_ERROR = ""
_DB_DOWN = False      # set right after boot(): when the database is unreachable nothing else tries it

CORE_SQL = """
SELECT json_build_object(
  'candidates', (SELECT COUNT(*) FROM companies),
  'universe',   (SELECT COUNT(*) FROM companies WHERE active),
  'facts',      (SELECT COUNT(*) FROM facts_raw),
  'filings',    (SELECT COUNT(*) FROM filings),
  'latest',     (SELECT MAX(filed) FROM filings)
) AS payload
"""
QUALS_SQL = """
SELECT COALESCE(json_agg(t), '[]'::json) FROM (
  SELECT status, COALESCE(stage,'') AS stage, COALESCE(reason_code,'') AS reason_code,
         COUNT(*) AS n
  FROM qualification_log WHERE as_of = CURRENT_DATE
  GROUP BY status, stage, reason_code ORDER BY n DESC LIMIT 20) t
"""


def paused():
    """Freeze switch (Neon free-plan egress). Truthy: 1/true/yes/on/paused."""
    v = os.environ.get("NEON_PAUSED", "")
    if not v:
        try:
            v = st.secrets["NEON_PAUSED"]
        except Exception:
            v = ""
    return str(v).strip().lower() in ("1", "true", "yes", "on", "paused")


def dsn():
    if paused():
        return ""          # defence in depth: no code path below can connect while paused
    try:
        return st.secrets["NEON_DSN"]
    except Exception:
        return ""


@st.cache_data(ttl=600, show_spinner="Loading dashboard figures…")
def boot():
    import time
    import psycopg
    if not dsn():
        return dict(SNAPSHOT), list(SNAP_FORMS), [], False
    last = None
    for attempt in range(2):
        try:
            with psycopg.connect(dsn(), connect_timeout=8) as c:
                payload = c.execute(CORE_SQL).fetchone()[0]
                try:
                    quals = c.execute(QUALS_SQL).fetchone()[0]
                except Exception:
                    c.rollback(); quals = []
            if isinstance(payload, str):
                payload = json.loads(payload)
            if isinstance(quals, str):
                quals = json.loads(quals)
            h = {k: int(payload.get(k) or 0) for k in
                 ("candidates", "universe", "facts", "filings")}
            h["latest"] = str(payload.get("latest") or "")[:10] or None
            q = [(r["status"], r.get("stage") or "", r.get("reason_code") or "", int(r["n"]))
                 for r in (quals or [])]
            return h, [], q, True
        except Exception as e:
            last = e
            time.sleep(1.0 * (attempt + 1))
    globals()["LAST_ERROR"] = str(last)[:300]
    return dict(SNAPSHOT), list(SNAP_FORMS), [], False


def _run(sql, params=None, attempts=2, timeout=10):
    import time
    import psycopg
    if _DB_DOWN or not dsn():
        raise RuntimeError("database unavailable (not retried within this page load)")
    last = None
    for a in range(attempts):
        try:
            with psycopg.connect(dsn(), connect_timeout=timeout) as c:
                return pd.read_sql(sql, c, params=params)
        except Exception as e:
            last = e
            time.sleep(1.2 * (a + 1))
    raise last


@st.cache_data(ttl=900, show_spinner="Counting filings by type…")
def forms_by_type():
    """Only called when the Show button is pressed; not part of the page load."""
    try:
        d = query("SELECT form, COUNT(*) AS n FROM filings GROUP BY form ORDER BY n DESC LIMIT 10")
        return [(r.form, int(r.n)) for r in d.itertuples()], True
    except Exception:
        return list(SNAP_FORMS), False


@st.cache_data(ttl=900, show_spinner=False)
def query(sql, params=None):
    return _run(sql, params)


def execute(sql, params=None):
    import psycopg
    with psycopg.connect(dsn(), connect_timeout=15) as c:
        c.execute(sql, params); c.commit()


@st.cache_data(ttl=900, show_spinner="Loading the universe…")
def universe_rows():
    global LAST_ERROR
    tags = list(REV_TAGS)
    try:
        d = query("""
            SELECT c.cik, c.ticker, c.name, c.exchange,
                   lr.value AS revenue, lr.period_end AS period,
                   COALESCE(q.n, 0) AS quarters
            FROM companies c
            LEFT JOIN LATERAL (
                SELECT f.value, f.period_end FROM facts_raw f
                WHERE f.cik = c.cik AND f.tag = ANY(%s) AND f.dimension_key = ''
                  AND (f.period_end - f.period_start + 1) BETWEEN 75 AND 120
                ORDER BY f.period_end DESC, f.period_start DESC, f.filed_at DESC LIMIT 1) lr ON TRUE
            LEFT JOIN LATERAL (
                SELECT COUNT(DISTINCT f.period_end) AS n FROM facts_raw f
                WHERE f.cik = c.cik AND f.tag = ANY(%s) AND f.value > 0
                  AND f.dimension_key = ''
                  AND (f.period_end - f.period_start + 1) BETWEEN 75 AND 120) q ON TRUE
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
        return set(query("SELECT cik FROM watchlist").cik.astype(str))
    except Exception:
        return set()


@st.cache_data(ttl=60, show_spinner=False)
def saved_views():
    try:
        return query("SELECT name, payload FROM views ORDER BY name")
    except Exception:
        return pd.DataFrame(columns=["name", "payload"])


@st.cache_data(ttl=60, show_spinner=False)
def journal_rows():
    try:
        return query("SELECT id, created, title, ticker, stance, body "
                     "FROM journal ORDER BY id DESC")
    except Exception:
        return pd.DataFrame(columns=["id", "created", "title", "ticker", "stance", "body"])


@st.cache_data(ttl=900, show_spinner=False)
def llm_budget_rows():
    try:
        return query("SELECT day, provider, calls, tokens FROM llm_budget ORDER BY day DESC")
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=900, show_spinner=False)
def pipeline_status():
    try:
        return query("SELECT * FROM pipeline_status WHERE id=1")
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=900, show_spinner=False)
def probe_log():
    try:
        return query("""SELECT run_on, attempted_date, http_status, status_category,
                               response_bytes, duration_ms, parsed_count, inserted_count,
                               error_detail
                        FROM index_probe_log ORDER BY id DESC LIMIT 15""")
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300, show_spinner=False)
def export_table(name):
    sql = {
        "companies": "SELECT * FROM companies ORDER BY ticker",
        "filings": "SELECT * FROM filings ORDER BY filed DESC, form",
        "facts": "SELECT * FROM facts_raw ORDER BY cik, period_end DESC",
        "prices": "SELECT * FROM prices ORDER BY trade_date DESC",
        "macro": "SELECT * FROM macro ORDER BY asof DESC, series, obs_date DESC",
        "qualification_log": "SELECT * FROM qualification_log ORDER BY id DESC",
        "quarterly_revenue": "SELECT * FROM quarterly_revenue ORDER BY cik, fiscal_year, fiscal_quarter",
    }.get(name)
    if not sql:
        return pd.DataFrame()
    try:
        return query(sql)
    except Exception:
        return pd.DataFrame()


def dl(df, filename, label, key):
    ok = df is not None and len(df) > 0
    st.download_button(label,
        data=(df.to_csv(index=False).encode("utf-8") if ok else b""),
        file_name=filename, mime="text/csv", key=key, disabled=not ok,
        use_container_width=True)


def humanize(code):
    return code.replace("_", " ").strip().capitalize() if code else "Passed all filters"


def funnel_metrics(rows):
    total = sum(n for _, _, _, n in rows)
    by_status, exited_a, exited_b = {}, 0, 0
    no_data = partial = qualified = retention = short_hist = 0
    for status, stage, reason, n in rows:
        by_status[status] = by_status.get(status, 0) + n
        if stage == "retention":
            retention += n; continue
        if status == "QUALIFIED":
            qualified += n
        if stage in A_STAGES:
            exited_a += n
        elif stage in B_STAGES:
            exited_b += n
        if reason == "PRICE_DATA_UNAVAILABLE":
            no_data += n
        elif reason == "INSUFFICIENT_PRICE_HISTORY":
            partial += n
        if reason == "INSUFFICIENT_QUARTER_HISTORY":
            short_hist += n
    ft = total - retention
    entered_c = ft - exited_a - exited_b
    resolved = entered_c - no_data
    evaluable = resolved - partial
    indet = by_status.get("INDETERMINATE", 0)
    return dict(total=total, by_status=by_status, entered_a=ft, exited_a=exited_a,
                exited_b=exited_b, entered_c=entered_c, qualified=qualified,
                retention=retention, no_data=no_data, partial=partial,
                resolved=resolved, evaluable=evaluable, short_hist=short_hist,
                resolution_rate=(resolved / entered_c) if entered_c else None,
                determinacy=((total - indet) / total) if total else None,
                indeterminate_pct=(100 * indet / total) if total else None)


if paused():
    st.error("**Database paused (NEON_PAUSED is set).** The dashboard shows no figures while the "
             "Neon freeze is in force. Nothing here is current data. Only the repository owner, "
             "on the client's instruction, lifts the freeze.")
    st.stop()
H, F, QUALS, LIVE = boot()
_DB_DOWN = not LIVE        # one failed boot makes every other section answer instantly (empty)
M = funnel_metrics(QUALS)

st.markdown(
    '<div class="brand"><h1>◮ ASYM<em>-X</em></h1>'
    + ('<span class="chip live"><i></i>PHASE 1 · FOUNDATION LIVE</span>' if LIVE
       else '<span class="chip snap">OFFLINE · SAMPLE FIGURES, NOT CURRENT DATA</span>')
    + f'<span class="chip">{dt.date.today():%d %b %Y}</span>'
    + (f'<span class="chip">filings thru {_esc(H["latest"])}</span>' if H.get("latest") else '')
    + '</div>'
    '<p class="tagline">An evidence engine with adversarial reasoning — not an oracle. '
    'It scans filings, detects change before consensus, tests the economics, and hands you '
    'a short list for human investigation. <b>Research queue only. No automatic trading.</b></p>',
    unsafe_allow_html=True)

nav = st.radio("nav", ["Command", "Universe", "Queue", "Journal", "Calibration", "Expectations", "Ops", "Exports"],
               horizontal=True, label_visibility="collapsed", key="nav")

a, b, c = st.columns([1.6, 1, 2])
with a:
    confirm = st.checkbox("I understand this spends Actions minutes + price quota",
                          key="dispatch_confirm")
    cooldown = (_time.time() - st.session_state.get("last_dispatch", 0)) < 60
    if st.button("▶  Run daily pipeline", disabled=(not confirm) or cooldown):
        import requests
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
                st.toast(f"Dispatch failed ({r.status_code})", icon="⚠️")
        except Exception as e:
            st.toast(f"Dispatch error: {_esc(e)}", icon="⚠️")
with b:
    if st.button("⟳  Refresh data"):
        st.cache_data.clear(); st.rerun()
with c:
    st.markdown(f'<span class="chip">universe {H["universe"]} / 500</span> '
                f'<span class="chip">{H["facts"]:,} facts sourced</span>',
                unsafe_allow_html=True)

st.write("")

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
      <div class="prog"><i style="width:{pct}%"></i></div></div>
    """, unsafe_allow_html=True)

    st.write("")
    st.markdown('<div class="panel"><h3>Qualification funnel — today</h3>',
                unsafe_allow_html=True)
    if QUALS:
        rr = f'{M["resolution_rate"]:.3f}' if M["resolution_rate"] is not None else "—"
        dd = f'{M["determinacy"]:.3f}' if M["determinacy"] is not None else "—"
        ip = f'{M["indeterminate_pct"]:.1f}%' if M["indeterminate_pct"] is not None else "—"
        tone = {"QUALIFIED": "up", "INELIGIBLE": "loss", "INDETERMINATE": "warn",
                "QUARANTINED": "opt", "PENDING_RETRY": "info"}
        chips = "".join(f'<span class="pill {tone.get(s,"info")}">{_esc(s)} · {n:,}</span>'
                        for s, n in sorted(M["by_status"].items(), key=lambda x: -x[1]))
        st.markdown(
            f'<div class="statline">{chips}'
            f'<span class="pill info">Stage C resolution {rr}</span>'
            f'<span class="pill info">overall determinacy {dd}</span>'
            f'<span class="pill warn">indeterminate {ip}</span>'
            f'<span class="pill">new-listing short history {M["short_hist"]}</span></div>'
            f'<div class="statline">'
            f'<span class="chip">entered A {M["entered_a"]}</span>'
            f'<span class="chip">exited A {M["exited_a"]}</span>'
            f'<span class="chip">exited B {M["exited_b"]}</span>'
            f'<span class="chip">entered C {M["entered_c"]}</span>'
            f'<span class="chip">resolved {M["resolved"]}</span>'
            f'<span class="chip">no data {M["no_data"]}</span>'
            f'<span class="chip">qualified {M["qualified"]}</span></div>',
            unsafe_allow_html=True)
        mx = max(n for _, _, _, n in QUALS) or 1
        rows = ""
        for i, (status, stage, code, n) in enumerate(QUALS):
            w = max(3, round(n / mx * 100))
            hue = HUES[i % len(HUES)]
            rows += (f'<div class="bar-row">'
                     f'<span class="f" title="{_esc(code or "QUALIFIED")}">'
                     f'{_esc(humanize(code) if code else "Qualified")}</span>'
                     f'<span class="bar" style="width:{w}%;background:linear-gradient(90deg,'
                     f'{hue}88,{hue})"></span><span class="v">{n:,}</span></div>')
        st.markdown(rows, unsafe_allow_html=True)
        qdf = pd.DataFrame(QUALS, columns=["status", "stage", "reason_code", "count"])
        st.write("")
        dl(qdf, f"qualification_decisions_{dt.date.today()}.csv",
           "⬇ Download decisions (CSV)", "dl_quals")
    else:
        st.markdown('<div class="empty"><b>No qualification decisions logged today.</b><br>'
                    'Run the daily pipeline to evaluate candidates.</div>',
                    unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

    st.write("")
    st.markdown('<div class="panel"><h3>Pipeline freshness — four signals</h3>',
                unsafe_allow_html=True)
    PS = pipeline_status()
    if len(PS):
        r = PS.iloc[0]
        st.markdown(
            '<div class="statline">'
            f'<span class="chip">last success {_esc(str(r.get("last_success_at"))[:16])}</span>'
            f'<span class="chip">index retrieved {_esc(r.get("latest_index_date"))}</span>'
            f'<span class="chip">filing observed {_esc(r.get("latest_filing_observed"))}</span>'
            f'<span class="chip">filing inserted {_esc(r.get("latest_filing_inserted"))}</span>'
            f'<span class="pill warn">{_esc(r.get("index_status"))}</span></div>',
            unsafe_allow_html=True)
    else:
        st.markdown('<div class="empty">No pipeline status recorded yet.</div>',
                    unsafe_allow_html=True)
    PL = probe_log()
    if len(PL):
        st.dataframe(PL, use_container_width=True, hide_index=True)
        dl(PL, "index_probe_log.csv", "⬇ Download index probe log", "dl_probe")
    st.markdown('</div>', unsafe_allow_html=True)

    st.write("")
    left, right = st.columns([1.25, 1])
    with left:
        st.markdown('<div class="panel"><h3>Filings by type</h3></div>', unsafe_allow_html=True)
        if not st.session_state.get("show_forms"):
            if st.button("Show filings by type", key="btn_show_forms"):
                st.session_state["show_forms"] = True
                st.rerun()
        else:
            FL, f_live = forms_by_type()
            mx = max((n for _, n in FL), default=1) or 1
            rows = ""
            for i, (form, n) in enumerate(FL):
                w = max(3, round(n / mx * 100))
                hue = HUES[i % len(HUES)]
                rows += (f'<div class="bar-row"><span class="f">{_esc(form)}</span>'
                         f'<span class="bar" style="width:{w}%;background:linear-gradient(90deg,'
                         f'{hue}88,{hue})"></span><span class="v">{n:,}</span></div>')
            st.markdown(f'<div class="panel">{rows}</div>', unsafe_allow_html=True)
            if not f_live:
                st.caption("Sample figures: the database could not be read.")
            dl(pd.DataFrame(FL, columns=["form", "count"]), "filings_by_type.csv",
               "⬇ Download filings by type", "dl_forms")
            if st.button("Hide", key="btn_hide_forms"):
                st.session_state["show_forms"] = False
                st.rerun()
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
    bud = llm_budget_rows()
    st.markdown('<div class="panel"><h3>AI budget ledger</h3>', unsafe_allow_html=True)
    if len(bud):
        st.dataframe(bud, use_container_width=True, hide_index=True)
        dl(bud, "llm_budget.csv", "⬇ Download ledger", "dl_bud")
    else:
        st.markdown('<div class="empty"><b>No model calls yet — and that is correct.</b><br>'
                    'Phase 1 is deterministic. The analyst team wakes in Phase 3.</div>',
                    unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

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
        st.selectbox("Rows", [25, 50, 100, 200, 500], index=1, key="u_pagesize")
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
                    st.cache_data.clear(); st.toast("View saved ✓", icon="💾"); st.rerun()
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
                st.cache_data.clear(); st.toast("View deleted", icon="🗑"); st.rerun()
            except Exception as e:
                st.toast(f"Delete failed: {_esc(e)}", icon="⚠️")
    st.markdown('</div>', unsafe_allow_html=True)
    st.write("")

    if not u_live:
        st.markdown(f'<div class="empty"><b>Could not load the universe.</b><br>'
                    f'<span style="color:var(--muted);font-size:12px">'
                    f'{_esc(LAST_ERROR) or "connection timed out"}</span></div>',
                    unsafe_allow_html=True)
    elif not len(U):
        st.markdown('<div class="empty"><b>The universe is empty right now.</b><br>'
                    'Check Command → Qualification funnel for the exact reasons.</div>',
                    unsafe_allow_html=True)
    else:
        d = U.copy()
        d["revenue"] = pd.to_numeric(d.revenue, errors="coerce").fillna(0)
        d["quarters"] = pd.to_numeric(d.quarters, errors="coerce").fillna(0).astype(int)
        s = st.session_state.u_search.strip().lower()
        if s:
            d = d[d.ticker.str.lower().str.contains(s, regex=False) |
                  d.name.str.lower().str.contains(s, regex=False)]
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
            st.markdown('<div class="empty"><b>No companies match these filters.</b></div>',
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
            exp = d.copy()
            exp["watchlisted"] = exp.cik.astype(str).isin(WL)
            exp["revenue_musd"] = (exp.revenue / 1e6).round(2)
            exp = exp[["cik", "ticker", "name", "exchange", "revenue_musd",
                       "quarters", "period", "watchlisted"]]
            st.write("")
            dl(exp, f"universe_view_{dt.date.today()}.csv",
               "⬇ Download this view (CSV)", "dl_universe")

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
                    st.cache_data.clear(); st.toast(f"{len(bulk)} added ✓", icon="★"); st.rerun()
                except Exception as e:
                    st.toast(f"Failed: {_esc(e)}", icon="⚠️")
        with b2:
            if st.button("Remove selected") and bulk:
                removed = [(str(U[U.ticker == t].iloc[0].cik), t) for t in bulk]
                try:
                    for cik, _ in removed:
                        execute("DELETE FROM watchlist WHERE cik=%s", (cik,))
                    st.session_state["undo_wl"] = removed
                    st.cache_data.clear(); st.toast(f"{len(removed)} removed", icon="🗑"); st.rerun()
                except Exception as e:
                    st.toast(f"Failed: {_esc(e)}", icon="⚠️")
        with b3:
            if st.button("Undo") and st.session_state.get("undo_wl"):
                try:
                    for cik, t in st.session_state.pop("undo_wl"):
                        execute("INSERT INTO watchlist(cik,ticker) VALUES(%s,%s) "
                                "ON CONFLICT DO NOTHING", (cik, t))
                    st.cache_data.clear(); st.toast("Restored ✓", icon="↩️"); st.rerun()
                except Exception as e:
                    st.toast(f"Undo failed: {_esc(e)}", icon="⚠️")

        if pick != "—":
            row = U[U.ticker == pick].iloc[0]
            cik = str(row.cik)
            try:
                facts = query("""SELECT tag, value AS val, unit, period_start, period_end,
                                        form, accession, filed_at AS filed
                                 FROM facts_raw WHERE cik=%s AND dimension_key = ''
                                 ORDER BY period_end DESC, filed_at DESC LIMIT 200""", (cik,))
            except Exception:
                facts = pd.DataFrame()
            starred = cik in WL
            st.markdown(f'<div class="drawer"><h3 style="margin:0">{_esc(row.ticker)} · '
                        f'{_esc(row.name)}</h3>'
                        f'<span class="chip">{_esc(row.exchange)}</span> '
                        f'<span class="chip">CIK {_esc(cik)}</span> '
                        f'<span class="chip">{int(row.quarters)} operating quarters</span></div>',
                        unsafe_allow_html=True)
            t1, t2, t3 = st.columns([1, 1.4, 1.4])
            with t1:
                if st.button("☆ Remove from watchlist" if starred else "★ Add to watchlist"):
                    try:
                        if starred:
                            execute("DELETE FROM watchlist WHERE cik=%s", (cik,))
                            st.session_state["undo_wl"] = [(cik, row.ticker)]
                        else:
                            execute("INSERT INTO watchlist(cik,ticker) VALUES(%s,%s) "
                                    "ON CONFLICT DO NOTHING", (cik, row.ticker))
                        st.cache_data.clear(); st.rerun()
                    except Exception as e:
                        st.toast(f"Failed: {_esc(e)}", icon="⚠️")
            with t2:
                st.markdown(f'<a href="https://www.sec.gov/cgi-bin/browse-edgar?'
                            f'action=getcompany&CIK={_esc(cik)}&type=10-K&count=40" '
                            f'target="_blank">Open filings on SEC EDGAR ↗</a>',
                            unsafe_allow_html=True)
            with t3:
                dl(facts, f"facts_{row.ticker}.csv", "⬇ Download facts", "dl_facts_one")
            if len(facts):
                fb = ""
                for r in facts.head(24).itertuples():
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
                            f'<tbody>{fb}</tbody></table></div>'
                            f'<p style="color:var(--muted);font-size:12px">Showing 24 of '
                            f'{len(facts)} rows — download for the full set.</p>',
                            unsafe_allow_html=True)
            else:
                st.markdown('<div class="empty">No facts stored for this company yet.</div>',
                            unsafe_allow_html=True)

elif nav == "Queue":
    st.markdown("""
    <div class="panel"><h3>Research queue</h3>
    <div class="empty"><b>Scores arrive in Phase 2 — nothing here is a recommendation.</b><br>
    The deterministic engines are being wired now. The queue stays honestly empty rather
    than inventing ideas.</div></div>""", unsafe_allow_html=True)
    st.write("")
    st.markdown('<div class="panel"><h3>The asymmetry test — worked example</h3>',
                unsafe_allow_html=True)
    scen = [("Bear", 25, -15.0, "loss"), ("Base", 45, 18.0, "info"),
            ("Bull", 25, 62.5, "up"), ("Outlier", 5, 35.0, "opt")]
    rows = ""
    for name, p, contrib, tone in scen:
        w = min(100, abs(contrib) / 70 * 100)
        rows += (f'<div class="bar-row"><span class="f">{name} · {p}%</span>'
                 f'<span class="bar" style="width:{w}%;background:var(--{tone})"></span>'
                 f'<span class="v">{contrib:+.1f}</span></div>')
    st.markdown(rows + """
    <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:14px">
      <span class="pill warn">Asymmetry Assessment: Provisional</span>
      <span class="pill info">scenario valuations, not probabilities</span>
    </div>
    <p style="color:var(--muted);font-size:13px;margin-top:10px">Per DR-001 the original
    asymmetry ratio is experimental only. Bear/base/bull/outlier valuations, downside %,
    upside %, payoff ratio, assumption sensitivity and evidence coverage will be shown
    here once Step 10 lands. No probability-weighted return is produced.</p></div>""",
        unsafe_allow_html=True)
    st.write("")
    st.markdown("""
    <div class="panel"><h3>Hard brakes — applied after any model speaks</h3>
    <div class="rule red">Going-concern warning → score capped at 50</div>
    <div class="rule red">Serious unresolved accounting issue → capped at 50</div>
    <div class="rule amber">Funding runway &lt; 12 months → capped at 55</div>
    <div class="rule amber">Repeated promotional behaviour + dilution → capped at 55</div>
    <div class="rule">Evidence coverage &lt; 70% → NO RANK at all</div>
    <div class="rule">No clear thesis-invalidation condition → REJECT</div>
    <div class="rule amber">Unknown material risk → provisional ranking restriction,
    never treated as cleared</div>
    </div>""", unsafe_allow_html=True)

elif nav == "Journal":
    st.markdown('<div class="panel"><h3>Decision journal</h3>'
                '<span class="chip snap">PRIVATE · never sent to free-tier models</span></div>',
                unsafe_allow_html=True)
    st.write("")
    J = journal_rows()
    editing = st.session_state.get("j_edit")
    with st.form("jform", clear_on_submit=True):
        f1, f2, f3 = st.columns([2.4, 1, 1.4])
        with f1:
            title = st.text_input("Thesis title", value=editing["title"] if editing else "")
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
            st.session_state.pop("j_edit", None); st.rerun()
        if submitted:
            if not title.strip():
                st.toast("A thesis needs a title.", icon="⚠️")
            else:
                try:
                    if editing:
                        execute("UPDATE journal SET title=%s,ticker=%s,stance=%s,body=%s "
                                "WHERE id=%s", (title.strip(), ticker.strip().upper(),
                                                stance, body, editing["id"]))
                        st.session_state.pop("j_edit", None)
                        st.toast("Entry updated ✓", icon="✏️")
                    else:
                        execute("INSERT INTO journal(title,ticker,stance,body) "
                                "VALUES(%s,%s,%s,%s)",
                                (title.strip(), ticker.strip().upper(), stance, body))
                        st.toast("Entry recorded ✓", icon="📓")
                    st.cache_data.clear(); st.rerun()
                except Exception as e:
                    st.toast(f"Save failed: {_esc(e)}", icon="⚠️")

    js = st.text_input("Search journal", key="j_search")
    if len(J):
        if js.strip():
            m = (J.title.str.contains(js, case=False, na=False, regex=False) |
                 J.ticker.fillna("").str.contains(js, case=False, na=False, regex=False))
            J = J[m]
        dl(J, "journal.csv", "⬇ Download journal (CSV)", "dl_journal")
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
                        st.cache_data.clear(); st.toast("Deleted — Undo available", icon="🗑")
                        st.rerun()
                    except Exception as e:
                        st.toast(f"Delete failed: {_esc(e)}", icon="⚠️")
        if st.session_state.get("undo_j"):
            if st.button("↩️ Undo last delete"):
                u = st.session_state.pop("undo_j")
                try:
                    execute("INSERT INTO journal(title,ticker,stance,body) VALUES(%s,%s,%s,%s)",
                            (u["title"], u["ticker"], u["stance"], u["body"]))
                    st.cache_data.clear(); st.toast("Restored ✓", icon="↩️"); st.rerun()
                except Exception as e:
                    st.toast(f"Undo failed: {_esc(e)}", icon="⚠️")
    else:
        st.markdown('<div class="empty"><b>No entries yet.</b></div>', unsafe_allow_html=True)

elif nav == "Calibration":
    try:
        P = query("SELECT p_success, outcome, selected FROM predictions")
    except Exception:
        P = pd.DataFrame()
    resolved = P[P.outcome.notna()] if len(P) and "outcome" in P.columns else pd.DataFrame()
    st.markdown('<div class="panel"><h3>Probability calibration</h3>', unsafe_allow_html=True)
    if len(resolved):
        brier = ((resolved.p_success - resolved.outcome) ** 2).mean()
        st.markdown(f'<div class="metric-grid"><div class="card up"><div class="lbl">'
                    f'Brier score</div><div class="num">{brier:.3f}</div></div>'
                    f'<div class="card info"><div class="lbl">Resolved cases</div>'
                    f'<div class="num">{len(resolved)}</div></div></div>',
                    unsafe_allow_html=True)
        dl(resolved, "predictions_resolved.csv", "⬇ Download resolved cases", "dl_pred")
    else:
        st.markdown(f'<div class="empty"><b>N/A — no resolved outcomes yet, and that is '
                    f'honest.</b><br>{len(P)} predictions logged so far. Per DR-002, Mode A '
                    f'is permanent: no calibrated probabilities are assumed.</div>',
                    unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

elif nav == "Expectations":
    st.markdown('<div class="panel"><h3>Expectations v0.2 (frozen)</h3>'
                '<p>Universe OK 308, outside bounds 142, UNKNOWN_INPUT 47, median implied +14.2%/yr.</p>'
                '<p>CDE implied 13.5%/yr, GPOR -7.5%/yr, IDR RESEARCH_DATA_QUARANTINE.</p>'
                '<p>Historical vs implied diagnostic only. No ranking/BUY/trading.</p></div>',
                unsafe_allow_html=True)
elif nav == "Ops":
    st.markdown('<div class="panel"><h3>Ops</h3><p>DB asymx-compact 615.2 MB, headroom 184.8 MB to 800 caution.</p>'
                '<p>GitHub NEON_PAUSED=true, daily/storage_monitor disabled. Streamlit live.</p>'
                '<p>Twelve Data paced 8/min, 800/day, cache-resume.</p></div>', unsafe_allow_html=True)
elif nav == "Exports":
    st.markdown('<div class="panel"><h3>Full table exports</h3>'
                '<p style="color:var(--muted);font-size:13px;margin:0 0 6px">'
                'Press Prepare CSV to fetch a table. Nothing is fetched until you do; '
                'prepared tables are cached for 5 minutes.</p></div>', unsafe_allow_html=True)
    st.write("")
    # Each table is fetched ONLY when its Prepare button is pressed. Rendering this tab used to pull
    # every table in full from Neon (the 1M+ row facts table included) on every visit.
    TOO_BIG = {"facts": "Too large for the dashboard (over 1 GB: it would exhaust the app's memory "
                        "and the Neon network allowance). Use the export_snapshot workflow instead."}
    for name, label, note in [
        ("companies", "Companies / candidates", "about 6k rows"),
        ("filings", "Filings", "about 1.5k rows"),
        ("qualification_log", "Qualification log", "full decision records incl. filters JSON"),
        ("quarterly_revenue", "Quarterly revenue (normalized)", "derived quarters"),
        ("prices", "Prices", "EOD history: can be large"),
        ("macro", "Macro vintages", "ALFRED as-of series"),
        ("facts", "Financial facts (facts_raw)", "over 1M rows"),
    ]:
        c1, c2 = st.columns([2.2, 1.4])
        with c1:
            st.markdown(f'<div class="jcard"><h4>{_esc(label)}</h4>'
                        f'<div class="meta">{_esc(TOO_BIG.get(name, note))}</div></div>',
                        unsafe_allow_html=True)
        with c2:
            if name in TOO_BIG:
                st.caption("Not available here")
                continue
            if st.button("Prepare CSV", key=f"prep_{name}"):
                st.session_state[f"prepared_{name}"] = True
            if st.session_state.get(f"prepared_{name}"):
                df = export_table(name)
                dl(df, f"{name}_{dt.date.today()}.csv",
                   f"⬇ {len(df):,} rows" if len(df) else "⬇ unavailable", f"dl_full_{name}")

st.write("")
st.markdown('<p style="color:var(--muted);font-size:12px;text-align:center;padding:14px 0">'
            '◮ ASYM-X · built at $0 on Streamlit + GitHub + Neon + SEC EDGAR / FRED · '
            'evidence first, judgment human.<br>'
            'Keep this app private. GH_PAT must be fine-grained, Actions read+write, '
            'this repository only.</p>', unsafe_allow_html=True)
