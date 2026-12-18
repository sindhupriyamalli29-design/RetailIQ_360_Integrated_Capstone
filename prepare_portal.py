"""Offline portal build. Use --snapshot-only to leave the Gemini adapter untouched."""
import argparse
import gzip
import json
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from uuid import uuid4

import duckdb

ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "data/retailiq.duckdb"
INVENTORY = "portal_assets/inventory_snapshot.json.gz"
PRODUCTS = "portal_assets/products.json.gz"
SNAPSHOT = "portal_snapshot.json"
STOCK_FIELDS = "warehouse_id product_id quantity_on_hand reorder_level calculated_stock_status".split()
PRODUCT_FIELDS = "product_id product_name category".split()
CATEGORIES = {"Electronics", "Furniture", "Accessories", "Appliances", "Office Supplies"}
REGIONS = {"North", "South", "East", "West", "Central"}
SALES = """total_transactions unique_customers unique_products total_units_sold
gross_revenue net_sales_revenue total_discount_amount average_transaction_value""".split()
RETURNS = """total_transactions total_returns returned_transactions total_returned_units
total_refund_amount transaction_return_rate_pct sales_after_discounts sales_after_refunds""".split()
STOCK = """snapshot_date total_inventory_records total_products total_warehouses
total_available_units total_inventory_value in_stock_records low_stock_records
out_of_stock_records replenishment_candidates replenishment_candidate_pct""".split()
MONEY = set(SALES[4:] + RETURNS[4:] + [
    "total_inventory_value", "replenishment_candidate_pct", "revenue_contribution_pct"])
