# ASYM-X · AI Asymmetric Opportunity Engine

A research pipeline that scans US stocks, detects change before consensus, tests the economics, and hands you a short list for human investigation.

**Research queue only. No automatic trading.**

## Status

Phase 1 (Foundation) — ingestion self-feeding, deterministic scores next.

## Stack

- **Data:** SEC EDGAR, FRED, Twelve Data, Tiingo
- **Storage:** Neon Postgres + pgvector, Cloudflare R2
- **Compute:** GitHub Actions, Streamlit Cloud
- **AI:** Gemini, Groq, OpenRouter (Phase 3)

## Secrets

### Streamlit Cloud
```toml
NEON_DSN = "postgresql://..."
GH_REPO = "username/repo"
GH_PAT = "github_pat_..."
```

### GitHub Actions
