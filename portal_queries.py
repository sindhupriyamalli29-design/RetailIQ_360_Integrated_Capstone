"""Finite, read-only question grammar over the public retail snapshot."""
import re
from dataclasses import dataclass

from portal_summary import count, number, period, prepare_facts, ratio, require

MAX_INPUT = 200
REGION = r"(north|south|east|west|central)"
SITE = r"(w[0-9]{3})"
SKU = r"(p[0-9]{5})"


class Unsupported(ValueError):
    """Only static, safe hints belong in these messages."""


@dataclass(frozen=True)
class Result:
    text: str
    source: str
    topic: str
    product: str = ""
    warehouse: str = ""


def get_sales_overview(data):
    text = prepare_facts(data)["Sales"]
    return Result(f"{text} Units sold totaled {count(data['sales'], 'total_units_sold'):,}.",
                  "gold_sales_kpis · " + period(data["reporting_periods"]["sales"]), "Sales")


def get_return_metrics(data):
    facts = prepare_facts(data)
    returns = data["returns"]
    text = (f"{facts['Returns']} Returned units totaled {count(returns, 'total_returned_units'):,}. "
            f"Sales after refunds were {number(returns, 'sales_after_refunds'):,.2f}.")
    dates = data["reporting_periods"]
    return Result(text, f"gold_returns_kpis · {period(dates['returns'])} · Sales denominator "
                  f"{period(dates['sales'])}", "Returns")


def regional(data, text):
    return Result(text, "gold_regional_sales · " + period(data["reporting_periods"]["sales"]), "Regions")


def get_regional_ranking(data, metric="sales", region=None):
    overview = prepare_facts(data)["Regions"]
    field = "total_transactions" if metric == "transactions" else "net_sales_revenue"
    ordered = sorted(data["regions"], key=lambda row: (-number(row, field), row["region"]))
    if region:
        row = next((r for r in ordered if r["region"] == region), None)
        if row is None:
            raise Unsupported("Choose North, South, East, West or Central.")
        rank = 1 + sum(r[field] > row[field] for r in ordered)
        return regional(data, f"{region} ranks {rank} of {len(ordered)} by {metric}. "
                        f"Net sales were {row['net_sales_revenue']:,.2f} "
                        f"({row['revenue_contribution_pct']:.2f}% of total sales) across "
                        f"{row['total_transactions']:,} transactions.")
    fmt = ",d" if metric == "transactions" else ",.2f"
    ranking = " · ".join(f"{r['region']} {r[field]:{fmt}}" for r in ordered)
    label = "Transactions" if metric == "transactions" else "Net sales"
    return regional(data, f"{overview}\n\n{label}, highest to lowest — {ranking}.")


def compare_regions(data, first, second):
    prepare_facts(data)
    regions = {r["region"]: r for r in data["regions"]}
    if first == second or first not in regions or second not in regions:
        raise Unsupported("Choose two different regions from North, South, East, West and Central.")
    a, b = regions[first], regions[second]
    def line(row):
        return (f"{row['region']} recorded {row['net_sales_revenue']:,.2f} in net sales "
                f"across {row['total_transactions']:,} transactions.")
    delta = number(a, "net_sales_revenue") - number(b, "net_sales_revenue")
    gap = (f"{first if delta > 0 else second} led by {abs(delta):,.2f} in net sales."
           if delta else "Net sales were equal.")
    return regional(data, f"{line(a)} {line(b)} {gap}")


def inventory(data, text, source="gold_inventory_kpis", **context):
    return Result(text, f"{source} · As of {data['inventory']['snapshot_date']}", "Inventory", **context)


def get_inventory_overview(data):
    text = prepare_facts(data)["Inventory"]
    stock = data["inventory"]
    return inventory(data, f"{text} {count(stock, 'total_warehouses'):,} warehouses hold "
                     f"{count(stock, 'total_available_units'):,} units across "
                     f"{count(stock, 'total_products'):,} products.")


