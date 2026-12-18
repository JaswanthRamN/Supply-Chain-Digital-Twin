import os
from datetime import date

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

API = os.getenv("API_BASE_URL", "http://localhost:8000")
# Demo mode runs the FastAPI app in-process on a local SQLite file, so the
# dashboard can be hosted on its own (e.g. Streamlit Community Cloud).
DEMO_MODE = os.getenv("DEMO_MODE") == "1"
st.set_page_config(page_title="Operations Control Tower", layout="wide")
st.title("Supply Chain Operations Control Tower")

if DEMO_MODE:
    from dashboard.demo import get_client, preloaded_run_id

    st.info(
        "Live demo on synthetic data: a baseline run and a supplier-shutdown + demand-spike "
        "scenario are preloaded. Use the sidebar to run your own scenarios.",
        icon="ℹ️",
    )


def _request(method: str, path: str, **kwargs):
    if DEMO_MODE:
        response = get_client().request(method, path, **kwargs)
        if response.status_code >= 400:
            raise requests.HTTPError(f"{response.status_code} error for {path}: {response.text[:200]}")
        return response.json()
    response = requests.request(method, f"{API}{path}", **kwargs)
    response.raise_for_status()
    return response.json()


@st.cache_data(ttl=30)
def get(path: str):
    return _request("GET", path, timeout=15) if not DEMO_MODE else _request("GET", path)


def post(path: str, json: dict | None = None, params: dict | None = None):
    if DEMO_MODE:
        return _request("POST", path, json=json, params=params)
    return _request("POST", path, json=json, params=params, timeout=60)


def scoped(path: str) -> str:
    """Pin demo visitors to their own run; outside demo mode the API picks the latest."""
    if not DEMO_MODE:
        return path
    run_id = st.session_state.get("run_id") or preloaded_run_id()
    return f"{path}{'&' if '?' in path else '?'}run_id={run_id}"


@st.cache_data(ttl=600, show_spinner="Checking alerts and simulating responses…")
def assess_live():
    return _request("GET", "/live/assess", **({} if DEMO_MODE else {"timeout": 90}))


