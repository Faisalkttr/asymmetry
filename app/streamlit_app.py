import streamlit as st, psycopg, pandas as pd, requests, os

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
    if len(row): st.markdown(row.iloc[0,0])   # every factual line carries its source link
    else: st.info("N/A — no dossier yet.")
elif page == "Data Health":
    st.dataframe(q("SELECT day, provider, calls, tokens FROM llm_budget ORDER BY day DESC, provider"))
    st.dataframe(q("SELECT form, MAX(filed) AS latest, COUNT(*) FROM filings GROUP BY form"))
elif page == "Calibration":
    p = q("SELECT p_success, outcome FROM predictions WHERE resolved")
    if len(p):
        brier = ((p.p_success - p.outcome)**2).mean()
        st.metric("Brier score (lower=better)", f"{brier:.3f}")
        st.bar_chart(p.assign(bin=(p.p_success*10).round()/10)
                       .groupby("bin").agg(predicted=("p_success","mean"),
                                           realized=("outcome","mean")))
    else: st.info("N/A — need resolved cases. Every candidate, selected or rejected, is being logged.")
elif page == "Journal":
    st.caption("Private. Never sent to free-tier LLMs (their terms train on prompts).")
    # decision journal CRUD against Neon; position-sizing guardrail display: 1–3% per idea,
    # 10–20% asymmetric sleeve, predefined loss budget. Paper portfolio only.