def site_totals(data):
    totals = {}
    fields = ("total_inventory_records", "replenishment_candidates", "out_of_stock_records",
              "low_stock_records", "replenishment_gap")
    for cell in data["inventory_risk_matrix"]:
        site = cell["warehouse_id"]
        require(re.fullmatch(r"W[0-9]{3}", site))
        row = totals.setdefault(site, dict.fromkeys(fields, 0))
        for field in fields:
            row[field] += count(cell, field)
    require(len(totals) == data["inventory"]["total_warehouses"])
    for field in fields[:-1]:
        require(sum(r[field] for r in totals.values()) == data["inventory"][field])
    return totals


def get_warehouse_risk(data, warehouse=None, metric="replenishment_candidates"):
    prepare_facts(data)
    totals = site_totals(data)
    if warehouse is not None and warehouse not in totals:
        raise Unsupported("Use a warehouse in the snapshot, W001 through W025.")
    if warehouse:
        row = totals[warehouse]
        n = row["replenishment_candidates"]
        pct = ratio(100*n, row["total_inventory_records"])
        text = (f"{warehouse} has {n:,} replenishment candidates ({pct:.2f}%), including "
                f"{row['out_of_stock_records']:,} stockouts and {row['low_stock_records']:,} "
                f"low-stock records. The gap to reorder levels totals {row['replenishment_gap']:,} "
                "units. This is not an approved order quantity.")
    else:
        labels = {"replenishment_candidates": "replenishment candidates",
                  "out_of_stock_records": "stockouts", "low_stock_records": "low-stock records"}
        highest = max(r[metric] for r in totals.values())
        leaders = sorted(w for w, r in totals.items() if r[metric] == highest)
        text = (f"Most {labels[metric]} — {', '.join(leaders)} ({highest:,}"
                f"{' each' if len(leaders) > 1 else ''}). Counts represent warehouse-product records.")
    return inventory(data, text, "silver_inventory × dim_product", warehouse=warehouse or "")


def get_stockout_summary(data):
    top = get_warehouse_risk(data, metric="out_of_stock_records")
    return inventory(data, f"Across all sites, {data['inventory']['out_of_stock_records']:,} "
                     f"warehouse-product records have zero stock. {top.text}",
                     "gold_inventory_kpis and silver_inventory")


def get_product_inventory(data, product, warehouse=None):
    prepare_facts(data)
    if not re.fullmatch(r"P[0-9]{5}", product) or not 1 <= int(product[1:]) <= 10000:
        raise Unsupported("Use a product ID from P00001 through P10000.")
    if warehouse is not None and warehouse not in site_totals(data):
        raise Unsupported("Use a warehouse in the snapshot, W001 through W025.")
    # Reuse the heatmap's cached join. No other question reads the compressed assets.
    from portal_heatmap import FILES, load_detail

    frame = load_detail(tuple(p.stat().st_mtime_ns for p in FILES))
    rows = frame[frame.product_id == product]
    require(len(rows) == rows.warehouse_id.nunique() == data["inventory"]["total_warehouses"])
    if warehouse:
        row = rows[rows.warehouse_id == warehouse].iloc[0]
        qty, level = int(row.quantity_on_hand), int(row.reorder_level)
        state = "OUT_OF_STOCK" if qty == 0 else "LOW_STOCK" if qty <= level else "IN_STOCK"
        require(min(qty, level) >= 0 and row.calculated_stock_status == state)
        text = (f"{product} at {warehouse} has {qty:,} units on hand. Reorder level {level:,}, "
                f"gap {max(0, level-qty):,} units, status {state}.")
    else:
        empty = int((rows.quantity_on_hand == 0).sum())
        low = int((rows.quantity_on_hand <= rows.reorder_level).sum())
        text = (f"{product} has {rows.quantity_on_hand.sum():,} units across {len(rows)} warehouses. "
                f"{low} sites are at or below reorder level, including {empty} with zero stock.")
    return inventory(data, text, "silver_inventory × dim_product", product=product,
                     warehouse=warehouse or "")


