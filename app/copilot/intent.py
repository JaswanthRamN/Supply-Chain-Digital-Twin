"""Turn a plain-English question into an intent and parameters. Deterministic, no model needed."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

WAREHOUSE_NAMES = {"east": 1, "central": 2, "west": 3}
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10}
DOWN_WORDS = r"(down|shut ?down|offline|outage|fail|closes?|closed|stops?|halts?|unavailable|disrupt)"


@dataclass
class Intent:
    name: str
    params: dict = field(default_factory=dict)


def _num(token: str) -> float:
    return float(NUMBER_WORDS.get(token, token))


def _supplier(text: str) -> int | None:
    m = re.search(r"\bsup(?:plier)?\s*0*(\d)\b", text)
    return int(m.group(1)) if m else None


def _warehouse(text: str) -> int | None:
    m = re.search(r"\b(?:warehouse|wh)\s*0*(\d)\b", text)
    if m:
        return int(m.group(1))
    for name, wid in WAREHOUSE_NAMES.items():
        if re.search(rf"\b{name}\b", text):
            return wid
    return None


def _duration(text: str) -> int | None:
    if re.search(r"\b(?:a|one|1)\s+fortnight\b", text):
        return 14
    if re.search(r"\b(?:a|one|1)\s+month\b", text):
        return 28
    if re.search(r"\b(?:a|one|1)\s+week\b", text):
        return 7
    m = re.search(r"(\d+|one|two|three|four|five|six|seven|ten)\s*[- ]?(day|week)s?\b", text)
    if not m:
        return None
    return int(_num(m.group(1))) * (7 if m.group(2) == "week" else 1)


def _demand_multiplier(text: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:x|times)\b", text)
    if m and re.search(r"demand|orders|volume|spike|surge", text):
        return float(m.group(1))
    m = re.search(r"demand[^.]*?(?:up|rises?|jumps?|increases?|grows?)\s*(?:by\s*)?(\d+)\s*%", text) or re.search(
        r"(\d+)\s*%\s*(?:more|higher|increase|spike|surge)[^.]*demand|demand[^.]*?\+\s*(\d+)\s*%", text
    )
    if m:
        pct = next(g for g in m.groups() if g)
        return 1 + float(pct) / 100
    if re.search(r"demand[^.]*\b(doubles?|doubled)\b|\bdouble[sd]?\b[^.]*demand", text):
        return 2.0
    if re.search(r"demand[^.]*\b(triples?|tripled)\b|\btriple[sd]?\b[^.]*demand", text):
        return 3.0
    if re.search(r"demand\s+(spike|surge)|surge in demand|spike in demand", text):
        return 2.0
    return None


def parse(question: str) -> Intent:
    q = question.lower().strip()
    sup, wh, days = _supplier(q), _warehouse(q), _duration(q)

    asks_whatif = bool(
        re.search(r"what if|what happens|suppose|simulate|if (?:we|the|an?|supplier|sup|warehouse|demand)|should we", q)
    )
    mult = _demand_multiplier(q)
    cap = re.search(r"(\d+)\s*%\s*(?:of\s*)?(?:capacity|output)|capacity[^.]*?(\d+)\s*%", q)
    lead = re.search(
        r"lead[- ]?times?[^.]*?(\d+)\s*(?:extra\s*|more\s*|additional\s*)?days?"
        r"|(\d+)\s*(?:extra|more|additional)\s*days?[^.]*lead",
        q,
    )

    spec: dict = {}
    if days:
        spec["duration_days"] = days
    if sup:
        spec["supplier_id"] = sup
    if wh:
        spec["warehouse_id"] = wh

    if cap and sup:
        pct = int(next(g for g in cap.groups() if g))
        spec.update(kind="capacity", capacity=max(0.0, min(pct / 100, 1.0)))
    elif lead:
        spec.update(kind="lead_time", extra_days=int(next(g for g in lead.groups() if g)))
    elif wh and re.search(DOWN_WORDS, q) and not mult:
        spec["kind"] = "warehouse_shutdown"
    elif sup and re.search(DOWN_WORDS, q) or sup and asks_whatif and not mult:
        spec["kind"] = "shutdown"
    if mult:
        spec["demand_multiplier"] = mult

    actionable = bool(spec.get("kind") or spec.get("demand_multiplier"))
    if actionable and (asks_whatif or re.search(DOWN_WORDS, q) or mult):
        return Intent("what_if", {"spec": spec})

    if re.search(r"\b(help|what can you|how do i use|examples?)\b", q):
        return Intent("help")
    asks_why = re.search(r"why|driver|cause|explain|root|what (?:drove|hit|caused)", q)
    if asks_why and re.search(r"fill|stock|drop|short|service|cost", q):
        return Intent("drivers")
    if re.search(r"low stock|reorder|running low|replenish|below (?:the )?reorder|at risk", q):
        return Intent("low_stock")
    if re.search(r"recover|scenario|disruption|baseline|compare|impact|delta|vs\.?", q):
        return Intent("scenario")
    if re.search(r"supplier|vendor|delay|reliab|lead time", q):
        return Intent("suppliers")
    if re.search(r"sku|product|item|stockout|stock-out|shortage|worst|top", q):
        return Intent("worst_skus")
    if re.search(r"summary|status|kpi|overview|how (?:are|is)|fill rate|performance|cost|health|report|brief", q):
        return Intent("summary")
    return Intent("unknown")
