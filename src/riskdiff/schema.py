"""Label schema and prompt for risk-factor extraction. Versioned: change anything here,
bump PROMPT_VERSION and RD_RUN_NAME, and old outputs stay comparable."""
from __future__ import annotations

import hashlib
import json

PROMPT_VERSION = "rf-prompt-v1"

CATEGORIES: dict[str, str] = {
    "macroeconomic": "economy, recession, inflation, interest rates, exchange rates, commodity prices",
    "financing_liquidity": "debt, covenants, refinancing, access to capital, liquidity, credit ratings, counterparty credit",
    "competition_demand": "competitors, pricing pressure, market share, shifts in customer demand or preferences",
    "customer_concentration": "dependence on a few customers, distributors, payers or contracts",
    "supply_chain": "suppliers, sourcing, manufacturing capacity, input costs, logistics",
    "operations_execution": "operational failures, quality, facilities, business continuity, executing plans",
    "human_capital": "key personnel, hiring, retention, labor relations, workforce costs",
    "cybersecurity_privacy": "cyberattacks, data breaches, data privacy and data-protection rules",
    "technology_ai": "IT systems, technological change, artificial intelligence, product obsolescence",
    "regulation_compliance": "laws, regulation, licenses, government policy, compliance cost (not tax, not environmental)",
    "litigation_investigations": "lawsuits, government investigations, enforcement actions, product liability",
    "intellectual_property": "patents, trademarks, trade secrets, IP protection or infringement",
    "tax_accounting_controls": "tax law, accounting estimates, impairments, internal control over financial reporting",
    "strategy_mna": "acquisitions, integration, divestitures, joint ventures, growth strategy",
    "international_geopolitical": "foreign operations, trade policy, tariffs, sanctions, war, political instability",
    "climate_environmental": "climate change, environmental regulation, natural disasters, ESG expectations",
    "health_pandemic": "pandemics and public-health events",
    "product_development": "R&D, clinical trials, product approvals, new product launches",
    "securities_governance": "stock price volatility, dilution, dividends, controlling holders, anti-takeover terms, public-company costs",
    "reputation_brand": "reputation, brand, negative publicity",
    "industry_specific": "risks specific to the industry that fit none of the above",
    "other": "none of the above",
}

OCCURRENCE = {
    "none": "the text only says the risk could or may happen",
    "past_event": "the text says a specific event of this kind already happened to this company",
    "ongoing": "the text says the condition currently affects the company (pending lawsuit, existing debt load, open investigation)",
}
FRAMING = {
    "hypothetical": "mostly conditional wording (may, could, might, if)",
    "factual": "mostly statements of fact about the company",
    "mixed": "both",
}

SCHEMA: dict = {
    "type": "object",
    "properties": {
        "topic": {"type": "string", "maxLength": 60},
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "occurrence": {"type": "string", "enum": list(OCCURRENCE)},
        "framing": {"type": "string", "enum": list(FRAMING)},
        "specificity": {"type": "integer", "minimum": 1, "maximum": 5},
        "quantified": {"type": "boolean"},
        "entities": {"type": "array", "items": {"type": "string", "maxLength": 60}, "maxItems": 3},
    },
    "required": ["topic", "category", "occurrence", "framing", "specificity", "quantified", "entities"],
    "additionalProperties": False,
}


def _bullets(d: dict[str, str]) -> str:
    return "\n".join(f"- {k}: {v}" for k, v in d.items())


SYSTEM_PROMPT = f"""You label one risk factor from a company's annual report (Form 10-K, Item 1A).
Return JSON only, matching the schema. Fields:

topic: 2-6 words naming the specific risk (e.g. "loss of largest customer").
category: the single best fit:
{_bullets(CATEGORIES)}
occurrence: has this risk actually affected the company, according to the text itself?
{_bullets(OCCURRENCE)}
framing: how the text is worded.
{_bullets(FRAMING)}
specificity: 1 = boilerplate any company could write; 3 = industry-specific; 5 = specific to this
company with names, figures or dated events.
quantified: true if the text gives company-specific numbers (amounts, percentages, counts, dates of events).
entities: up to 3 named customers, suppliers, regulators, laws, products or counterparties central to
the risk; [] if none.

Judge only from the text given. Do not guess facts that are not stated."""


def user_prompt(heading: str, body: str, section: str, max_chars: int) -> tuple[str, bool]:
    truncated = len(body) > max_chars
    body = body[:max_chars]
    parts = []
    if section:
        parts.append(f"Section: {section}")
    if heading:
        parts.append(f"Heading: {heading}")
    parts.append(f"Text: {body}")
    return "\n".join(parts), truncated


def prompt_hash() -> str:
    h = hashlib.sha256((SYSTEM_PROMPT + json.dumps(SCHEMA, sort_keys=True)).encode()).hexdigest()
    return h[:12]


def validate(d: dict) -> str | None:
    """Return an error string, or None if the record is valid."""
    for k in SCHEMA["required"]:
        if k not in d:
            return f"missing:{k}"
    if d["category"] not in CATEGORIES:
        return "bad_category"
    if d["occurrence"] not in OCCURRENCE:
        return "bad_occurrence"
    if d["framing"] not in FRAMING:
        return "bad_framing"
    if not isinstance(d["specificity"], int) or not 1 <= d["specificity"] <= 5:
        return "bad_specificity"
    if not isinstance(d["quantified"], bool):
        return "bad_quantified"
    if not isinstance(d["entities"], list):
        return "bad_entities"
    return None
