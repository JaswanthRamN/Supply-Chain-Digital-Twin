# Supply Chain Digital Twin

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Live demo](https://img.shields.io/badge/Live_demo-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](https://jaswanth-supply-chain-twin.streamlit.app)
[![CI](https://github.com/JaswanthRamN/supply-chain-digital-twin/actions/workflows/ci.yml/badge.svg)](https://github.com/JaswanthRamN/supply-chain-digital-twin/actions/workflows/ci.yml)

A deterministic supply-chain simulation and operations analytics platform for three warehouses, 30 SKUs, and five suppliers. Milestone 8B adds preserved simulation-run history, controlled baseline-versus-scenario pairs, run-scoped analytics, and recovery-time analysis.

## Screenshots

**Disruption replay**: share of orders filled on time, normal operations vs. a supplier shutdown plus demand spike (same 60 days, same seed)

![Animated fill-rate comparison](docs/images/fill-rate-animation.gif)

**Operations Control Tower**: network KPIs and fill-rate trend during a simulated supplier shutdown and demand spike

![Control Tower overview](docs/images/control-tower-overview.png)

**Daily cost composition**: shortage cost spikes as stockouts build, then recovers

![Daily cost composition](docs/images/cost-composition.png)

**SKU stockout heatmap**: top 20 SKUs by stockout units, colored by fill rate

![SKU stockout heatmap](docs/images/sku-stockout-heatmap.png)

## Key findings

Mean of 30 seeds over a 60-day window. In the disruption, supplier 2 is offline from Jan 10 to Jan 30 and demand doubles from Jan 15 to Jan 25. Simulated network, not a real company.

| Policy | Fill rate (min-max) | Stockout units | Total cost | Avg inventory value | Recovered |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline (no disruption) | 99.1% (98.5%-99.4%) | 423 | $34.0K | $148K | - |
| Safety stock x3, no disruption | 99.1% (98.7%-99.4%) | 409 | $38.1K | $194K | - |
| Disruption, no action | 85.0% (83.7%-86.3%) | 8,151 | $94.3K | $124K | 29/30, median 10d |
| Safety stock x2 | 86.7% (85.9%-87.6%) | 7,241 | $88.9K | $139K | 30/30, median 9d |
| Safety stock x3 | 88.5% (87.7%-89.8%) | 6,257 | $83.3K | $156K | 30/30, median 8.5d |
| Backup supplier | 88.9% (88.0%-89.9%) | 6,018 | $99.2K | $127K | 30/30, median 8d |
| Safety stock x2 + backup | 91.7% (90.6%-92.7%) | 4,521 | $90.0K | $148K | 30/30, median 5d |

- **The disruption is expensive.** Fill rate drops about 14 points and total cost rises about $60K.
- **Triple safety stock on supplier-2 SKUs is the cheapest response.** It saves about $11K in the disruption and costs about $4K in a normal period, so on modeled cost it pays off only if such a disruption has better than roughly a 37% chance per 60-day window. It also raises average inventory value by about $46K in a normal period, and capital cost is not modeled.
- **A backup supplier buys service, not savings.** It lifts fill rate about 4 points but adds about $5K, at an assumed 15% price premium and 7-day lead time.
- **Combining them gives the best service tested:** 91.7% fill rate and median recovery in 5 days, for about $4K less than doing nothing.
- No tested policy gets close to the 99% baseline.

Recovery means fill rate is at or above the same-day baseline for 3 days in a row. Raw results are in `docs/mitigation_study.csv`. To reproduce (takes several minutes):

```bash
python -m scripts.mitigation_study --seeds 30
```

## Live weather risk

The dashboard can check active [National Weather Service](https://www.weather.gov/documentation/services-web-api) alerts at eight sites (also `GET /live/assess`). A severe or extreme alert at a supplier stops new orders until the alert ends (1 to 7 days); one at a warehouse adds a day to inter-warehouse transfers network-wide. It then compares no action, triple safety stock and a backup supplier.

Only the alerts are real. The sites are illustrative, the network is simulated, and the alert-to-disruption mapping is an assumption.

## Copilot

Ask the Control Tower questions in plain English, or call `POST /copilot/ask` with `{"question": "..."}`.

- "How is the network doing?", "Why did fill rate drop?", "Which SKUs are short the most?", "Which items are running low?", "How did the last scenario compare to baseline?"
- What-ifs: "What if supplier 2 goes down for 2 weeks?", "What if demand doubles for 10 days?", "What if the central warehouse closes for a week?", "What if supplier 3 runs at 40% capacity for 10 days?"

A what-if runs fresh simulations in scratch databases (run history is untouched), compares no action, triple safety stock, a backup supplier and both together, and reports fill rate, stockouts and cost for each. It takes about 10 seconds.

How it works: a deterministic parser maps the question to an intent, fixed tools in `app/copilot/tools.py` query the twin, and every number in the answer comes from those tools. The response lists the tools used and the table behind the answer. No API key or paid service is needed.

Optional: set `ANTHROPIC_API_KEY` (and `COPILOT_MODEL`) and the same tool output is passed to a Claude model to phrase the answer. If the call fails, the rule-based text is returned. The prompt allows only the facts and table supplied.

Limits: it understands the question shapes above, not free-form conversation, and it answers about the simulated network only. Capital tied up in safety stock is not priced into the cost comparison.

## Architecture

1. **Simulation engine** generates demand, fulfillment, stockouts, transfers, purchase orders, receipts, and costs. Accepts a `DisruptionConfig` for supplier shutdowns, demand spikes, and transfer delays.
2. **Operational store** uses SQLAlchemy and supports PostgreSQL in Docker plus SQLite for local development/tests.
3. **Analytics layer** materialises daily warehouse and network KPI tables scoped by immutable simulation run IDs.
4. **FastAPI service** exposes inventory, events, dimensions, simulation controls, run history, KPI endpoints, low-stock alerts, and scenario comparison.
5. **Copilot** (`app/copilot`) answers questions and runs what-ifs through grounded tools.
6. **Operations Control Tower** is a Streamlit dashboard with fill rate trends, per-warehouse charts, SKU stockout heatmaps, supplier performance, low-stock alerts, and a built-in scenario runner.

## Quick start with Docker Compose

```bash
cp .env.example .env          # edit passwords if needed
docker compose up --build
```

- API docs: http://localhost:8000/docs
- Control Tower: http://localhost:8501

Seed data:

```bash
curl -X POST 'http://localhost:8000/simulation/run?days=30'
```

## Local development with SQLite

```bash
make install          # pip install -r requirements.txt
python -m scripts.run_simulation --days 30
make dev              # uvicorn with --reload
make dashboard        # streamlit run
```

Or step-by-step:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m scripts.run_simulation --days 30
uvicorn app.main:app --reload
streamlit run dashboard/control_tower.py
```

## Hosted demo mode

`streamlit_app.py` runs the Control Tower without a separate API server: it starts the FastAPI app in-process on a temporary SQLite database and preloads a 60-day baseline plus the supplier-shutdown + demand-spike scenario (first load takes about 20 seconds). This is the entry point for Streamlit Community Cloud. Each process gets a fresh database, and every visitor starts on the preloaded scenario until they run their own.

```bash
streamlit run streamlit_app.py
```

## API endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET`  | `/live/assess` | Compare responses to active weather alerts |
| `POST` | `/simulation/run` | Run a baseline simulation |
| `POST` | `/simulation/scenario` | Run a disruption scenario and compare to baseline |
| `GET`  | `/simulation/scenarios` | List all scenario runs |
| `GET`  | `/simulation/scenarios/{id}` | Get a single scenario run |
| `GET`  | `/simulation/runs` | List preserved simulation runs |
| `GET`  | `/simulation/runs/{run_id}` | Get one baseline or scenario run |
| `GET`  | `/inventory` | Inventory snapshots (filterable, paginated, optional `run_id`) |
| `GET`  | `/inventory/low-stock` | Items at or below reorder point |
| `GET`  | `/events` | Supply-chain events (filterable, paginated) |
| `GET`  | `/kpis/summary` | Latest network KPI snapshot |
| `GET`  | `/kpis/network` | Daily network KPI series |
| `GET`  | `/kpis/warehouse` | Daily per-warehouse KPIs |
| `GET`  | `/kpis/sku` | Per-SKU stockout and fill-rate summary |
| `GET`  | `/kpis/supplier` | Per-supplier delay rate and average delay days |
| `GET`  | `/dimensions` | Warehouses, suppliers, and SKUs |

Full interactive docs: http://localhost:8000/docs

## Disruption scenarios

```bash
curl -X POST http://localhost:8000/simulation/scenario \
  -H "Content-Type: application/json" \
  -d '{
    "name": "supplier-1-shutdown",
    "days": 30,
    "seed": 42,
    "start_date": "2026-01-01",
    "compare_to_baseline": true,
    "supplier_shutdowns": [
      {"supplier_id": 1, "start_date": "2026-01-10", "end_date": "2026-01-20"}
    ],
    "demand_spikes": [],
    "transfer_delays": []
  }'
```

Supported disruption types (an empty id list means all):

| Type | Can be targeted by |
| --- | --- |
| Demand spike | warehouse, SKU, dates |
| Supplier shutdown | supplier, warehouse, SKU, dates |
| Supplier capacity reduction | supplier, warehouse, SKU, dates |
| Lead-time increase | supplier, warehouse, SKU, dates |
| Transfer delay | receiving warehouse, SKU, dates |
| Warehouse shutdown | warehouse, dates |
| Inventory loss | warehouse, supplier, SKU, one date |

- **`supplier_shutdowns`** — block a supplier from fulfilling POs for a date window
- **`demand_spikes`** — multiply demand for specific SKUs/warehouses by a factor
- **`transfer_delays`** — add extra lead-time days to inter-warehouse transfers
- **`lead_time_increases`** — add days to purchase orders placed in the window, for all or selected suppliers
- **`capacity_reductions`** — the supplier ships only a share (`capacity`) of each order; the rest is cancelled when the shipment arrives
- **`inventory_losses`** — remove a share (`fraction`) of on-hand stock on one day. The lost value is recorded on the `INVENTORY_LOSS` event but not added to KPI total cost
- **`warehouse_shutdowns`** — close a warehouse: it cannot ship, receive, order or donate stock. Other warehouses can cover its demand, and inbound receipts are held until it reopens

Response includes the preserved `baseline_run_id` and `scenario_run_id`, plus `delta_fill_rate`, `delta_total_cost`, `delta_stockout_units`, and `recovery_days`. Baseline and scenario runs use the same seed and simulation window so the comparison is controlled.

## Analytics tables

- `simulation_runs`: immutable baseline/scenario run metadata, seed, window, status, and baseline linkage.
- `daily_warehouse_kpis`: run-scoped daily demand, fulfilled units, stockouts, fill rate, inventory, inventory value, and cost components by warehouse.
- `daily_network_kpis`: run-scoped consolidated daily network metrics.
- `scenario_runs`: named scenario comparisons with baseline/scenario IDs, KPI deltas, daily snapshots, and recovery time.

### Database upgrade note

Milestone 8B changes operational-table keys by adding `run_id`. Existing databases created before this architecture are intentionally rejected with a clear startup error. The project currently uses synthetic data and does not yet ship Alembic migrations, so recreate the local SQLite database or Docker PostgreSQL volume when moving to this branch.

## Development

```bash
make test    # pytest -q
make lint    # ruff check .
```

## Tests

```bash
pytest -q
```

65 tests covering simulation, run-history isolation, recovery analytics, disruption engine, API endpoints, and edge cases.

## License

This project is licensed under the [MIT License](LICENSE).

Copyright (c) 2026 Jaswanth Ram Nagabhyrava.