# ── Sidebar: Simulation controls ─────────────────────────────────────────────
with st.sidebar:
    if DEMO_MODE and st.session_state.get("run_id") and st.button("↩ Back to the preloaded scenario"):
        del st.session_state["run_id"]
        st.rerun()
    st.header("Run Simulation")
    sim_days = st.number_input("Days", min_value=1, max_value=365, value=30)
    sim_seed = st.number_input("Seed", value=42)
    sim_start = st.date_input("Start date", value=date(2026, 1, 1))
    if st.button("▶ Run baseline simulation"):
        try:
            result = post(
                "/simulation/run",
                params={"days": sim_days, "seed": sim_seed, "start_date": str(sim_start)},
            )
            st.success(f"Simulation complete: {result['start_date']} → {result['end_date']}")
            st.session_state["run_id"] = result["run_id"]
            st.cache_data.clear()
            st.rerun()
        except requests.RequestException as exc:
            st.error(f"Simulation failed: {exc}")

    st.divider()
    st.header("Run Scenario")
    scn_name = st.text_input("Scenario name", "my-scenario")
    scn_days = st.number_input("Scenario days", min_value=1, max_value=365, value=30, key="scn_days")
    scn_seed = st.number_input("Scenario seed", value=42, key="scn_seed")
    scn_start = st.date_input("Scenario start", value=date(2026, 1, 1), key="scn_start")
    st.subheader("Demand spike (optional)")
    spike_mult = st.slider("Multiplier", 1.0, 5.0, 2.0, 0.1)
    spike_from = st.date_input("Spike from", value=date(2026, 1, 5), key="spike_from")
    spike_to = st.date_input("Spike to", value=date(2026, 1, 10), key="spike_to")
    st.subheader("Supplier shutdown (optional)")
    sup_id = st.number_input("Supplier ID (0 = none)", min_value=0, max_value=5, value=0)
    sup_from = st.date_input("Shutdown from", value=date(2026, 1, 5), key="sup_from")
    sup_to = st.date_input("Shutdown to", value=date(2026, 1, 10), key="sup_to")
    st.subheader("Transfer delay (optional)")
    xfer_days = st.number_input("Extra transfer days (0 = none)", min_value=0, value=0)
    xfer_from = st.date_input("Delay from", value=date(2026, 1, 5), key="xfer_from")
    xfer_to = st.date_input("Delay to", value=date(2026, 1, 10), key="xfer_to")

    st.subheader("Longer lead times (optional)")
    lead_days = st.number_input("Extra lead-time days (0 = none)", min_value=0, value=0)
    lead_from = st.date_input("Increase from", value=date(2026, 1, 5), key="lead_from")
    lead_to = st.date_input("Increase to", value=date(2026, 1, 10), key="lead_to")
    st.subheader("Warehouse shutdown (optional)")
    closed_id = st.number_input("Warehouse ID (0 = none)", min_value=0, max_value=3, value=0)
    closed_from = st.date_input("Closed from", value=date(2026, 1, 5), key="closed_from")
    closed_to = st.date_input("Closed to", value=date(2026, 1, 10), key="closed_to")

    st.subheader("Supplier capacity cut (optional)")
    cap_id = st.number_input("Capacity supplier ID (0 = none)", min_value=0, max_value=5, value=0)
    cap_pct = st.slider("Share of each order shipped (%)", 0, 100, 50)
    cap_from = st.date_input("Cut from", value=date(2026, 1, 5), key="cap_from")
    cap_to = st.date_input("Cut to", value=date(2026, 1, 10), key="cap_to")
    st.subheader("Inventory loss (optional)")
    loss_id = st.number_input("Loss warehouse ID (0 = none)", min_value=0, max_value=3, value=0)
    loss_pct = st.slider("Share of stock lost (%)", 1, 100, 50)
    loss_date = st.date_input("Loss date", value=date(2026, 1, 10), key="loss_date")

    if st.button("▶ Run disruption scenario"):
        body: dict = {
            "name": scn_name,
            "days": int(scn_days),
            "seed": int(scn_seed),
            "start_date": str(scn_start),
            "compare_to_baseline": True,
            "demand_spikes": (
                [
                    {
                        "multiplier": spike_mult,
                        "start_date": str(spike_from),
                        "end_date": str(spike_to),
                    }
                ]
                if spike_mult != 1.0
                else []
            ),
            "supplier_shutdowns": (
                [{"supplier_id": sup_id, "start_date": str(sup_from), "end_date": str(sup_to)}]
                if sup_id > 0
                else []
            ),
            "transfer_delays": (
                [{"extra_days": xfer_days, "start_date": str(xfer_from), "end_date": str(xfer_to)}]
                if xfer_days > 0
                else []
            ),
            "lead_time_increases": (
                [{"extra_days": lead_days, "start_date": str(lead_from), "end_date": str(lead_to)}]
                if lead_days > 0
                else []
            ),
            "warehouse_shutdowns": (
                [{"warehouse_id": closed_id, "start_date": str(closed_from), "end_date": str(closed_to)}]
                if closed_id > 0
                else []
            ),
            "capacity_reductions": (
                [{"supplier_id": cap_id, "capacity": cap_pct / 100,
                  "start_date": str(cap_from), "end_date": str(cap_to)}]
                if cap_id > 0
                else []
            ),
            "inventory_losses": (
                [{"warehouse_id": loss_id, "fraction": loss_pct / 100, "loss_date": str(loss_date)}]
                if loss_id > 0
                else []
            ),
        }
        try:
            result = post("/simulation/scenario", json=body)
            recovery = result.get("recovery_days")
            recovery_text = "not recovered in window" if recovery is None else f"{recovery} day(s)"
            st.success(
                f"Scenario '{result['name']}' complete. "
                f"Δ fill rate: {result.get('delta_fill_rate', 0):.3f}, "
                f"Δ cost: {result.get('delta_total_cost', 0)}, "
                f"recovery: {recovery_text}"
            )
            st.session_state["run_id"] = result["scenario_run_id"]
            st.cache_data.clear()
            st.rerun()
        except requests.RequestException as exc:
            st.error(f"Scenario failed: {exc}")

