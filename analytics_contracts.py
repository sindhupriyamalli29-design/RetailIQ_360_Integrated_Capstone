"""RetailIQ 360 public extract contract. No database connection or query routing."""
from datetime import date
from hashlib import sha256
from pathlib import Path
import gzip
import io
import json
import re

VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "portal_assets"
MIN_CUSTOMERS = 10
LIMITS = {"max_rows": 100, "max_rank": 20, "max_groups": 2, "max_filter_values": 10,
          "max_series_points": 100, "max_compare": 5, "min_customer_group": MIN_CUSTOMERS}
DIMENSIONS = {
    "sales_region": "Transaction region, independent of customer_region",
    "customer_region": "Customer master region, full-period aggregates only",
    "customer_type": "Retail or Corporate, full-period aggregates only",
    "category": "Product master category",
    "product_id": "Synthetic catalog reference",
    "supplier_ref": "Synthetic reference for the product's assigned supplier",
    "country": "Supplier master country",
    "warehouse_id": "Inventory only",
    "calculated_stock_status": "Silver classification including equality as low stock",
    "return_reason": "Completed return reason only",
}
DATES = {
    "sale_day": "Transaction date. Roll up to week, month, quarter or year.",
    "sale_month": "Calendar month of transaction. Product grain starts here.",
    "return_month": "Calendar month of return event, not original purchase month.",
    "cohort": "Completed returns attributed to original sales through the return cutoff.",
    "inventory": "Single Silver snapshot. Linked sales stop at this date inclusive.",
    "customers": "Full observed sales period only. Registration date is unknown.",
}
METRICS = {
    "transactions": "Validated Gold sales rows, one per transaction",
    "units_sold": "Sum of quantity",
    "net_sales": "Sum of per-transaction net_amount at two decimals",
    "gross_sales": "Sum of gross_amount",
    "discounts": "Gross minus net sales",
    "average_transaction_value": "Net sales / transactions",
    "sales_contribution_pct": "100 * group net sales / applicable total net sales",
    "registered": "Distinct dimension customers",
    "active": "Distinct customers with a purchase",
    "repeat": "Distinct customers with at least two observed transactions",
    "single": "Distinct customers with exactly one observed transaction",
    "repeat_pct": "100 * repeat / active, only when both published",
    "average_customer_spend": "Segment net sales / active",
    "products": "Distinct product dimension keys",
    "returns": "Validated completed return records",
    "returned_transactions": "Distinct sale IDs with a completed return, verified one return per sale",
    "returned_units": "Sum of validated return quantities",
    "refunds": "Recorded refund amounts, rounded by the source generator",
    "transaction_return_rate_pct": "100 * returned transactions / transactions in same sale cohort",
    "unit_return_rate_pct": "100 * returned units / units sold in same sale cohort",
    "sales_after_refunds": "Net sales minus matched refunds for the same sale cohort",
    "available_units": "Sum of quantity on hand at snapshot",
    "inventory_records": "Warehouse-product records at the snapshot",
    "at_threshold": "Records exactly at reorder level, included in candidates with zero gap",
    "affected_products": "Distinct products with a stockout or low-stock record in scope",
    "stockouts": "Warehouse-product rows with zero stock",
    "low_stock": "Warehouse-product rows with 0 < quantity <= reorder level",
    "candidates": "Stockouts + low stock, including equality",
    "candidate_pct": "100 * candidates / inventory records",
    "gap": "Sum of max(reorder level - quantity, 0), not an order quantity",
    "suppliers": "Distinct supplier references, including unlinked suppliers",
    "linked_suppliers": "Suppliers with at least one product",
    "unlinked_suppliers": "Registered suppliers without a linked product",
    "supplier_sales": "Net sales of linked products",
    "supplier_exposure": "Stockouts, low stock and gap of linked products, no causal attribution",
}
NON_ADDITIVE = ["registered", "active", "repeat", "single", "products", "suppliers",
                "linked_suppliers", "distinct counts", "percentages", "averages", "ranks"]
