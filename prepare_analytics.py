"""Offline only: py -B prepare_analytics.py. No dbt runs, adapter generation or network."""
from collections import defaultdict
from decimal import Decimal
import gzip
import json

import duckdb

import analytics_contracts as contract
from analytics_contracts import check, MIN_CUSTOMERS, ROOT, SCHEMAS
import prepare_portal as portal

# Integer hundredths preserve source rounding; never sum transaction DOUBLEs directly.
SALES = """
    count(*), sum(f.quantity), sum((f.gross_amount * 100)::bigint),
    sum((f.net_amount::decimal(18,2) * 100)::bigint)
"""
RETURNS = """
    count(r.return_id), coalesce(sum(r.return_quantity::integer), 0),
    coalesce(sum((r.refund_amount::decimal(18,2) * 100)::bigint), 0)
"""
TRENDS = f"""
    select f.transaction_date::varchar, f.region, p.category, {SALES}
    from main_gold.fact_sales f join main_gold.dim_product p using(product_id)
    group by 1,2,3 order by 1,2,3
"""
MONTHLY = f"""
    select strftime(f.transaction_date, '%Y-%m'), f.product_id, {SALES}, {RETURNS}
    from main_gold.fact_sales f left join raw.returns r using(transaction_id)
    group by 1,2 order by 1,2
"""
EVENTS = f"""
    select strftime(r.return_date::date, '%Y-%m'), p.category, r.return_reason, {RETURNS}
    from raw.returns r join main_gold.fact_sales f using(transaction_id)
    join main_gold.dim_product p on p.product_id=f.product_id
    group by 1,2,3 order by 1,2,3
"""
PRODUCT = f"""
    with sales as (
        select f.product_id, {SALES},
            countif(f.transaction_date <= ?),
            sum(if(f.transaction_date <= ?, (f.net_amount::decimal(18,2)*100)::bigint, 0))
        from main_gold.fact_sales f group by 1
    ), refunds as (
        select product_id, {RETURNS}
        from raw.returns r group by 1
    ), stock as (
        select product_id, count(*), sum(quantity_on_hand), countif(quantity_on_hand=0),
            countif(quantity_on_hand between 1 and reorder_level),
            countif(quantity_on_hand=reorder_level),
            sum(greatest(reorder_level-quantity_on_hand,0))
        from main_silver.silver_inventory group by 1
    )
    select p.product_id,p.category,p.supplier_id,s.tx,s.units,s.gross,s.net,
        coalesce(r.n,0),coalesce(r.units,0),coalesce(r.refunds,0),
        s.aligned_tx,s.aligned_net,i.* exclude(product_id)
    from main_gold.dim_product p
    join sales s(product_id,tx,units,gross,net,aligned_tx,aligned_net) using(product_id)
    left join refunds r(product_id,n,units,refunds) using(product_id)
    join stock i using(product_id) order by 1
"""
CUSTOMERS = """
    with buyers as (
        select customer_id,count(*) n,sum((net_amount::decimal(18,2)*100)::bigint) amount
        from main_gold.fact_sales group by 1
    )
    select case when grouping(c.customer_type)=0 then 'customer_type'
                when grouping(c.region)=0 then 'customer_region' else 'all' end,
           coalesce(c.customer_type,c.region,'all'),
           count(*),count(b.n),countif(b.n>=2),countif(b.n=1),sum(n),sum(amount)
    from main_gold.dim_customer c left join buyers b using(customer_id)
    group by grouping sets ((), (c.customer_type), (c.region)) order by 1,2
"""


def connect():
    return duckdb.connect(str(portal.DATABASE), read_only=True,
                          config={"enable_external_access": "false", "threads": 2})