CENT = Decimal("0.01")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def rounded(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def gold(db, model, fields):
    # Explicit projection prevents new upstream columns from leaking into public data.
    result = []
    for row in db.execute(f"SELECT {','.join(fields)} FROM main_gold.{model}").fetchall():
        record = dict(zip(fields, row, strict=True))
        for field, value in record.items():
            if field == "snapshot_date":
                check(type(value) is date, "Invalid snapshot date")
                record[field] = value.isoformat()
            elif field == "region":
                check(value in REGIONS, "Unknown region")
            elif field in MONEY:
                amount = Decimal(str(value))
                check(amount.is_finite() and amount == rounded(amount), f"Invalid precision: {field}")
                record[field] = float(amount)
                check(Decimal(str(record[field])) == amount, f"JSON precision loss: {field}")
            else:
                check(type(value) is int and 0 <= value < 2**53, f"Invalid count: {field}")
        result.append(record)
    return result


def verify(record, fields, values):
    for key, actual in zip(fields, values, strict=True):
        expected = record[key]
        if key in MONEY:
            expected, actual = Decimal(str(expected)), rounded(actual)
        check(expected == actual, f"Reconciliation failed: {key}")


def business_totals(db):
    sales, = gold(db, "gold_sales_kpis", SALES)
    returns, = gold(db, "gold_returns_kpis", RETURNS)
    regions = gold(db, "gold_regional_sales", ["region", *SALES, "revenue_contribution_pct"])
    regions.sort(key=lambda r: r["region"])
    check(len(regions) == 5 and {r["region"] for r in regions} == REGIONS, "Region coverage")
    total = Decimal(str(sales["net_sales_revenue"]))
    count = sales["total_transactions"]
    for model in ("main_silver.silver_sales", "main_gold.fact_sales"):
        groups = db.execute(f"""
            SELECT region, count(*), count(distinct customer_id), count(distinct product_id),
                   sum(quantity), sum(gross_amount::decimal(20,2)), sum(net_amount::decimal(20,2)),
                   min(transaction_date), max(transaction_date)
            FROM {model} GROUP BY GROUPING SETS ((), (region)) ORDER BY region NULLS FIRST
        """).fetchall()
        for record, row in zip([sales, *regions], groups, strict=True):
            region, n, customers, products, units, gross, net, start, end = row
            check(region == record.get("region"), "Sales grouping mismatch")
            verify(record, SALES, [n, customers, products, units, gross, net, gross-net, net/n])
            if region is not None:
                verify(record, ["revenue_contribution_pct"], [100*net/total])
            elif model == "main_silver.silver_sales":
                period = {"start": start.isoformat(), "end": end.isoformat()}
            else:
                check(period == {"start": start.isoformat(), "end": end.isoformat()}, "Sales dates")
    # Use the same completed-return population as gold_returns_kpis, including its sales join.
    n, tx, units, refunds, start, end, dated = db.execute("""
        SELECT count(*), count(distinct r.transaction_id), sum(r.return_quantity::integer),
               sum(r.refund_amount::decimal(18,2)), min(return_date::date),
               max(return_date::date), count(return_date)
        FROM raw.returns r JOIN main_silver.silver_sales s USING(transaction_id)
        WHERE return_status='COMPLETED' AND try_cast(return_quantity as integer) BETWEEN 1 AND s.quantity
              AND r.refund_amount::decimal(18,2) >= 0
    """).fetchone()
    check(n == dated, "Missing return dates")
    verify(returns, RETURNS, [count, n, tx, units, refunds, Decimal(100)*tx/count, total, total-refunds])
    return sales, regions, returns, {"sales": period,
                                    "returns": {"start": start.isoformat(), "end": end.isoformat()}}


def status(qty, level):
    if qty == 0:
        return "OUT_OF_STOCK"
    return "LOW_STOCK" if qty <= level else "IN_STOCK"


def validate_product(row, index):
    pid, name, category = row
    check(pid == f"P{index:05d}" and name == f"Product_{index:05d}" and category in CATEGORIES,
          "Unexpected product identifier, label or category")


def inventory_totals(db):
    inventory, = gold(db, "gold_inventory_kpis", STOCK)
    day, days, n, products, sites, units, value, healthy, low, out = db.execute("""
        SELECT min(snapshot_date), count(distinct snapshot_date), count(*),
               count(distinct product_id), count(distinct warehouse_id), sum(quantity_on_hand),
               sum(quantity_on_hand * unit_cost), countif(calculated_stock_status='IN_STOCK'),
               countif(calculated_stock_status='LOW_STOCK'),
               countif(calculated_stock_status='OUT_OF_STOCK')
        FROM main_silver.silver_inventory
    """).fetchone()
    check((days, n, products, sites) == (1, 250000, 10000, 25), "Unexpected inventory coverage")
    verify(inventory, STOCK, [day.isoformat(), n, products, sites, units, value, healthy, low,
                              out, low+out, Decimal(100)*(low+out)/n])
    inventory["snapshot"] = inventory["snapshot_date"]
    return inventory


def extract_inventory(db, inventory):
    products = db.execute("""
        SELECT product_id, product_name, category FROM main_gold.dim_product ORDER BY product_id
    """).fetchall()
    check(len(products) == inventory["total_products"], "Product coverage")
    for index, row in enumerate(products, 1):
        validate_product(row, index)
    stocks = db.execute("""
        SELECT warehouse_id, product_id, quantity_on_hand, reorder_level, calculated_stock_status
        FROM main_silver.silver_inventory ORDER BY warehouse_id, product_id
    """).fetchall()
    # Ordered Cartesian coverage checks every pair exactly once without a large set.
    counts = defaultdict(Counter)
    item = None
    for index, (warehouse, pid, qty, level, state) in enumerate(stocks):
        site, product = divmod(index, len(products))
        check(warehouse == f"W{site+1:03d}" and pid == products[product][0], "Missing or duplicate pair")
        check(type(qty) is int and type(level) is int and min(qty, level) >= 0
              and state == status(qty, level), "Invalid stock quantity or dbt classification")
        cell = counts[warehouse, products[product][2]]
        cell[state] += 1
        cell["gap"] += max(level-qty, 0)
        cell["threshold"] += qty == level
        if (warehouse, pid) == ("W006", "P09512"):
            item = dict(zip(STOCK_FIELDS[:4], (warehouse, pid, qty, level)))
    check(item and (item["quantity_on_hand"], item["reorder_level"]) == (500, 74), "Demo baseline")
    matrix = []
    candidates = Counter()
    for (warehouse, category), cell in sorted(counts.items()):
        low, out = cell["LOW_STOCK"], cell["OUT_OF_STOCK"]
        candidates[warehouse] += low + out
        matrix.append(dict(warehouse_id=warehouse, category=category,
                           total_inventory_records=cell["IN_STOCK"]+low+out,
                           in_stock_records=cell["IN_STOCK"], low_stock_records=low,
                           out_of_stock_records=out, replenishment_candidates=low+out,
                           at_reorder_level=cell["threshold"], replenishment_gap=cell["gap"]))
    check(len(matrix) == 125, "Incomplete warehouse/category matrix")
    for field in ("total_inventory_records", "in_stock_records", "low_stock_records",
                  "out_of_stock_records", "replenishment_candidates"):
        check(sum(row[field] for row in matrix) == inventory[field], f"Matrix mismatch: {field}")
    sites = [dict(warehouse_id=w, candidates=candidates[w]) for w in sorted(candidates)]
    return stocks, products, matrix, sites, item


def encode(data):
    return json.dumps(data, allow_nan=False, separators=(",", ":")).encode("ascii")


def compressed(fields, rows):
    # Store column names once. A fixed timestamp makes repeated builds reproducible.
    payload = encode({"columns": fields, "rows": rows})
    blob = gzip.compress(payload, compresslevel=9, mtime=0)
    check(gzip.decompress(blob) == payload, "Compressed snapshot mismatch")
    return blob


def build(db):
    sales, regions, returns, periods = business_totals(db)
    inventory = inventory_totals(db)
    stocks, products, matrix, sites, item = extract_inventory(db, inventory)
    periods["inventory"] = {"as_of": inventory["snapshot"]}
    data = dict(sales=sales, returns=returns, inventory=inventory, regions=regions,
                warehouses=sites, item=item, reporting_periods=periods, inventory_risk_matrix=matrix)
    assets = {INVENTORY: compressed(STOCK_FIELDS, stocks),
              PRODUCTS: compressed(PRODUCT_FIELDS, products), SNAPSHOT: encode(data) + b"\n"}
    check(json.loads(assets[SNAPSHOT]) == data, "JSON round-trip failure")
    for name, limit in ((INVENTORY, 2500000), (PRODUCTS, 150000), (SNAPSHOT, 65000)):
        check(0 < len(assets[name]) <= limit, f"Unexpected deployment size: {name}")
    return assets


def publish(assets, root):
    # Stage beside each target so Windows inherits project permissions.
    staged = {}
    try:
        for name, content in assets.items():
            target = root / name
            target.parent.mkdir(exist_ok=True)
            temp = target.with_suffix(f".{uuid4().hex}.tmp")
            with temp.open("xb") as stream:
                staged[target] = temp
                stream.write(content)
        for target, temp in staged.items():
            temp.replace(target)
    finally:
        for temp in staged.values():
            temp.unlink(missing_ok=True)


def generate_adapter():
    # Keep desktop dialogs and warehouse imports outside the hosted runtime.
    source = (ROOT / 'ai_inventory_advisor.py').read_text(encoding='utf8')
    body = source[source.index('    records ='):source.index('if __name__')].rstrip()
    assert body.count('get_api_key()') == 1
    body = body.replace('get_api_key()', 'key').replace('model="gemini-3.5-flash-lite"', 'model=model')
    header = '''"""Generated by prepare_portal.py from ai_inventory_advisor.py."""
import json
from google import genai
from google.genai import types


def recommend(risks, key, model):
'''
    (ROOT / 'portal_gemini.py').write_text(header + body + '\n', encoding='utf8')


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot-only", action="store_true", help="Skip desktop adapter regeneration")
    args = parser.parse_args()
    with duckdb.connect(str(DATABASE), read_only=True) as connection:
        assets = build(connection)
    publish(assets, ROOT)
    if not args.snapshot_only:
        generate_adapter()
    for path, content in assets.items():
        print(f"{path}: {len(content):,} bytes")