JOINS = [
    "fact_sales to dim_customer via customer_id (many:1, offline only)",
    "fact_sales to dim_product via product_id (many:1)",
    "completed returns to sales via transaction_id (verify product and customer, one return per sale here)",
    "silver_inventory to dim_product via product_id (many:1)",
    "dim_product to suppliers via supplier_id (many:1, public key supplier_ref)",
    "Aggregate sales, returns and inventory separately by product before combining.",
    "Roll up product performance to supplier. Never sum across overlapping time or customer cuts.",
]
UNSUPPORTED = [
    "warehouse-specific sales", "inventory history", "supplier causation or lead times",
    "customer-level histories", "arbitrary-period distinct or repeat customers",
    "customer type crossed with customer region", "product by sales region",
    "daily product sales", "return-event month as a sales cohort denominator",
    "profit", "currency conversion", "forecasting", "lost revenue",
]
# Each extract stores column labels once. Money is an integer number of hundredths.
SALES = "transactions units_sold gross_100 net_100"
RETURNS = "returns returned_units refunds_100"
EXPOSURE = "inventory_records available_units stockouts low_stock at_threshold gap"
PERFORMANCE = f"{SALES} {RETURNS} aligned_transactions aligned_net_100 {EXPOSURE}"
SCHEMAS = {
    "sales_trends": f"sale_day sales_region category {SALES}",
    "customer_metrics": "dimension segment registered active repeat single transactions net_100",
    "product_performance": f"product_id category supplier_ref {PERFORMANCE}",
    "product_monthly": f"sale_month product_id {SALES} {RETURNS}",
    "return_metrics": f"return_month category return_reason {RETURNS}",
    "supplier_lookup": "supplier_ref country",
    "supplier_metrics": f"supplier_ref products {PERFORMANCE}",
}
KEYS = dict(zip(SCHEMAS, [3, 2, 1, 2, 3, 1, 1], strict=True))
SOURCES = {
    "sales_trends": ["main_gold.fact_sales", "main_gold.dim_product"],
    "customer_metrics": ["main_gold.fact_sales", "main_gold.dim_customer"],
    "product_performance": ["product_monthly", "main_silver.silver_inventory",
                            "main_gold.fact_sales", "main_gold.dim_product"],
    "product_monthly": ["main_gold.fact_sales", "raw.returns", "main_silver.silver_sales"],
    "return_metrics": ["raw.returns", "main_gold.fact_sales", "main_gold.dim_product"],
    "supplier_lookup": ["raw.suppliers"],
    "supplier_metrics": ["product_performance", "supplier_lookup"],
}
BASES = ["portal_snapshot.json", "portal_assets/products.json.gz",
         "portal_assets/inventory_snapshot.json.gz"]
REGIONS = {"North", "South", "East", "West", "Central"}
TYPES = {"Retail", "Corporate"}
VALUES = {
    "category": {"Furniture", "Office Supplies", "Accessories", "Appliances", "Electronics"},
    "sales_region": REGIONS, "country": {"India", "USA", "Germany", "Japan", "China"},
    "return_reason": {"Damaged Product", "Wrong Item", "Quality Issue", "Customer Changed Mind",
                      "Late Delivery"},
    "dimension": {"all", "customer_region", "customer_type"},
    "segment": REGIONS | TYPES | {"all"},
}
MAX_BYTES = 16 * 1024**2
MAX_RAW = 48 * 1024**2


def check(ok, message):
    if not ok:
        raise ValueError(message)


def validate(name, rows, periods):
    columns = SCHEMAS[name].split()
    prev = None
    for row in rows:
        key = row[:KEYS[name]]
        check(prev is None or prev < key, f"Duplicate or unordered key in {name}")
        prev = key
        for field, value in zip(columns, row, strict=True):
            if field in VALUES:
                ok = value in VALUES[field]
            elif field in ("product_id", "supplier_ref"):
                prefix, limit = ("P", 10000) if field == "product_id" else ("S", 5000)
                ok = bool(re.fullmatch(prefix + "[0-9]{5}", value)) and 1 <= int(value[1:]) <= limit
            elif field in ("sale_day", "sale_month", "return_month"):
                bounds = periods["returns" if field == "return_month" else "sales"]
                length = 10 if field == "sale_day" else 7
                parsed = date.fromisoformat(value if length == 10 else value + "-01")
                ok = (parsed.isoformat()[:length] == value and
                      bounds["start"][:length] <= value <= bounds["end"][:length])
            elif field in ("repeat", "single") and value is None:
                ok = True
            else:
                ok = type(value) is int and 0 <= value < 2**53
                if name == "customer_metrics" and field in ("registered", "active", "repeat", "single"):
                    ok = ok and value >= MIN_CUSTOMERS
            check(ok, f"Invalid public field {name}.{field}")
    if name == "customer_metrics":
        for dim, segments in (("all", {"all"}), ("customer_type", TYPES), ("customer_region", REGIONS)):
            cut = [r for r in rows if r[0] == dim]
            check({r[1] for r in cut} == segments, "Incomplete customer partition")
            check(all(r[4] is None and r[5] is None for r in cut) or
                  all(None not in r[4:6] and r[4] + r[5] == r[3] for r in cut),
                  "Incomplete complementary suppression")
            check(all(r[2] == r[3] or r[2]-r[3] >= MIN_CUSTOMERS for r in cut),
                  "Small customer complement")


def digest(blob):
    return sha256(blob).hexdigest()


def decode(name, blob, manifest):
    """Verify one in-memory asset before use. No path from the manifest is opened."""
    check(name in SCHEMAS and manifest["version"] == VERSION, "Unknown contract")
    meta = manifest["assets"][name]
    check(len(blob) == meta["bytes"] <= MAX_BYTES and digest(blob) == meta["sha256"],
          "Asset length or checksum mismatch")
    with gzip.GzipFile(fileobj=io.BytesIO(blob)) as stream:
        raw = stream.read(MAX_RAW + 1)
    check(len(raw) == meta["uncompressed_bytes"] <= MAX_RAW, "Invalid expanded length")
    payload = json.loads(raw)
    check(set(payload) == {"version", "columns", "rows"} and payload["version"] == VERSION
          and payload["columns"] == meta["columns"] == SCHEMAS[name].split()
          and len(payload["rows"]) == meta["rows"] > 0, "Asset schema mismatch")
    validate(name, payload["rows"], manifest["periods"])
    return payload["rows"]