def validate_returns(db, cutoff):
    # Fail closed if the current one-completed-return-per-sale contract changes.
    # Gold accepts completed returns with positive quantities <= sold and nonnegative refunds.
    # Additional identity/date checks are release gates, never silent exclusions.
    n, ids, sales, valid = db.execute("""
        select count(*), count(distinct r.return_id), count(distinct r.transaction_id),
          countif(r.return_status='COMPLETED' and trim(r.return_id)<>''
            and r.customer_id=f.customer_id and r.product_id=f.product_id
            and r.customer_id=s.customer_id and r.product_id=s.product_id
            and try_cast(r.return_date as date) between f.transaction_date and ?
            and regexp_full_match(r.return_quantity, '[0-9]+')
            and try_cast(r.return_quantity as integer) between 1 and least(s.quantity,f.quantity)
            and regexp_full_match(r.refund_amount, '[0-9]+([.][0-9]{1,2})?')
            and try_cast(r.refund_amount as decimal(18,2))>=0)
        from raw.returns r left join main_gold.fact_sales f using(transaction_id)
        left join main_silver.silver_sales s using(transaction_id)
    """, [cutoff]).fetchone()
    check(n == ids == sales == valid == 100000, "Return identity, cardinality, date or value failed")
    above = 0
    cursor = db.execute("""
        select r.return_quantity::integer, f.quantity, f.unit_price, f.discount_pct,
               r.refund_amount::decimal(18,2), f.net_amount::decimal(18,2)
        from raw.returns r join main_gold.fact_sales f using(transaction_id)
    """)
    while batch := cursor.fetchmany(4096):
        for qty, sold, price, pct, refund, net in batch:
            # Match generate_returns_data.py's Python round exactly, including half-cent ties.
            expected = round(qty * float(price) * (1 - float(pct)/100), 2)
            check(refund == Decimal(str(expected)), "Refund differs from generator")
            if refund > net:
                check(qty == sold and refund-net == Decimal("0.01"), "Unexpected over-refund")
                above += 1
    return above


def protect_customers(rows):
    """No small groups, cross-tabs or single residuals recoverable from the total."""
    groups = defaultdict(list)
    for row in rows:
        groups[row[0]].append(list(row))
    safe = []
    for dimension in sorted(groups):
        partition = groups[dimension]
        # Withhold the whole slice if a base group or nonbuyer complement is too small.
        if any(min(r[2], r[3]) < MIN_CUSTOMERS or 0 < r[2]-r[3] < MIN_CUSTOMERS for r in partition):
            continue
        # Withhold both complementary measures across every sibling including large ones.
        if any(min(r[4], r[5]) < MIN_CUSTOMERS for r in partition):
            for row in partition:
                row[4:6] = [None, None]
        safe.extend(partition)
    return safe


def supplier_totals(lookup, products):
    totals = {ref: [0] * (1 + len(contract.PERFORMANCE.split())) for ref, _ in lookup}
    check(len(totals) == len(lookup) == 5000, "Supplier lookup key mismatch")
    for _, _, ref, *values in products:
        check(ref in totals, "Unlinked product supplier")
        acc = totals[ref]
        acc[0] += 1
        for i, value in enumerate(values, 1):
            acc[i] += value
    return [[ref, *values] for ref, values in totals.items()]


def sums(rows, offset, width):
    return tuple(sum(row[i] for row in rows) for i in range(offset, offset+width))


def reconcile(db, base, tables):
    sales, returns, inv = (base[k] for k in ("sales", "returns", "inventory"))
    def money(value):
        return int(Decimal(str(value))*100)
    expected = (sales["total_transactions"], sales["total_units_sold"],
                money(sales["gross_revenue"]), money(sales["net_sales_revenue"]))
    refunds = (returns["total_returns"], returns["total_returned_units"],
               money(returns["total_refund_amount"]))
    check(expected == (1000095, 5505424, 27300877906806, 24569450466652), "Sales benchmark")
    check(refunds == (100000, 324694, 1446706495639), "Return benchmark")
    check(sums(tables["sales_trends"], 3, 4) == expected, "Daily sales mismatch")
    check(sums(tables["return_metrics"], 3, 3) == refunds, "Return event mismatch")
    customers = tables["customer_metrics"]
    check(customers[0][:6] == ["all","all",100000,100000,99956,44], "Buyer reconciliation")
    for dim in ("all", "customer_region", "customer_type"):
        rows = [row for row in customers if row[0] == dim]
        check(sums(rows,2,2) == (100000,100000) and sums(rows,6,2) == (expected[0],expected[3]),
              "Customer grain mismatch")
    products = tables["product_performance"]
    monthly = defaultdict(lambda: [0]*7)
    for _, pid, *values in tables["product_monthly"]:
        for i, value in enumerate(values):
            monthly[pid][i] += value
    check(len(products) == len(monthly) == inv["total_products"] == 10000, "Product coverage")
    for row in products:
        check(monthly[row[0]] == list(row[3:10]), "Product sales or return fanout")
        check(row[12] == 25, "Warehouse coverage mismatch")
    aligned = db.execute("""
        select count(*),sum((net_amount::decimal(18,2)*100)::bigint)
        from main_gold.fact_sales where transaction_date<=?
    """, [inv["snapshot_date"]]).fetchone()
    stock = (inv["total_inventory_records"], inv["total_available_units"], inv["out_of_stock_records"],
             inv["low_stock_records"], 473, 1044135)
    check(stock[:4] == (250000,62467085,504,29874) and inv["replenishment_candidates"] == 30378
          and inv["total_warehouses"] == 25, "Inventory benchmark")
    combined = expected + refunds + aligned + stock
    check(sums(products,3,len(combined)) == combined, "Product reconciliation")
    suppliers = tables["supplier_metrics"]
    check(sums(suppliers,1,1+len(combined)) == (10000,)+combined, "Supplier reconciliation")
    check(sum(r[1] == 0 for r in suppliers) == 709, "Supplier coverage")
    return dict(zip(contract.PERFORMANCE.split(), combined, strict=True))


