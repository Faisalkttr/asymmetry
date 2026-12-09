import streamlit as st, psycopg, pandas as pd, requests

st.set_page_config(page_title="ASYM-X", layout="wide")
DSN = st.secrets["NEON_DSN"]

@st.cache_data(ttl=300)
def q(sql, params=None):
    with psycopg.connect(DSN) as c:
        return pd.read_sql(sql, c, params=params)

page = st.sidebar.radio("ASYM-X", ["Research Queue","Dossier","Data Health","Calibration","Journal"])
st.sidebar.caption("Research queue only. No automatic trading. Human judgment required.")

if st.sidebar.button("Run daily pipeline now"):
    r = requests.post(
        f"https://api.github.com/repos/{st.secrets['GH_REPO']}/actions/workflows/daily.yml/dispatches",
        headers={"Authorization": f"Bearer {st.secrets['GH_PAT']}",
                 "Accept": "application/vnd.github+json"},
        json={"ref": "main"}, timeout=30)
    st.sidebar.success("Dispatched." if r.status_code == 204 else f"Failed: {r.status_code}")

if page == "Research Queue":
    df = q("""SELECT s.cik, c.ticker, c.name, s.asof, s.raw, s.capped, s.ar, s.ev, s.band,
                     d.decision FROM scores s JOIN companies c USING (cik)
              LEFT JOIN decisions d ON d.cik=s.cik
              WHERE s.asof=(SELECT MAX(asof) FROM scores)
              ORDER BY s.capped DESC LIMIT 50""")
    st.title("Research queue — not trading signals")
    st.dataframe(df, use_container_width=True)

elif page == "Dossier":
    cik = st.text_input("CIK")
    row = q("SELECT dossier_md FROM decisions WHERE cik=%s ORDER BY decided_on DESC LIMIT 1", (cik,))
    if len(row): st.markdown(row.iloc[0,0])
    else: st.info("N/A — no dossier yet.")

elif page == "Data Health":
    comp = q("SELECT COUNT(*) n FROM companies").iloc[0]["n"]
    uni  = q("SELECT COUNT(*) n FROM companies WHERE active").iloc[0]["n"]
    fac  = q("SELECT COUNT(*) n FROM facts").iloc[0]["n"]
    fil  = q("SELECT COUNT(*) n FROM filings").iloc[0]["n"]
    c1,c2,c3,c4 = st.columns(4)
    c1.metric("Candidates", f"{comp:,}")
    c2.metric("Universe (target 500)", f"{uni:,}")
    c3.metric("Financial facts", f"{fac:,}")
    c4.metric("Filings stored", f"{fil:,}")
    st.caption("Universe fills over several daily runs (free price-feed speed limit). Reload if numbers look stale.")
    st.subheader("AI budget used")
    st.dataframe(q("SELECT day, provider, calls, tokens FROM llm_budget ORDER BY day DESC, provider"))
    st.subheader("Filings by type")
    st.dataframe(q("SELECT form, MAX(filed) AS latest, COUNT(*) AS count FROM filings GROUP BY form ORDER BY latest DESC, count DESC"))

elif page == "Calibration":
    p = q("SELECT p_success, outcome FROM predictions WHERE resolved")
    if len(p):
        st.metric("Brier score (lower=better)", f"{((p.p_success-p.outcome)**2).mean():.3f}")
    else:
        st.info("N/A — need resolved cases. Every candidate, selected or rejected, is being logged.")

elif page == "Journal":
    st.caption("Private. Never sent to free-tier LLMs.")
    st.info("Decision journal arrives with Phase 5 paper operation.")
