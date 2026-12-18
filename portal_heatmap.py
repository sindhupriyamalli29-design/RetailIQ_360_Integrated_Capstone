"""Read-only views of the validated deployment inventory. No advisor state."""
import gzip
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ASSETS = Path(__file__).parent / "portal_assets"
FILES = (ASSETS / "inventory_snapshot.json.gz", ASSETS / "products.json.gz")
LIMIT = 100
METRICS = {
    "Replenishment candidates": "replenishment_candidates",
    "Stockouts": "out_of_stock_records",
    "Low stock": "low_stock_records",
    "Candidate rate": "candidate_pct",
    "Replenishment gap": "replenishment_gap",
}
STATUSES = ("OUT_OF_STOCK", "LOW_STOCK", "IN_STOCK")
COLUMNS = {
    "warehouse_id": "Warehouse", "product_id": "Product ID", "product_name": "Product name",
    "category": "Category", "quantity_on_hand": "Quantity", "reorder_level": "Reorder level",
    "gap": "Gap", "calculated_stock_status": "Status",
}


def scoped(frame, warehouse=None, category=None):
    if warehouse:
        frame = frame[frame.warehouse_id == warehouse]
    if category:
        frame = frame[frame.category == category]
    return frame


def chart(cells, metric):
    field = METRICS[metric]
    grid = cells.assign(candidate_pct=100 * cells.replenishment_candidates /
                        cells.total_inventory_records).set_index(["warehouse_id", "category"])
    values = grid[field].unstack()
    hover = ["total_inventory_records", "out_of_stock_records", "low_stock_records",
             "replenishment_candidates", "candidate_pct", "replenishment_gap", "at_reorder_level"]
    details = [[grid.loc[(w, c), hover].tolist() for c in values.columns] for w in values.index]
    percent = field == "candidate_pct"
    fig = go.Figure(go.Heatmap(
        x=values.columns.tolist(), y=values.index.tolist(), z=values.values.tolist(),
        customdata=details, xgap=3, ygap=3,
        colorscale=["#fff6dd", "#ffcf89", "#f4905c", "#c54636", "#782039"],
        texttemplate="%{z:.2f}%" if percent else "%{z:,.0f}",
        textfont=dict(size=13),
        colorbar=dict(title="%" if percent else "Units" if field == "replenishment_gap" else "Records",
                      thickness=12, len=0.85),
        hovertemplate=("<b>%{y} · %{x}</b><br>Records %{customdata[0]:,.0f}"
                       "<br>Stockouts %{customdata[1]:,.0f} · Low stock %{customdata[2]:,.0f}"
                       "<br>Candidates %{customdata[3]:,.0f} (%{customdata[4]:.2f}%)"
                       "<br>Gap %{customdata[5]:,.0f} units"
                       "<br>At reorder level %{customdata[6]:,.0f}<extra></extra>"),
    ))
    fig.update_xaxes(side="top", fixedrange=True, automargin=True)
    fig.update_yaxes(autorange="reversed", fixedrange=True, dtick=1, automargin=True)
    fig.update_layout(height=max(230, 30 * len(values) + 80), margin=dict(l=0, r=0, t=40, b=5),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(family="Arial", color="#183649", size=13))
    return fig


def read_table(path):
    with gzip.open(path, "rt", encoding="ascii") as stream:
        payload = json.load(stream)
    return pd.DataFrame(payload["rows"], columns=payload["columns"])


@st.cache_data(max_entries=1, show_spinner="Loading inventory records…")
def load_detail(versions):
    # File timestamps participate in the cache key. Keep repeated labels categorical.
    stock, products = map(read_table, FILES)
    frame = stock.merge(products, on="product_id", how="left", validate="many_to_one")
    if frame.category.isna().any() or not frame.calculated_stock_status.isin(STATUSES).all():
        raise ValueError("Invalid inventory lookup")
    frame["gap"] = (frame.reorder_level - frame.quantity_on_hand).clip(lower=0)
    frame["calculated_stock_status"] = pd.Categorical(frame.calculated_stock_status,
                                                       categories=STATUSES, ordered=True)
    for name in ("warehouse_id", "category", "product_id", "product_name"):
        frame[name] = frame[name].astype("category")
    return frame.sort_values(["calculated_stock_status", "gap", "warehouse_id", "product_id"],
                             ascending=[True, False, True, True], ignore_index=True)


def drill_down(frame, warehouse=None, category=None, status=None, search=""):
    rows = scoped(frame, warehouse, category)
    if status:
        rows = rows[rows.calculated_stock_status == status]
    term = search.strip()
    if term:
        rows = rows[rows.product_id.str.contains(term, case=False, regex=False) |
                    rows.product_name.str.contains(term, case=False, regex=False)]
    # Strip unused categories before serialization to keep the browser payload small.
    preview = rows.head(LIMIT)[list(COLUMNS)].rename(columns=COLUMNS)
    for name in preview.select_dtypes(include="category"):
        preview[name] = preview[name].astype(str)
    return len(rows), preview


def render_heatmap(data):
    kpi = data["inventory"]
    st.caption(f"Inventory as of {kpi['snapshot']} · Gold KPIs for all warehouses · Saved synthetic data")
    cards = [
        ("Inventory records", "total_inventory_records"), ("Warehouses", "total_warehouses"),
        ("Low stock", "low_stock_records"), ("Stockouts", "out_of_stock_records"),
        ("Candidates", "replenishment_candidates"), ("Candidate rate", "replenishment_candidate_pct"),
    ]
    for col, (title, key) in zip(st.columns(6), cards):
        value = f"{kpi[key]:.2f}%" if key.endswith("_pct") else f"{kpi[key]:,}"
        col.metric(title, value, border=True)

    cells = pd.DataFrame(data["inventory_risk_matrix"])
    st.subheader("Warehouse and category risk")
    st.caption("Candidates count warehouse-product records, not unique products. "
               "The gap is the shortfall to the reorder level, not an approved order quantity.")
    first, second, third = st.columns([2, 1, 1])
    metric = first.selectbox("Measure", list(METRICS))
    warehouse = second.selectbox("Warehouse", sorted(cells.warehouse_id.unique()),
                                 index=None, placeholder="All warehouses")
    category = third.selectbox("Category", sorted(cells.category.unique()),
                               index=None, placeholder="All categories")
    selected = scoped(cells, warehouse, category)
    st.caption("Darker cells indicate higher values within this view. Hover for details. "
               "Candidate rate uses all records in each cell as its denominator.")
    st.plotly_chart(chart(selected, metric), theme=None, width="stretch",
                    config={"displayModeBar": False, "scrollZoom": False})

    st.subheader("Product drill-down")
    st.caption("Warehouse and category filters apply here too. Zero units means out of stock. "
               "Positive stock at or below the reorder level is low, including items with zero gap.")
    if not st.toggle("Show product records"):
        return
    left, right = st.columns([1, 2])
    status = left.selectbox("Stock status", STATUSES, index=None, placeholder="All statuses")
    search = right.text_input("Product ID or name", max_chars=80, placeholder="Search products")
    try:
        frame = load_detail(tuple(path.stat().st_mtime_ns for path in FILES))
    except (OSError, EOFError, KeyError, ValueError):
        st.error("Product records are unavailable. Check the saved inventory and product extracts.")
        return
    count, rows = drill_down(frame, warehouse, category, status, search)
    if not count:
        st.info("No matching products. Clear the search or broaden your filters.")
        return
    st.caption(f"Showing {len(rows):,} of {count:,} records · Stockouts first, then largest gaps within each status.")
    st.dataframe(rows, hide_index=True, width="stretch", height="auto")