# ── Main dashboard ────────────────────────────────────────────────────────────
try:
    summary = get(scoped("/kpis/summary"))
    if not summary:
        st.info("No simulation data yet. Run a simulation from the sidebar.")
        st.stop()

    # ── Copilot ───────────────────────────────────────────────────────────────
    st.subheader("Ask the copilot")
    st.caption(
        "Answers come from the simulation data through fixed tools, not from a language model guessing. "
        "What-if questions run fresh simulations (about 10 seconds)."
    )
    copilot_examples = [
        "How is the network doing?",
        "Why did fill rate drop?",
        "Which SKUs are short the most?",
        "What if supplier 2 goes down for 2 weeks?",
        "What if demand doubles for 10 days?",
    ]
    example_cols = st.columns(len(copilot_examples))
    clicked = None
    for col, example in zip(example_cols, copilot_examples, strict=True):
        if col.button(example, use_container_width=True):
            clicked = example
    with st.form("copilot_form", clear_on_submit=True):
        typed = st.text_input("Or type a question", placeholder="What if supplier 3 runs at 40% capacity for 10 days?")
        submitted = st.form_submit_button("Ask")
    question = clicked or (typed.strip() if submitted and typed.strip() else None)
    if question:
        run_for_copilot = (st.session_state.get("run_id") or preloaded_run_id()) if DEMO_MODE else None
        try:
            with st.spinner("Working on it…"):
                reply = post("/copilot/ask", json={"question": question, "run_id": run_for_copilot})
            st.session_state.setdefault("copilot_history", []).insert(0, {"q": question, **reply})
        except requests.RequestException as exc:
            st.error(f"The copilot could not answer: {exc}")
    for item in st.session_state.get("copilot_history", [])[:3]:
        with st.container(border=True):
            st.markdown(f"**{item['q']}**")
            st.write(item["answer"])
            if item.get("table"):
                with st.expander("Data behind this answer"):
                    st.dataframe(pd.DataFrame(item["table"]), use_container_width=True)
            st.caption("Tools used: " + ", ".join(item["tools_used"] or ["none"]))

    # ── Live weather risk ─────────────────────────────────────────────────────
    with st.expander("Live weather risk"):
        st.caption(
            "Real National Weather Service alerts at illustrative site locations. "
            "The network is simulated and the alert-to-disruption mapping is an assumption."
        )
        if st.button("Check current alerts"):
            st.session_state["show_live"] = True
        if st.session_state.get("show_live"):
            try:
                live = assess_live()
                if live["unchecked_sites"]:
                    st.warning("Could not check: " + "; ".join(live["unchecked_sites"]))
                if not live["alerts"]:
                    st.success("No severe or extreme alerts at the sites checked.")
                else:
                    st.dataframe(pd.DataFrame(live["alerts"]), use_container_width=True)
                    table = pd.DataFrame(live["comparison"])
                    table["fill_rate"] = (table["fill_rate"] * 100).round(1)
                    st.dataframe(table, use_container_width=True)
                    st.caption("30 simulated days, one seed; alerts applied from day 8.")
            except requests.RequestException as exc:
                st.error(f"Live check failed: {exc}")

    # ── KPI headline metrics ──────────────────────────────────────────────────
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Fill rate", f"{summary['fill_rate'] * 100:.1f}%")
    c2.metric("Demand units", f"{summary['demand_units']:,}")
    c3.metric("Inventory units", f"{summary['inventory_units']:,}")
    c4.metric("Daily total cost", f"${float(summary['total_cost']):,.0f}")

    # ── Date range filter ────────────────────────────────────────────────────
    network_df = pd.DataFrame(get(scoped("/kpis/network")))
    network_df["kpi_date"] = pd.to_datetime(network_df["kpi_date"])
    min_date = network_df["kpi_date"].min().date()
    max_date = network_df["kpi_date"].max().date()
    col_l, col_r = st.columns(2)
    span = f"{min_date}-{max_date}"
    date_from = col_l.date_input("From", value=min_date, min_value=min_date, max_value=max_date, key=f"df-{span}")
    date_to = col_r.date_input("To", value=max_date, min_value=min_date, max_value=max_date, key=f"dt-{span}")
    mask = (network_df["kpi_date"].dt.date >= date_from) & (network_df["kpi_date"].dt.date <= date_to)
    net = network_df[mask]

    # ── Network charts ────────────────────────────────────────────────────────
    st.plotly_chart(
        px.line(net, x="kpi_date", y="fill_rate", title="Network Fill Rate Trend"),
        use_container_width=True,
    )
    st.plotly_chart(
        px.line(net, x="kpi_date", y=["inventory_units", "demand_units"], title="Inventory vs Demand"),
        use_container_width=True,
    )
    cost_columns = ["holding_cost", "ordering_cost", "transfer_cost", "shortage_cost"]
    cost_frame = net.melt(id_vars="kpi_date", value_vars=cost_columns, var_name="cost_type", value_name="cost")
    st.plotly_chart(
        px.area(cost_frame, x="kpi_date", y="cost", color="cost_type", title="Daily Cost Composition"),
        use_container_width=True,
    )

    # ── Per-warehouse fill rate ───────────────────────────────────────────────
    st.subheader("Warehouse Fill Rate Trends")
    wh_df = pd.DataFrame(
        get(scoped(f"/kpis/warehouse?date_from={date_from}&date_to={date_to}"))
    )
    if not wh_df.empty:
        dims = get("/dimensions")
        wh_names = {item["id"]: item["code"] for item in dims["warehouses"]}
        wh_df["warehouse"] = wh_df["warehouse_id"].map(wh_names)
        wh_df["kpi_date"] = pd.to_datetime(wh_df["kpi_date"])
        st.plotly_chart(
            px.line(wh_df, x="kpi_date", y="fill_rate", color="warehouse", title="Fill Rate by Warehouse"),
            use_container_width=True,
        )

        latest_day = wh_df["kpi_date"].max()
        latest = wh_df[wh_df["kpi_date"] == latest_day]
        st.subheader("Latest warehouse performance")
        st.dataframe(
            latest[["warehouse", "fill_rate", "inventory_units", "stockout_units", "total_cost"]],
            use_container_width=True,
        )

    # ── SKU stockout heatmap ──────────────────────────────────────────────────
    st.subheader("SKU Stockout Heatmap")
    sku_kpis = pd.DataFrame(get(scoped("/kpis/sku")))
    if not sku_kpis.empty:
        sku_kpis["fill_rate_pct"] = sku_kpis["fill_rate"] * 100
        fig_heat = px.bar(
            sku_kpis.sort_values("total_stockout_units", ascending=False).head(20),
            x="sku_code",
            y="total_stockout_units",
            color="fill_rate_pct",
            color_continuous_scale="RdYlGn",
            title="Top 20 SKUs by Stockout Units (colour = fill rate %)",
            labels={"fill_rate_pct": "Fill rate %"},
        )
        st.plotly_chart(fig_heat, use_container_width=True)

    # ── Supplier performance ──────────────────────────────────────────────────
    st.subheader("Supplier Performance")
    sup_kpis = pd.DataFrame(get(scoped("/kpis/supplier")))
    if not sup_kpis.empty:
        sup_kpis["delay_rate_pct"] = sup_kpis["delay_rate"] * 100
        sup_cols = [
            "supplier_code", "name", "total_purchase_orders",
            "total_delays", "delay_rate_pct", "avg_delay_days",
        ]
        st.dataframe(
            sup_kpis[sup_cols],
            use_container_width=True,
        )

    # ── Low stock alerts ─────────────────────────────────────────────────────
    st.subheader("Low Stock Alerts")
    low_stock = pd.DataFrame(get(scoped("/inventory/low-stock")))
    if low_stock.empty:
        st.success("No low-stock items on the latest snapshot date.")
    else:
        st.warning(f"{len(low_stock)} low-stock alerts")
        st.dataframe(low_stock, use_container_width=True)

    # ── Scenario runs ────────────────────────────────────────────────────────
    st.subheader("Scenario Runs")
    scenarios = pd.DataFrame(get("/simulation/scenarios"))
    if scenarios.empty:
        st.info("No scenario runs yet. Use the sidebar to run a disruption scenario.")
    else:
        scn_cols = [
            "id",
            "name",
            "created_at",
            "baseline_run_id",
            "scenario_run_id",
            "days",
            "delta_fill_rate",
            "delta_total_cost",
            "delta_stockout_units",
            "recovery_days",
        ]
        st.dataframe(
            scenarios[scn_cols],
            use_container_width=True,
        )

    st.subheader("Simulation Run History")
    runs = pd.DataFrame(get("/simulation/runs"))
    if runs.empty:
        st.info("No simulation runs yet.")
    else:
        run_cols = [
            "id",
            "run_type",
            "scenario_name",
            "baseline_run_id",
            "seed",
            "simulation_start",
            "simulation_end",
            "status",
            "completed_at",
        ]
        st.dataframe(runs[run_cols], use_container_width=True)

    # ── Recent events ────────────────────────────────────────────────────────
    event_types = [
        "STOCKOUT",
        "BACKORDER_CREATED",
        "BACKORDER_FULFILLED",
        "SUPPLIER_DELAY",
        "PURCHASE_ORDER_CREATED",
        "SHIPMENT_RECEIVED",
        "INVENTORY_TRANSFER",
        "INVENTORY_LOSS",
    ]
    selected_event_type = st.selectbox("Recent event filter", ["ALL", *event_types])
    event_path = "/events?limit=200"
    if selected_event_type != "ALL":
        event_path += f"&event_type={selected_event_type}"
    events_df = pd.DataFrame(get(scoped(event_path)))
    st.subheader("Recent exceptions and events")
    st.dataframe(events_df, use_container_width=True)

except requests.RequestException as exc:
    st.error(f"Control tower cannot reach the API: {exc}")
except (KeyError, ValueError, TypeError) as exc:
    st.error(f"Control tower received unexpected data: {exc}")
