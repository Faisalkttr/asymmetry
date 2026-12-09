from pydantic import BaseModel, Field, model_validator
from typing import Literal, Optional

EvidenceClass = Literal["directly_reported","derived","management_claim",
                        "third_party","analyst_estimate","ai_inference","unsupported"]

class Claim(BaseModel):
    statement: str
    evidence_class: EvidenceClass
    source_url: Optional[str] = None
    passage: Optional[str] = None
    material: bool = True

    @model_validator(mode="after")
    def no_naked_claims(self):
        if self.material and self.evidence_class != "unsupported" and not self.source_url:
            raise ValueError("Material claim requires a source URL. Use N/A, not persuasion.")
        return self

class ScenarioAssumptions(BaseModel):
    """LLM proposes assumptions + justification. Python computes all arithmetic."""
    name: Literal["bear","base","bull","outlier"]
    prob: float = Field(ge=0, le=1)
    revenue_cagr_3y: float
    terminal_fcf_margin: float
    permanent_loss_fraction: float = Field(ge=0, le=1, default=0.0)
    justification: str
    claims: list[Claim]

class AgentReport(BaseModel):
    agent: Literal["bull","bear","forensic","auditor","valuation","committee","change"]
    claims: list[Claim]
    summary: str
    red_flags: list[str] = []

class CommitteeDecision(BaseModel):
    decision: Literal["REJECT","MONITOR","RESEARCH","PRIORITY_RESEARCH",
                      "THESIS_DETERIORATING","NO_RANK"]   # never "BUY"
    invalidation_condition: str
    unresolved_questions: list[str]
    evidence_coverage: float = Field(ge=0, le=1)