def query(data, question, previous=None):
    """Full matches only. No partial command execution or user-authored expressions."""
    if not isinstance(question, str) or not 0 < len(question) <= MAX_INPUT or not question.isascii():
        raise Unsupported("Use a short business question in English.")
    q = " ".join(question.lower().split()).rstrip("?.")
    q = re.sub(r"^(?:please )?(?:show me |show |tell me |give me |what is |what are |"
               r"what were |what was |how many |how much )?(?:the |our )?", "", q)
    if re.fullmatch(r"(?:reporting periods?|dates|data coverage|snapshot dates?|sales period|"
                    r"returns period|inventory date|when is the snapshot|what dates does the data cover)", q):
        return Result(prepare_facts(data)["Sources and dates"], "Saved reporting periods", "Dates")
    if re.fullmatch(r"(?:total |overall )?(?:sales(?: overview| revenue)?|net sales(?: revenue)?|"
                    r"gross revenue|revenue|transactions|units sold|average transaction value|discounts)", q):
        return get_sales_overview(data)
    if re.fullmatch(r"(?:total |transaction )?(?:returns(?: overview)?|return (?:rate|metrics)|"
                    r"refunds?|refund amount|sales after refunds|returned units)", q):
        return get_return_metrics(data)
    if re.fullmatch(r"(?:inventory(?: overview| risk)?|stock levels|replenishment candidates|"
                    r"low stock records|warehouses|inventory records|products need replenishment|"
                    r"inventory records need replenishment|replenishment candidates are there)", q):
        return get_inventory_overview(data)
    if re.fullmatch(r"(?:stockouts?(?: summary)?|stock outs|items are out of stock|stockouts are there)", q):
        return get_stockout_summary(data)
    m = re.fullmatch(r"(?:rank regions by |which region (?:has|had|generated|recorded) "
                     r"(?:the )?(?:highest|most) |regional )(?:net )?"
                     r"(sales|revenue|transactions|transaction count)(?: ranking)?", q)
    if m:
        return get_regional_ranking(data, "transactions" if "transaction" in m[1] else "sales")
    if q in ("regional ranking", "which region performed best", "top region by sales"):
        return get_regional_ranking(data)
    m = re.fullmatch(rf"(?:net )?(sales|transactions) (?:in|for) {REGION}", q)
    if m:
        return get_regional_ranking(data, m[1], m[2].title())
    m = re.fullmatch(rf"what about {REGION}", q)
    if m and previous and previous.topic in ("Sales", "Regions"):
        return get_regional_ranking(data, region=m[1].title())
    m = re.fullmatch(rf"(?:compare (?:sales (?:in|between) )?)?{REGION} (?:and|with|vs|versus|to) {REGION}(?: sales)?", q)
    if m:
        return compare_regions(data, m[1].title(), m[2].title())
    if re.fullmatch(r"which warehouse (?:has|had) (?:the )?most stockouts", q):
        return get_stockout_summary(data)
    if re.fullmatch(r"(?:warehouse risk|which warehouse (?:has|had) (?:the )?(?:most|highest) "
                    r"(?:replenishment candidates|candidates|inventory risk|low stock records))", q):
        metric = "low_stock_records" if "low stock" in q else "replenishment_candidates"
        return get_warehouse_risk(data, metric=metric)
    m = re.fullmatch(r"(?:(?:stock(?: is available)?|inventory|stock level|quantity|stock status) "
                     rf"(?:of |for )?)?(?:product )?{SKU}(?: (?:(?:at|in|for) )?(?:warehouse )?{SITE})?", q)
    if m:
        return get_product_inventory(data, m[1].upper(), m[2].upper() if m[2] else None)
    m = re.fullmatch(rf"(?:warehouse )?{SITE} (?:product )?{SKU}", q)
    if m:
        return get_product_inventory(data, m[2].upper(), m[1].upper())
    m = re.fullmatch(rf"what about {SITE}", q)
    if m and previous and previous.product:
        return get_product_inventory(data, previous.product, m[1].upper())
    m = re.fullmatch(r"(?:(?:warehouse risk|risk|inventory(?: risk)?|stockouts(?: are there)?|"
                     r"replenishment candidates|low stock|replenishment gap) (?:(?:at|in|for) )?|"
                     rf"what about )?(?:warehouse )?{SITE}(?: risk| stockouts| inventory)?", q)
    if m:
        return get_warehouse_risk(data, m[1].upper())
    raise Unsupported("I can answer snapshot questions only. Try a suggested question, two different "
                      "regions, or a product and warehouse such as P09512 at W006.")


