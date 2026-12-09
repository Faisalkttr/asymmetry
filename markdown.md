# ASYM-X — Technical Design & Delivery Plan
**Review draft v1.0 · 9 Dec 2026 · Prepared for the client technical team**
**Decision log:** Client is a Qatar resident · strict $0 budget · no paid services for now.
**Status:** Phase 1 started. SEC ingestion path proven live; price source corrected after live testing.

---

## 1. Purpose & non-goals
ASYM-X is an evidence-first research engine that surfaces listed companies where market
expectations appear materially below a defensible outcome range, while balance sheet and
valuation limit permanent loss. **Output is a research queue, never a trading signal.**

Non-goals (enforced): price prediction; buy/sell recommendations; automated execution;
any material claim without a source; any upside case without an independent bear case.

## 2. Verified external constraints (checked 9 Dec 2026)
| Component | Verified free allowance | Source |
|---|---|---|
| Streamlit Community Cloud | 1 private app + unlimited public; ~12h idle sleep; ~1GB RAM class; US-only hosting; private repo via deploy key | [S1][S2][S3] |
| GitHub Actions (private repo) | 2,000 min/month; `schedule` may be delayed/dropped, default-branch only, public repos auto-disable after 60d inactivity; **cron unreliable on Free private repos** | [S4][S5] |
| External scheduler | cron-job.org free; triggers `workflow_dispatch` via REST | [S6][S7] |
| SEC EDGAR | No key; ≤10 req/s; **contact-email User-Agent required (403 otherwise)**; bulk quarterly datasets free | [S8][S9] |
| FRED / ALFRED | Free key; vintage via `realtime_start`/`realtime_end` | [S10] |
| Neon Postgres + pgvector | Free: 100 CU-h/project/mo, 1GB storage/project (20GB account), 5GB egress, scale-to-zero 5min | [S11] |
| Cloudflare R2 | 10 GB-month, 1M writes, 10M reads, zero egress | [S12] |
| Twelve Data (prices, primary) | Free: 8 credits/min, 800/day; internal use | [S13] |
| Tiingo (prices, cross-check) | Free: 50/h, 1,000/day, 500 unique symbols/mo | [S14] |
| FMP (supplement only) | Free: 250 calls/day, **5 quarters of statements**, 5y prices; estimates/transcripts paid | [S15] |
| Groq (extraction LLM) | Free `gpt-oss-120b`: 30 RPM / 1,000 RPD / **8K TPM** / 200K TPD | [S16] |
| Gemini (reasoning LLM) | Free tier exists; per-model limits shown in AI Studio, "not guaranteed"; **free tier trains on prompts**; EEA/UK user-facing requires paid | [S17][S18] |
| OpenRouter (fallback LLM) | `:free` models: 20 RPM / 50 RPD (1,000 RPD after one-time $10 credit — declined) | [S19] |
| LangGraph | MIT, free; Postgres checkpointer free library | [S20] |
| FINRA short interest | Free files, twice monthly | [S21] |
| ClinicalTrials.gov / Federal Register / USAspending | Free, no key | [S22][S23][S24] |
| openFDA | Free: 240/min, 1,000/day keyless; 120,000/day with free key | [S25] |
| USPTO Open Data Portal | Free key; PatentsView migrated 20 Mar 2026; identity verification required | [S26] |

**Regional note (Qatar):** Qatar is officially supported for Gemini API [S27], but recent
user reports describe access glitches after sign-in [S28]. Groq lists Qatar among its
countries [S29]. Mitigation: multi-provider router + deterministic degradation (§7).

## 3. Architecture
Thin UI, heavy compute in CI, state in Postgres, raw archive in object storage.
