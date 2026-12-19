import os, json, time, datetime as dt, requests, psycopg
from psycopg.rows import tuple_row
from asymx import egress_guard

PROVIDERS = [  # order = preference; models are CONFIG, verified against your dashboards at setup
    ("gemini", "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
     os.environ.get("GEMINI_MODEL", "")),            # set to the free-tier model AI Studio shows you
    ("groq",   "https://api.groq.com/openai/v1/chat/completions", "openai/gpt-oss-120b"),
    ("openrouter", "https://openrouter.ai/api/v1/chat/completions",
     os.environ.get("OR_FREE_MODEL", "")),           # a ':free' model id
]
DAILY_CALL_CAP = {"gemini": 40, "groq": 60, "openrouter": 45}   # conservative vs verified quotas
MAX_INPUT_TOKENS = {"gemini": 60_000, "groq": 5_500, "openrouter": 20_000}  # Groq free = 8K TPM

class LLMUnavailable(Exception): ...

class Router:
    def __init__(self, dsn): self.dsn = dsn
    def _budget(self, provider):
        with egress_guard.connect(self.dsn, row_factory=tuple_row) as c:
            c.execute("INSERT INTO llm_budget(day,provider) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                      (dt.date.today(), provider))
            n = c.execute("SELECT calls FROM llm_budget WHERE day=%s AND provider=%s",
                          (dt.date.today(), provider)).fetchone()[0]
            return n < DAILY_CALL_CAP[provider]
    def _spend(self, provider, tokens):
        with egress_guard.connect(self.dsn, row_factory=tuple_row) as c:
            c.execute("UPDATE llm_budget SET calls=calls+1, tokens=tokens+%s WHERE day=%s AND provider=%s",
                      (tokens, dt.date.today(), provider))
    def json_call(self, system: str, user: str, schema_cls, est_tokens: int):
        """Public-source content ONLY (free tiers train on prompts). Returns validated Pydantic or raises."""
        for name, url, model in PROVIDERS:
            if not model or est_tokens > MAX_INPUT_TOKENS[name] or not self._budget(name):
                continue
            key = os.environ.get(f"{name.upper()}_API_KEY", "")
            if not key: continue
            for attempt in range(3):
                try:
                    if name == "gemini":
                        r = requests.post(url.format(model=model),
                            headers={"x-goog-api-key": key}, timeout=120,
                            json={"system_instruction":{"parts":[{"text":system}]},
                                  "contents":[{"role":"user","parts":[{"text":user}]}],
                                  "generationConfig":{"response_mime_type":"application/json",
                                                      "temperature":0.2}})
                        r.raise_for_status()
                        txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    else:
                        hdr = {"Authorization": f"Bearer {key}"}
                        r = requests.post(url, headers=hdr, timeout=120,
                            json={"model":model,"temperature":0.2,
                                  "response_format":{"type":"json_object"},
                                  "messages":[{"role":"system","content":system},
                                              {"role":"user","content":user}]})
                        r.raise_for_status()
                        txt = r.json()["choices"][0]["message"]["content"]
                    obj = schema_cls.model_validate_json(txt)   # strict contract or retry
                    self._spend(name, est_tokens)
                    return obj
                except requests.HTTPError as e:
                    if e.response is not None and e.response.status_code == 429:
                        time.sleep(30*(attempt+1)); continue
                    break
                except Exception:
                    break
        raise LLMUnavailable("All free providers exhausted/over-budget. Degrade to deterministic mode; "
                             "queue this work for tomorrow. NEVER fabricate.")