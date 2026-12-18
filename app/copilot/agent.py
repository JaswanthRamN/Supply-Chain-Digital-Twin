"""The copilot: routes a question to grounded tools and writes the answer from their output.

Default mode is rule-based and needs no API key. If ANTHROPIC_API_KEY is set, the same tool
results are given to a Claude model to phrase the answer; any failure falls back to the
rule-based text, so the copilot always answers.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

import httpx
from sqlalchemy.orm import Session

from app.copilot import tools
from app.copilot.intent import Intent, parse

EXAMPLES = [
    "How is the network doing?",
    "Which SKUs are short the most?",
    "Why did fill rate drop?",
    "What if supplier 2 goes down for 2 weeks?",
    "What if demand doubles for 10 days?",
    "What if the central warehouse closes for a week?",
    "How did the last scenario compare to baseline?",
    "Which items are running low?",
]
CAVEAT = "Simulated network on synthetic data, not a real company."


@dataclass
class Answer:
    text: str
    intent: str
    tools_used: list[str] = field(default_factory=list)
    table: list[dict] | None = None
    mode: str = "rules"


def pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def money(x: float) -> str:
    sign = "-" if x < 0 else ""
    x = abs(x)
    return f"{sign}${x / 1000:,.1f}K" if x >= 1000 else f"{sign}${x:,.0f}"


class Copilot:
    def __init__(self, db: Session, run_id: str | None = None):
        self.db = db
        self.run_id = run_id

    # ── public ──────────────────────────────────────────────────────────────
    def ask(self, question: str) -> Answer:
        intent = parse(question)
        answer = getattr(self, f"_{intent.name}")(intent)
        if os.getenv("ANTHROPIC_API_KEY") and intent.name != "unknown":
            polished = _llm_rewrite(question, answer)
            if polished:
                answer.text, answer.mode = polished, "llm"
        return answer

    # ── intents ─────────────────────────────────────────────────────────────
    def _summary(self, _: Intent) -> Answer:
        s = tools.network_summary(self.db, self.run_id)
        if "error" in s:
            return Answer(s["error"], "summary", ["network_summary"])
        text = (
            f"Over {s['days']} days ({s['start']} to {s['end']}) the network filled {pct(s['fill_rate'])} of demand, "
            f"with {s['stockout_units']:,} units short and {money(s['total_cost'])} in total cost. "
            f"The worst day was {s['worst_day']} at {pct(s['worst_day_fill_rate'])} fill rate."
        )
        sc = tools.latest_scenario(self.db)
        if sc and sc["delta_fill_rate"] is not None:
            move = sc["delta_fill_rate"] * 100
            text += f" The latest scenario ({sc['name']}) moved fill rate by {move:+.1f} points versus baseline."
        return Answer(text, "summary", ["network_summary", "latest_scenario"])

    def _worst_skus(self, _: Intent) -> Answer:
        rows = tools.worst_skus(self.db, self.run_id)
        if not rows:
            return Answer("No stockouts in the selected run.", "worst_skus", ["worst_skus"])
        top = rows[0]
        text = (
            f"{top['sku']} ({top['description']}) is the biggest gap: {top['stockout_units']:,} units short at "
            f"{pct(top['fill_rate'])} fill rate, from supplier {top['supplier_id']}. "
            f"The top {len(rows)} SKUs account for {sum(r['stockout_units'] for r in rows):,} short units."
        )
        return Answer(text, "worst_skus", ["worst_skus"], table=rows)

    def _drivers(self, _: Intent) -> Answer:
        s = tools.network_summary(self.db, self.run_id)
        by_sup = tools.stockouts_by_supplier(self.db, self.run_id)
        sc = tools.latest_scenario(self.db)
        if "error" in s or not by_sup:
            return Answer("There are no stockouts to explain in the selected run.", "drivers", ["network_summary"])
        lead = by_sup[0]
        text = (
            f"Fill rate bottomed at {pct(s['worst_day_fill_rate'])} on {s['worst_day']}. "
            f"Supplier {lead['supplier_id']} accounts for {pct(lead['share'])} of all short units "
            f"({lead['stockout_units']:,} of {sum(r['stockout_units'] for r in by_sup):,})."
        )
        if sc and sc["disruptions"]:
            kinds = ", ".join(k.replace("_", " ") for k in sc["disruptions"])
            text += f" The latest scenario applied: {kinds}."
        return Answer(text, "drivers", ["network_summary", "stockouts_by_supplier", "latest_scenario"], table=by_sup)

    def _suppliers(self, _: Intent) -> Answer:
        rows = tools.supplier_performance(self.db, self.run_id)
        if not rows:
            return Answer("No supplier activity in the selected run.", "suppliers", ["supplier_performance"])
        worst = max(rows, key=lambda r: r["late_rate"])
        text = (
            f"Supplier {worst['supplier_id']} ships late most often: {worst['late_orders']} of "
            f"{worst['purchase_orders']} orders ({pct(worst['late_rate'])}), "
            f"averaging {worst['avg_days_late']:.1f} days late."
        )
        blocked = max(rows, key=lambda r: r["reorders_blocked"])
        if blocked["reorders_blocked"]:
            text += (
                f" Separately, supplier {blocked['supplier_id']} had {blocked['reorders_blocked']} reorder attempts "
                "blocked by a shutdown, which are not counted as late orders."
            )
        return Answer(text, "suppliers", ["supplier_performance"], table=rows)

    def _low_stock(self, _: Intent) -> Answer:
        res = tools.low_stock(self.db, self.run_id)
        if not res["count"]:
            return Answer("Nothing is at or below its reorder point on the latest day.", "low_stock", ["low_stock"])
        top = res["top"][0]
        text = (
            f"{res['count']} SKU-warehouse positions are at or below reorder point on the latest day. "
            f"Largest shortfall: {top['sku_code']} at warehouse {top['warehouse_id']} "
            f"({top['on_hand']} on hand vs reorder point {top['reorder_point']})."
        )
        return Answer(text, "low_stock", ["low_stock"], table=res["top"])

    def _scenario(self, _: Intent) -> Answer:
        sc = tools.latest_scenario(self.db)
        if not sc or sc["delta_fill_rate"] is None:
            msg = "No baseline-versus-scenario run yet. Run a scenario from the sidebar, or ask a what-if."
            return Answer(msg, "scenario", ["latest_scenario"])
        if sc["recovery_days"] is None:
            rec = "did not recover within the window"
        else:
            rec = f"recovered {sc['recovery_days']} day(s) after the disruption ended"
        text = (
            f"'{sc['name']}' moved fill rate by {sc['delta_fill_rate'] * 100:+.1f} points, "
            f"added {sc['delta_stockout_units']:,} "
            f"short units and {money(sc['delta_total_cost'])} in cost versus baseline, and {rec}."
        )
        return Answer(text, "scenario", ["latest_scenario"])

    def _what_if(self, intent: Intent) -> Answer:
        res = tools.what_if(intent.params["spec"])
        rows = res["results"]
        normal = rows[0]
        hit = rows[1]
        responses = rows[2:]
        what = _describe(res["spec"])
        text = (
            f"{what}: with no action, fill rate falls from {pct(normal['fill_rate'])} to {pct(hit['fill_rate'])}, "
            f"adding {hit['stockout_units'] - normal['stockout_units']:,} short units and "
            f"{money(hit['total_cost'] - normal['total_cost'])} in cost "
            f"over {res['horizon_days']} days."
        )
        if responses:
            best = max(responses, key=lambda r: r["fill_rate"])
            cheapest = min(responses, key=lambda r: r["total_cost"])
            text += (
                f" Best service: {best['policy']} at {pct(best['fill_rate'])} "
                f"({money(best['total_cost'] - hit['total_cost'])} cost vs no action). "
            )
            if cheapest["total_cost"] < hit["total_cost"] and cheapest is best:
                text += "It is also the lowest-cost response. "
            elif cheapest["total_cost"] < hit["total_cost"]:
                text += f"Lowest cost: {cheapest['policy']} at {money(cheapest['total_cost'])}. "
            else:
                text += "No response was cheaper than doing nothing, so you are buying service, not savings. "
            text += "Inventory carrying capital is not priced in."
        text += f" {CAVEAT}"
        return Answer(text.strip(), "what_if", ["what_if (4-5 scratch simulations)"], table=rows)

    def _help(self, _: Intent) -> Answer:
        return Answer("I answer from the simulation data. Try:\n- " + "\n- ".join(EXAMPLES), "help")

    def _unknown(self, _: Intent) -> Answer:
        return Answer(
            "I could not map that to something I can compute. I can summarize KPIs, rank SKUs and suppliers, "
            "explain a fill-rate drop, list low stock, compare scenarios, and simulate what-ifs. Try:\n- "
            + "\n- ".join(EXAMPLES[:4]),
            "unknown",
        )


def _describe(spec: dict) -> str:
    days = spec.get("duration_days") or 14
    kind = spec.get("kind")
    parts = []
    if kind == "shutdown":
        parts.append(f"Supplier {spec['supplier_id']} offline for {days} days")
    elif kind == "capacity":
        parts.append(f"Supplier {spec['supplier_id']} at {spec['capacity'] * 100:.0f}% capacity for {days} days")
    elif kind == "lead_time":
        parts.append(f"Lead times +{spec['extra_days']} days for {days} days")
    elif kind == "warehouse_shutdown":
        parts.append(f"Warehouse {spec['warehouse_id']} closed for {days} days")
    if spec.get("demand_multiplier"):
        parts.append(f"demand x{spec['demand_multiplier']:g} for {days} days")
    return " and ".join(parts)


# ── Optional LLM phrasing ──────────────────────────────────────────────────────


def _llm_rewrite(question: str, answer: Answer) -> str | None:
    """Ask Claude to phrase the answer from tool output only. Returns None on any failure."""
    payload = {
        "model": os.getenv("COPILOT_MODEL", "claude-sonnet-5-5"),
        "max_tokens": 400,
        "system": (
            "You are a supply chain analyst. Answer the question using ONLY the facts and table provided. "
            "Do not add numbers that are not in them. Be brief and say it is a simulated network."
        ),
        "messages": [
            {
                "role": "user",
                "content": json.dumps({"question": question, "facts": answer.text, "table": answer.table}, default=str),
            }
        ],
    }
    try:
        r = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
            json=payload,
            timeout=20,
        )
        r.raise_for_status()
        return "".join(b.get("text", "") for b in r.json()["content"]).strip() or None
    except (httpx.HTTPError, KeyError, ValueError):
        return None