# Structured analytics entry point independent of the legacy conversational grammar.
_MONEY = {"net_sales", "gross_sales", "discounts", "average_transaction_value",
          "refunds", "sales_after_refunds", "supplier_sales", "average_customer_spend"}
_STOCK_FIELDS = ("inventory_records", "available_units", "stockouts", "low_stock", "at_threshold", "gap")


def _source_rows(req, load):
    """Yield a single compatible grain. All enrichments are many-to-one lookups."""
    from portal_semantics import TIME

    filters = dict(req.filters)
    dims = set(req.group_by) | filters.keys()
    if req.domain == "customers":
        dimension = next(iter(dims), "all")
        for row in load("customer_metrics"):
            if row.dimension == dimension:
                yield {**row._asdict(), dimension: row.segment}
    elif req.domain == "sales":
        for row in load("sales_trends"):
            if req.start <= row.sale_day <= req.end:
                yield row._asdict()
    elif req.date_basis == "return_month":
        for row in load("return_metrics"):
            if req.start[:7] <= row.return_month <= req.end[:7]:
                yield row._asdict()
    elif req.domain == "suppliers":
        countries = {r.supplier_ref: r.country for r in load("supplier_lookup")}
        for row in load("supplier_metrics"):
            yield {**row._asdict(), "country": countries[row.supplier_ref],
                   "linked": "yes" if row.products else "no",
                   "suppliers": 1, "linked_suppliers": int(row.products > 0),
                   "unlinked_suppliers": int(row.products == 0)}
    elif req.domain == "inventory":
        if not dims & {"warehouse_id", "calculated_stock_status"}:
            for row in load("product_performance"):
                yield row._asdict()
            return
        categories = {p.product_id: p.category for p in load("product_performance")}
        for row in load("inventory_snapshot"):
            if "warehouse_id" in filters and row.warehouse_id not in filters["warehouse_id"]:
                continue
            if "product_id" in filters and row.product_id not in filters["product_id"]:
                continue
            qty, level = row.quantity_on_hand, row.reorder_level
            yield dict(warehouse_id=row.warehouse_id, product_id=row.product_id,
                       category=categories[row.product_id], calculated_stock_status=row.calculated_stock_status,
                       inventory_records=1, available_units=qty, reorder_level=level,
                       stockouts=int(qty == 0), low_stock=int(0 < qty <= level),
                       at_threshold=int(qty == level), gap=max(level-qty, 0))
    else:
        products = load("product_performance")
        if req.domain == "sales_inventory":
            for row in products:
                yield {**row._asdict(), "net_100": row.aligned_net_100,
                       "transactions": row.aligned_transactions,
                       "has_stockout": "yes" if row.stockouts else "no"}
            return
        # Overall product and cohort requests can skip the large monthly partition.
        from portal_data import manifest
        sales = manifest()["periods"]["sales"]
        monthly = req.date_basis != "catalog" and (
            bool(dims & TIME) or (req.start, req.end) != (sales["start"], sales["end"]))
        if monthly:
            lookup = {p.product_id: p for p in products}
            for row in load("product_monthly"):
                if not req.start[:7] <= row.sale_month <= req.end[:7]:
                    continue
                if "product_id" in filters and row.product_id not in filters["product_id"]:
                    continue
                master = lookup[row.product_id]
                yield {**row._asdict(), "category": master.category, "supplier_ref": master.supplier_ref}
        else:
            for row in products:
                yield {**row._asdict(), "products": 1}


def _dimension(row, key):
    from datetime import date, timedelta

    if key in row:
        return row[key]
    stamp = row.get("sale_day") or row.get("sale_month") or row["return_month"]
    if key == "week":
        day = date.fromisoformat(stamp)
        return (day - timedelta(days=day.weekday())).isoformat()
    if key == "quarter":
        return f"{stamp[:4]}-Q{(int(stamp[5:7])-1)//3+1}"
    return stamp[:{"day": 10, "month": 7, "year": 4}[key]]