def checked_base(db):
    # Reuse existing offline reconciliation without publishing or touching the adapter.
    existing = portal.build(db)
    for name in contract.BASES:
        raw, expected = (ROOT/name).read_bytes(), existing[name]
        if name.endswith(".gz"):
            check(gzip.decompress(raw) == gzip.decompress(expected), "Stale base extract")
        else:
            check(json.loads(raw) == json.loads(expected), "Stale base snapshot")
    return json.loads(existing[portal.SNAPSHOT])


def build(db):
    check(db.execute("select current_setting('access_mode'), current_setting('enable_external_access')"
                     ).fetchone() == ("read_only", False), "Offline read-only connection required")
    base = checked_base(db)
    periods = base["reporting_periods"]
    cutoff = periods["inventory"]["as_of"]
    check(cutoff == "2026-12-15", "Unexpected inventory snapshot")
    above = validate_returns(db, "2026-12-15")
    lookup = db.execute("select supplier_id, country from raw.suppliers order by 1").fetchall()
    products = db.execute(PRODUCT, [cutoff, cutoff]).fetchall()
    tables = {
        "customer_metrics": protect_customers(db.execute(CUSTOMERS).fetchall()),
        "sales_trends": db.execute(TRENDS).fetchall(),
        "product_performance": products,
        "product_monthly": db.execute(MONTHLY).fetchall(),
        "return_metrics": db.execute(EVENTS).fetchall(),
        "supplier_lookup": lookup,
        "supplier_metrics": supplier_totals(lookup, products),
    }
    totals = reconcile(db, base, tables)
    manifest = {
        "version": contract.VERSION, "periods": periods, "aligned_sales_through": cutoff,
        "money": "Integer hundredths (_100), currency unspecified. Cast Gold DOUBLE net_amount "
                 "to DECIMAL(18,2) per transaction before summation. Source binary rounding remains.",
        "refund_rounding": {"full_refunds_one_cent_above_net": above,
                            "policy": "Verified Python generator rounding. Preserve recorded refunds."},
        "returns": "product_monthly uses sale cohorts. return_metrics uses event month. "
                   "Dates capped on 2026-12-15. Recent cohorts have incomplete observation.",
        "privacy": "Customer totals and separate full-period cuts only. Null means suppressed. "
                   "If a single or repeat cell is below 10, withhold both across that partition. "
                   "Operational product aggregates may be sparse. No customer dimension on these rows.",
        "coverage": "Only observed sales, sale months and return event groups. All suppliers included. "
                    "Zero linked products means no inventory exposure basis. Do not combine grains.",
        "base_sha256": {name: contract.digest((ROOT/name).read_bytes()) for name in contract.BASES},
        "reconciled_totals": totals, "assets": {},
    }
    output = {}
    for name, fields in SCHEMAS.items():
        rows = tables.pop(name)
        contract.validate(name, rows, periods)
        raw = portal.encode(dict(version=contract.VERSION, columns=fields.split(), rows=rows))
        blob = gzip.compress(raw, compresslevel=6, mtime=0)
        check(len(blob) <= contract.MAX_BYTES and len(raw) <= contract.MAX_RAW, "Asset too large")
        check(gzip.decompress(blob) == raw, "Gzip mismatch")
        manifest["assets"][name] = dict(columns=fields.split(), key=fields.split()[:contract.KEYS[name]],
            rows=len(rows), sources=contract.SOURCES[name], bytes=len(blob), uncompressed_bytes=len(raw),
            sha256=contract.digest(blob))
        output[f"portal_assets/{name}.json.gz"] = blob
        del raw, rows
    output["portal_assets/analytics_manifest.json"] = (json.dumps(manifest, indent=2)+"\n").encode()
    return output


if __name__ == "__main__":
    with connect() as connection:
        assets = build(connection)
    portal.publish(assets, ROOT)
    for name, content in assets.items():
        print(name, len(content))
