"""Fail-closed semantic contract. Only JSON-like requests cross this boundary."""
from dataclasses import dataclass
from datetime import date, timedelta
import re

import analytics_contracts as ac
import portal_data

SALES = {"transactions", "units_sold", "net_sales", "gross_sales", "discounts",
         "average_transaction_value", "sales_contribution_pct"}
EVENT = {"returns", "returned_transactions", "returned_units", "refunds"}
RATES = {"transaction_return_rate_pct", "unit_return_rate_pct", "sales_after_refunds"}
STOCK = {"available_units", "inventory_records", "stockouts", "low_stock", "at_threshold",
         "candidates", "candidate_pct", "gap"}
CUSTOMER = {"registered", "active", "repeat", "single", "repeat_pct", "average_customer_spend",
            "transactions", "net_sales"}
PRODUCT = {"product_id", "category", "supplier_ref"}
SUPPLIER = {"supplier_ref", "country"}
LOCATION = {"warehouse_id", "product_id", "category", "calculated_stock_status"}
TIME = {"day", "week", "month", "quarter", "year"}
# Domain -> metric whitelist, dimensions. Date keys are checked separately.
RULES = {
    "sales": (SALES, {"category", "sales_region"}),
    "customers": (CUSTOMER, {"customer_type", "customer_region"}),
    "products": (SALES | EVENT | RATES | {"products"}, PRODUCT),
    "returns": (EVENT | RATES, PRODUCT | {"return_reason"}),
    "inventory": (STOCK | {"affected_products"}, LOCATION),
    "suppliers": ({"suppliers", "linked_suppliers", "unlinked_suppliers", "products",
                   "supplier_sales", "net_sales", "supplier_exposure"} | STOCK, SUPPLIER),
    "sales_inventory": ({"net_sales", "transactions"} | STOCK, PRODUCT),
    "sales_returns": (SALES | EVENT | RATES, PRODUCT),
}
FIELDS = {"domain", "operation", "metric", "group_by", "filters", "date_basis",
          "start", "end", "sort", "limit", "entities"}
OPS = {"total", "group", "rank", "compare", "trend", "lookup"}
CODES = {"product_id": ("P", 5, 10000), "warehouse_id": ("W", 3, 25),
         "supplier_ref": ("S", 5, 5000)}
CHOICES = {**ac.VALUES, "customer_type": ac.TYPES, "customer_region": ac.REGIONS,
           "calculated_stock_status": {"IN_STOCK", "OUT_OF_STOCK", "LOW_STOCK"},
           "has_stockout": {"yes", "no"}, "linked": {"yes", "no"}}


class QueryError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def ensure(condition, message="Unsupported combination of metric, grouping and filters.",
           code="unsupported"):
    if not condition:
        raise QueryError(code, message)


def strings(values, maximum):
    ensure(type(values) is list and len(values) <= maximum and
           all(type(v) is str and 0 < len(v) <= 64 for v in values)
           and len(set(values)) == len(values), "Invalid or excessive list values.", "invalid")
    return tuple(values)


def validate_value(field, value):
    if field in CODES:
        prefix, size, maximum = CODES[field]
        ok = re.fullmatch(prefix + "[0-9]{" + str(size) + "}", value) and 1 <= int(value[1:]) <= maximum
    else:
        ok = value in CHOICES.get(field, ())
    ensure(ok, "Unknown identifier or filter value.", "invalid_filter")


def reporting_basis(domain, metric):
    if domain == "customers":
        return "customers"
    if domain == "inventory" or domain == "suppliers" and metric in STOCK | {"supplier_exposure"}:
        return "inventory"
    if domain == "sales_inventory":
        return "aligned_sales"
    if domain == "suppliers" and metric not in {"net_sales", "supplier_sales"} or metric == "products":
        return "catalog"
    if domain == "returns" and metric in EVENT:
        return "return_month"
    if domain == "sales_returns" or metric in EVENT | RATES:
        return "cohort"
    return "sale_month" if domain == "products" else "sale_day"


def bounds(raw, basis, periods, adjustable):
    if basis == "catalog":
        ensure("start" not in raw and "end" not in raw, "Catalog counts have no effective dates.")
        return None, None
    if basis == "inventory":
        lo = hi = periods["inventory"]["as_of"]
    else:
        window = periods["returns" if basis == "return_month" else "sales"]
        lo, hi = window["start"], window["end"]
        if basis == "aligned_sales":
            hi = periods["inventory"]["as_of"]
    start, end = raw.get("start", lo), raw.get("end", hi)
    try:
        a, b = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        raise QueryError("invalid_period", "Expected ISO calendar dates.") from None
    ensure(a.isoformat() == start and b.isoformat() == end and lo <= start <= end <= hi,
           "Dates exceed the available reporting period.", "invalid_period")
    if not adjustable:
        ensure((start, end) == (lo, hi), "Only the published full period is available.", "invalid_period")
    if basis in {"return_month", "cohort", "sale_month"}:
        ensure((start == lo or a.day == 1) and (end == hi or (b+timedelta(days=1)).day == 1),
               "This extract supports complete observed months only.", "invalid_period")
    return start, end