def _aggregate(req, rows):
    from portal_semantics import ensure

    filters = dict(req.filters)
    if req.entities:
        filters[req.group_by[0]] = req.entities
    groups = {}
    for row in rows:
        if any(row[field] not in allowed for field, allowed in filters.items()):
            continue
        key = tuple(_dimension(row, field) for field in req.group_by)
        if key not in groups:
            ensure(req.operation == "rank" or len(groups) < req.limit,
                   "Too many results. Narrow filters, use a coarser time grain or request a ranking.", "limit")
            groups[key] = {}
        totals = groups[key]
        for field, value in row.items():
            if value is None:
                totals[field] = None
            elif type(value) is int and totals.get(field, 0) is not None:
                totals[field] = totals.get(field, 0) + value
        if req.metric == "affected_products" and row["low_stock"] + row["stockouts"]:
            totals.setdefault("affected", set()).add(row["product_id"])
        if req.operation == "lookup":
            for field in ("warehouse_id", "product_id", "supplier_ref", "country", "category",
                          "calculated_stock_status"):
                if field in row:
                    totals[field] = row[field]
    ensure(groups, "No observed records match this selection.", "no_data")
    if req.entities:
        ensure(len(groups) == len(req.entities), "Missing comparison records.", "no_data")
    return groups


def _measure(metric, totals, denominator):
    from decimal import Decimal
    from portal_semantics import ensure

    aliases = {"net_sales": "net_100", "supplier_sales": "net_100", "gross_sales": "gross_100",
               "refunds": "refunds_100", "returned_transactions": "returns"}
    rates = {"candidate_pct": ("candidates", "inventory_records"),
             "transaction_return_rate_pct": ("returns", "transactions"),
             "unit_return_rate_pct": ("returned_units", "units_sold"),
             "repeat_pct": ("repeat", "active")}
    if "stockouts" in totals:
        totals["candidates"] = totals["stockouts"] + totals["low_stock"]
    if metric == "affected_products":
        return len(totals.get("affected", ()))
    if metric == "supplier_exposure":
        return totals["candidates"]
    if metric in rates:
        top, bottom = rates[metric]
        if totals[top] is None:
            return None
        ensure(totals[bottom] > 0, "No eligible denominator.", "no_data")
        return Decimal(100 * totals[top]) / totals[bottom]
    if metric == "sales_contribution_pct":
        ensure(denominator > 0, "No eligible sales denominator.", "no_data")
        return Decimal(100 * totals["net_100"]) / denominator
    if metric in ("average_transaction_value", "average_customer_spend"):
        n = totals["active" if metric == "average_customer_spend" else "transactions"]
        ensure(n > 0, "No eligible denominator.", "no_data")
        return Decimal(totals["net_100"]) / (100*n)
    if metric == "discounts":
        return Decimal(totals["gross_100"] - totals["net_100"]) / 100
    if metric == "sales_after_refunds":
        return Decimal(totals["net_100"] - totals["refunds_100"]) / 100
    value = totals[aliases.get(metric, metric)]
    return Decimal(value) / 100 if metric in _MONEY else value


def _formatted(value):
    from decimal import Decimal, ROUND_HALF_UP

    if isinstance(value, Decimal):
        return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), ".2f")
    return value


def _details(req, totals):
    details = {}
    if req.operation == "lookup":
        for field in ("warehouse_id", "product_id", "category", "supplier_ref", "country",
                      "available_units", "reorder_level", "gap", "calculated_stock_status"):
            if field in totals and (field not in ("available_units", "gap") or req.domain == "inventory"):
                details[field] = totals[field]
    if req.domain == "sales_returns" or (req.operation == "lookup" and req.domain == "products"
                                        and req.date_basis != "catalog"):
        details.update(transactions=totals["transactions"], units_sold=totals["units_sold"],
                       net_sales=_formatted(_measure("net_sales", totals, 0)))
        if req.date_basis == "cohort":
            details.update(returns=totals["returns"], returned_units=totals["returned_units"],
                           refunds=_formatted(_measure("refunds", totals, 0)))
    if req.domain == "sales_inventory":
        details.update(net_sales=_formatted(_measure("net_sales", totals, 0)),
                       transactions=totals["transactions"])
    if req.domain == "sales_inventory" or req.domain == "suppliers" and req.date_basis == "inventory":
        details.update({field: totals[field] for field in _STOCK_FIELDS})
        details["candidates"] = totals["stockouts"] + totals["low_stock"]
    return details


