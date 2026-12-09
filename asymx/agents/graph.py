from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver
from asymx.schemas import AgentReport, CommitteeDecision, ScenarioAssumptions
from asymx.agents.prompts import SYS, source_pack_text
from asymx import asymmetry, scoring, valuation

class State(TypedDict, total=False):
    run_id: str; cik: str; source_pack: dict
    bull: dict; bear: dict; forensic: dict
    audit: dict; scenarios: dict; decision: dict; dossier_md: str

def build_graph(router, dsn):
    def source_pack_node(s):
        return {"source_pack": s["source_pack"]}   # built by jobs/weekly.py from DB, with URLs

    def bull_node(s):
        r = router.json_call(SYS["bull"], source_pack_text(s["source_pack"]), AgentReport, 30_000)
        return {"bull": r.model_dump()}

    def bear_node(s):
        # BLIND BY CONSTRUCTION: prompt contains ONLY the source pack; runs in parallel with bull.
        r = router.json_call(SYS["bear"], source_pack_text(s["source_pack"]), AgentReport, 30_000)
        return {"bear": r.model_dump()}

    def forensic_node(s):
        r = router.json_call(SYS["forensic"], source_pack_text(s["source_pack"]), AgentReport, 30_000)
        return {"forensic": r.model_dump()}

    def auditor_node(s):  # fan-in: LangGraph waits for bull+bear+forensic
        pack = source_pack_text(s["source_pack"]) + "\nCLAIMS:\n" + str(
            [s["bull"]["claims"], s["bear"]["claims"], s["forensic"]["claims"]])
        r = router.json_call(SYS["auditor"], pack, AgentReport, 40_000)
        claims = r.claims
        material = [c for c in claims if c.material]
        supported = [c for c in material if c.evidence_class != "unsupported"]
        coverage = len(supported)/len(material) if material else 0.0
        return {"audit": {"report": r.model_dump(), "coverage": coverage}}

    def valuation_node(s):
        r = router.json_call(SYS["valuation"], source_pack_text(s["source_pack"]),
                             ScenarioAssumptionsList, 30_000)   # list wrapper, 4 scenarios
        ss = asymmetry.ScenarioSet(*[asymmetry.Scenario(x.name, x.prob,
                _return_from_assumptions(x), x.permanent_loss_fraction) for x in r.scenarios])
        return {"scenarios": {"ev": asymmetry.expected_value(ss),
                              "ar": asymmetry.asymmetry_ratio(ss),
                              "assumptions": [x.model_dump() for x in r.scenarios]}}

    def committee_node(s):
        r = router.json_call(SYS["committee"],
              f"BULL:{s['bull']}\nBEAR:{s['bear']}\nFORENSIC:{s['forensic']}"
              f"\nAUDIT:{s['audit']}\nMATH:{s['scenarios']}", CommitteeDecision, 20_000)
        flags = _risk_flags_from(s)                    # deterministic flags from facts + forensic
        flags.evidence_coverage = s["audit"]["coverage"]
        flags.has_invalidation_condition = bool(r.invalidation_condition.strip())
        raw = scoring.raw_score(_factors_from(s))
        capped, override, reasons = scoring.apply_caps(raw, flags)
        final = override or (r.decision if r.decision != "NO_RANK" else scoring.score_band(capped))
        return {"decision": {"decision": final, "raw": raw, "capped": capped,
                             "caps": reasons, "invalidation": r.invalidation_condition}}

    g = StateGraph(State)
    for n,f in [("pack",source_pack_node),("bull",bull_node),("bear",bear_node),
                ("forensic",forensic_node),("auditor",auditor_node),
                ("valuation",valuation_node),("committee",committee_node)]:
        g.add_node(n,f)
    g.add_edge(START,"pack")
    for n in ("bull","bear","forensic"): g.add_edge("pack",n); g.add_edge(n,"auditor")
    g.add_edge("auditor","valuation"); g.add_edge("valuation","committee"); g.add_edge("committee",END)
    # Local: InMemorySaver. In Actions: swap for langgraph.checkpoint.postgres.PostgresSaver(dsn)
    return g.compile(checkpointer=InMemorySaver())