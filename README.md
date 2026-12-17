# RetailIQ 360

## Browser demonstration

The [Streamlit portal](streamlit_app.py) lets a reviewer explore regional sales, simulate a shortage at W006 and record a decision on Gemini advice. The simulation runs independently of the desktop database. Reviewer access and model credentials are configured by the host.

**Hosting status** · A public app URL is pending verification. See the [deployment guide](DEPLOYMENT.md) and [verification report](docs/portal-verification.md).

Retail managers need to know which products are selling, where returns are concentrated, and which warehouses need stock. RetailIQ 360 brings sales, returns and inventory into a common reporting model and lets a reviewer investigate a stock shortage before deciding whether to replenish.

## Architecture

~~~text
Python generators -> CSV + SQLite -> DuckDB raw -> dbt Silver -> Gold
                                          |          |           |
                                          |          |           +-> Parquet -> OneLake
                                          |          |                            |
                                          |          +-> Warehouse risk rules     v
                                          |                    |           Fabric pipeline
                                          +-> Profiling        v                  |
                                                       Gemini advice              v
                                                              |           Power BI reporting
                                                       Human review
                                                              |
                                                       Local audit log
~~~

The BI data engineering workflow loads six [raw sources](retailiq_dbt/models/sources.yml). [Silver models](retailiq_dbt/models/silver) prepare sales and inventory. [Gold models](retailiq_dbt/models/gold) produce a sales fact, customer, product and date dimensions, plus four summaries for sales, returns, inventory and regional performance. The inventory advisor reads warehouse-level detail independently of dashboard refreshes.

### Synthetic data

| Source | Format | Approximate records per initial build |
| --- | --- | ---: |
| Customers, products and suppliers | CSV | 100,000 / 10,000 / 5,000 |
| Sales | CSV | 1,000,000 |
| Returns | CSV | 100,000 |
| Inventory across 25 warehouses | SQLite | 250,000 |

The optional batch adds 100 sales. Counts describe generator settings before transformations. All datasets and local databases are generated outside version control.

## Repository guide

- [src](src) contains generators, raw ingestion and data profiling.
- [retailiq_dbt](retailiq_dbt) contains the local DuckDB profile, models, schema tests and SQL assertions.
- Root Python scripts handle incremental sales, orchestration, Fabric delivery, risk scoring, the demo and approvals.
- [docs](docs) contains the [problem specification](docs/Capstone_Problem_Spec.md), [architecture](docs/System_Architecture.md), [acceptance criteria](docs/Acceptance_Criteria.md) and [test evidence](docs/dbt-results.md).
- The local data directory holds raw inputs, DuckDB files, exports and demo state. Keep audit records private.

## Build locally

Use a fresh checkout and run PowerShell from the repository root. Generators and ingestion can replace existing local data. Use Python with pip and virtual environment support. Dependencies are unpinned.

~~~powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install duckdb pandas dbt-duckdb
python src/generate_master_data.py
python src/generate_sales_data.py
python src/generate_returns_data.py
python src/generate_inventory_data.py
python src/ingest_raw_data.py
python src/profile_data_quality.py
dbt run --project-dir retailiq_dbt --profiles-dir retailiq_dbt
dbt test --project-dir retailiq_dbt --profiles-dir retailiq_dbt
python export_gold_to_parquet.py
~~~

The profile resolves data/retailiq.duckdb from the working directory. Check each step before continuing. The export writes eight tables under data/fabric_export/gold.

For the optional incremental exercise, run `python generate_incremental_sales.py` followed by `python ingest_incremental_sales.py`. Ingestion rejects duplicate transaction IDs, including a repeated batch. Repeat the dbt and export commands to refresh analytics.

## Microsoft Fabric and Power BI

Install the cloud dependencies with `python -m pip install azure-identity azure-storage-file-datalake requests`. Configure the workspace and Lakehouse IDs in [the uploader](upload_gold_to_fabric.py) and the workspace and pipeline IDs in [the trigger](trigger_fabric_pipeline.py). Replace the published placeholders locally and keep deployment identifiers out of commits.

With write access to OneLake and permission to run the configured pipeline, use `python run_retailiq_pipeline.py`. This performs real cloud writes and starts a Fabric job. The [orchestrator](run_retailiq_pipeline.py) runs dbt transformations and tests, exports Parquet, synchronizes Files/gold_export and monitors the pipeline. Authentication uses an interactive Microsoft browser login.

For the Power BI dashboard, relate the sales fact to the three dimensions. Use the Gold summaries to review net sales, discounts, average transaction value, regional sales, returns and inventory. Compare unfiltered sales cards with [the KPI query](retailiq_dbt/models/gold/gold_sales_kpis.sql). Use the fact table for slicer-aware measures. The hosted pipeline, semantic model and report require separate setup.

## Live inventory demonstration

Close other database connections. Reset replaces the demo copy after checking the source stock is healthy. Trigger sets stock to 20 units for product P09512 at W006. Compare the displayed stock with the reorder level.

~~~powershell
python live_inventory_demo.py reset
python live_inventory_demo.py trigger
$env:RETAILIQ_DB_PATH = (Resolve-Path data/retailiq_demo.duckdb).Path
$env:RETAILIQ_DEMO_WAREHOUSE = "W006"
$env:RETAILIQ_DEMO_PRODUCT = "P09512"
python warehouse_risk_advisor.py
~~~

The [advisor](warehouse_risk_advisor.py) marks zero stock critical and stock below the reorder level high risk. Close the PowerShell session to clear the demo overrides.

### Optional Gemini review

Install `google-genai` with pip. Supply GEMINI_API_KEY through a secure environment or use the local Tkinter prompt. Run `python retailiq_ai_decision_workflow.py` in the demo session only when authorized to send selected risk data to Gemini. Model access and usage charges depend on the account.

The [AI advisor](ai_inventory_advisor.py) proposes actions. A reviewer chooses approve, reject or skip. The [approval workflow](inventory_approval_workflow.py) records the recommendation, decision and UTC timestamp locally. Every decision remains **NOT_EXECUTED**. No purchase order is placed.

## Verification and limitations

**24 of 24 dbt tests passed** in the saved 17 December 2026 run. The [results](docs/dbt-results.md) cover key integrity, relationships and [sales business rules](retailiq_dbt/tests/assert_silver_sales_business_rules.sql) for quantity, price, discount and region.

This historical result covers the local data models. The submission has no independent evidence for Power BI reconciliation, row-level security, cloud execution or Gemini accuracy. The acceptance criteria include broader targets such as retrieval evaluation. The implemented AI workflow uses SQL risk selection and Gemini recommendations. Model availability and generated advice can vary.