def _limitations(req):
    notes = []
    if req.domain in ("sales_inventory", "inventory") or req.date_basis == "inventory":
        notes.append("One inventory snapshot. Gaps are not approved orders. Counts are site-product records.")
    if req.domain == "sales_inventory":
        notes.append("Company sales through the snapshot only. No warehouse revenue or lost-sales estimate.")
    if req.domain == "suppliers" or "supplier_ref" in req.group_by:
        notes.append("Assigned products only. Exposure does not establish supplier fault or reliability.")
    if req.domain == "customers":
        notes.append("Full-period distinct counts. Customer region is the master region. WITHHELD is not zero.")
    if req.date_basis in ("cohort", "return_month"):
        notes.append("Returns observed through 2026-12-15. Dates are capped and recent cohorts are incomplete.")
    if req.date_basis == "cohort":
        notes.append("Return metrics use original sale dates and matched completed returns.")
    if req.date_basis == "return_month":
        notes.append("Return event months only. No sale-cohort denominator.")
    if req.metric == "sales_contribution_pct":
        notes.append("Percentage of the filtered population before ranking.")
    if req.operation == "trend":
        notes.append("Observed buckets only. Boundary buckets may be partial. Weeks start Monday.")
    if req.metric == "supplier_exposure":
        notes.append("Value counts linked candidates. Details include stockouts, low stock and gap.")
    return notes


def _execute_validated(req):
    import portal_data
    import analytics_contracts as ac
    from portal_semantics import ensure

    sources = []

    def load(name):
        sources.append(portal_data.FILES[name])
        return portal_data.load(name)

    groups = _aggregate(req, _source_rows(req, load))
    denominator = sum(t.get("net_100", 0) for t in groups.values())
    measured = [(key, _measure(req.metric, totals, denominator)) for key, totals in groups.items()]
    suppressed = any(value is None for _, value in measured)
    if req.operation == "rank":
        ensure(not suppressed, "Withheld customer groups cannot be ranked.", "withheld")
        # Sort using unrounded values. Resolve ties by ascending dimension keys.
        measured.sort(key=lambda x: x[0])
        measured.sort(key=lambda x: x[1], reverse=req.sort == "desc")
    else:
        measured.sort(key=lambda x: x[0], reverse=req.sort == "desc")
    rows = []
    last, rank = None, 0
    for index, (key, value) in enumerate(measured[:req.limit], 1):
        row = dict(zip(req.group_by, key))
        row.update(_details(req, groups[key]))
        row.update(value=_formatted(value), status="WITHHELD" if value is None else "OK")
        if req.operation == "rank":
            if value != last:
                rank = index
            row["rank"] = rank
            last = value
        rows.append(row)
    unit = "amount" if req.metric in _MONEY else "percent" if req.metric.endswith("_pct") else "count"
    if req.metric in {"units_sold", "returned_units", "available_units", "gap"}:
        unit = "units"
    if req.metric in _MONEY:
        unit = "amount (currency unspecified)"
    return dict(domain=req.domain, operation=req.operation, metric=req.metric, group_by=list(req.group_by),
                filters={k: list(v) for k,v in req.filters}, entities=list(req.entities),
                sort=req.sort, limit=req.limit, rows=rows, matched_groups=len(groups),
                definition=ac.METRICS[req.metric], unit=unit, sources=sources,
                period={"start": req.start, "end": req.end, "basis": req.date_basis},
                snapshot_version=ac.VERSION, limitations=_limitations(req), withheld=suppressed)


def execute_query(request):
    """Validate a plain request and return JSON-safe results or raise a typed QueryError."""
    from portal_data import AssetError
    from portal_semantics import QueryError, validate

    try:
        return _execute_validated(validate(request))
    except AssetError:
        raise QueryError("snapshot_unavailable", "Analytical snapshot verification failed.") from None