@dataclass(frozen=True)
class Request:
    domain: str
    operation: str
    metric: str
    group_by: tuple[str, ...]
    filters: tuple[tuple[str, tuple[str, ...]], ...]
    date_basis: str
    start: str | None
    end: str | None
    sort: str
    limit: int
    entities: tuple[str, ...]


def validate(raw):
    ensure(type(raw) is dict and raw.keys() <= FIELDS, "Unknown request fields.", "invalid")
    domain, op, metric = (raw.get(k) for k in ("domain", "operation", "metric"))
    ensure(all(type(v) is str for v in (domain, op, metric)) and domain in RULES
           and op in OPS and metric in ac.METRICS, "Unknown domain, metric or operation.", "invalid")
    metrics, dims = RULES[domain]
    ensure(metric in metrics)
    default = reporting_basis(domain, metric)
    basis = raw.get("date_basis", default)
    ensure(type(basis) is str and (basis == default or default == "return_month" and basis == "cohort"),
           "The date basis is incompatible with this metric.", "invalid_period")
    if domain == "returns":
        dims = {"category", "return_reason"} if basis == "return_month" else PRODUCT
    limits = ac.LIMITS
    groups = strings(raw.get("group_by", []), limits["max_groups"])
    times = set(groups) & TIME
    ensure(set(groups) <= dims | TIME and (len(times) == 1 if op == "trend" else not times))
    ensure(bool(groups) == (op not in {"total", "lookup"}))
    adjustable = domain in {"sales", "products", "sales_returns", "returns"} and basis != "catalog"
    if times:
        ensure(adjustable and (basis == "sale_day" or not times & {"day", "week"}),
               "Time grain unavailable for this source.")
    filters = raw.get("filters", {})
    flags = {"sales_inventory": {"has_stockout"}, "suppliers": {"linked"}}.get(domain, set())
    ensure(type(filters) is dict and filters.keys() <= dims | flags)
    normalized = {}
    for key, values in filters.items():
        values = strings(values, limits["max_filter_values"])
        ensure(values, "Filters must not be empty.", "invalid_filter")
        for value in values:
            validate_value(key, value)
        normalized[key] = tuple(sorted(values))
    ensure(sum(map(len, normalized.values())) <= limits["max_filter_values"], "Too many filter values.")
    if domain == "customers":
        ensure(len(set(groups) | filters.keys()) <= 1, "Customer partitions cannot be combined.")
    if domain == "inventory" and metric == "candidate_pct":
        ensure("calculated_stock_status" not in set(groups) | filters.keys(),
               "Candidate rates need the complete inventory denominator.")
    if op == "lookup":
        ids = {"products": {"product_id"}, "inventory": {"product_id", "warehouse_id"},
               "suppliers": {"supplier_ref"}}.get(domain)
        ensure(ids and filters.keys() == ids and all(len(v) == 1 for v in normalized.values()),
               "Lookup requires a single product, supplier or warehouse-product pair.")
    entities = strings(raw.get("entities", []), limits["max_compare"])
    if op == "compare":
        ensure(len(groups) == 1 and len(entities) >= 2 and groups[0] not in filters,
               "Compare two to five distinct members of one dimension.")
        for entity in entities:
            validate_value(groups[0], entity)
    else:
        ensure(not entities)
    sort = raw.get("sort", "desc" if op == "rank" else "asc")
    ensure(type(sort) is str and sort in ("asc", "desc"), "Invalid sort direction.", "invalid")
    maximum = {"rank": limits["max_rank"], "trend": limits["max_series_points"],
               "total": 1, "lookup": 1}.get(op, limits["max_rows"])
    limit = raw.get("limit", 5 if op == "rank" else maximum)
    ensure(type(limit) is int and 1 <= limit <= maximum and limit >= len(entities),
           "Invalid result limit.", "limit")
    periods = portal_data.manifest()["periods"]
    start, end = bounds(raw, basis, periods, adjustable)
    return Request(domain, op, metric, groups, tuple(sorted(normalized.items())),
                   basis, start, end, sort, limit, entities)
