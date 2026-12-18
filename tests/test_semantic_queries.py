"""Offline checks of public analytics. No model or operational database required."""
import json
import unittest
from unittest.mock import patch

import portal_data as data
from portal_queries import execute_query
from portal_semantics import QueryError


def run(domain, metric, operation="total", **kwargs):
    return execute_query(dict(domain=domain, operation=operation, metric=metric, **kwargs))


def value(*args, **kwargs):
    return run(*args, **kwargs)["rows"][0]["value"]


class Semantics(unittest.TestCase):
    def test_money(self):
        for metric, expected in dict(net_sales="245694504666.52", gross_sales="273008779068.06",
                                     discounts="27314274401.54", units_sold=5505424,
                                     transactions=1000095).items():
            self.assertEqual(value("sales", metric), expected)
        self.assertEqual(value("sales", "net_sales", start="2026-01-01", end="2026-03-31"),
                         "31018357895.93")

    def test_grains(self):
        for grain, count in [("day", 90), ("month", 3), ("quarter", 1), ("year", 1)]:
            rows = run("sales", "transactions", "trend", group_by=[grain],
                       start="2026-01-01", end="2026-03-31")["rows"]
            self.assertEqual(len(rows), count)
            self.assertEqual(sum(r["value"] for r in rows), 125720)

    def test_partitions(self):
        cases = [
            ("sales", "transactions", "sales_region", ["East", "North"], 1000095),
            ("customers", "active", "customer_type", ["Corporate", "Retail"], 100000),
            ("products", "products", "category", ["Electronics", "Furniture"], 10000),
            ("returns", "returns", "return_reason", ["Wrong Item", "Quality Issue"], 100000),
            ("inventory", "stockouts", "category", ["Electronics", "Furniture"], 504),
            ("suppliers", "suppliers", "country", ["India", "USA"], 5000),
        ]
        for domain, metric, field, pair, expected in cases:
            with self.subTest(domain=domain):
                def rows(op, **kwargs):
                    return run(domain, metric, op, group_by=[field], **kwargs)["rows"]
                groups = {r[field]: r["value"] for r in rows("group")}
                self.assertEqual(sum(groups.values()), expected)
                self.assertEqual(rows("rank", limit=1)[0]["value"], max(groups.values()))
                compared = rows("compare", entities=pair)
                self.assertEqual({r[field]: r["value"] for r in compared}, {k: groups[k] for k in pair})
                self.assertEqual(value(domain, metric, filters={field: pair}), sum(groups[k] for k in pair))

    def test_regions_and_privacy(self):
        self.assertEqual(value("sales", "transactions", filters={"sales_region": ["East"]}), 200307)
        self.assertEqual(value("customers", "registered", filters={"customer_region": ["East"]}), 19941)
        self.assertEqual(value("customers", "repeat"), 99956)
        self.assertEqual(value("customers", "single"), 44)
        for metric in ["repeat", "single", "repeat_pct"]:
            result = run("customers", metric, filters={"customer_region": ["East"]})
            self.assertTrue(result["withheld"])
            self.assertEqual(result["rows"], [{"value": None, "status": "WITHHELD"}])
        with self.assertRaises(QueryError):
            run("customers", "repeat", "rank", group_by=["customer_region"])

    def test_products(self):
        filters = {"product_id": ["P09512"]}
        result = run("products", "net_sales", "lookup", filters=filters,
                     start="2026-01-01", end="2026-01-31")
        self.assertEqual(result["rows"][0]["value"], "276805.66")
        self.assertIn("supplier_ref", result["rows"][0])
        series = run("products", "net_sales", "trend", group_by=["month"], filters=filters)
        self.assertEqual(dict((r["month"], r["value"]) for r in series["rows"])["2026-01"], "276805.66")
        self.assertEqual(value("products", "net_sales", "rank", group_by=["category"]), "50102147651.09")

    def test_returns(self):
        self.assertEqual(value("returns", "unit_return_rate_pct"), "5.90")
        self.assertEqual(value("returns", "transaction_return_rate_pct"), "10.00")
        event = run("returns", "returns", "trend", group_by=["month"])
        cohort = run("returns", "returns", "trend", group_by=["month"], date_basis="cohort")
        self.assertNotEqual(event["rows"], cohort["rows"])
        for result, end in [(event, "2026-12-15"), (cohort, "2026-12-16")]:
            self.assertEqual(result["period"]["end"], end)
            self.assertEqual(sum(r["value"] for r in result["rows"]), 100000)

    def test_stock(self):
        self.assertEqual(value("inventory", "candidate_pct"), "12.15")
        self.assertEqual(value("inventory", "at_threshold"), 473)
        equal = [r for r in data.load("inventory_snapshot") if r.quantity_on_hand == r.reorder_level]
        self.assertEqual(len(equal), 473)
        self.assertTrue(all(r.calculated_stock_status == "LOW_STOCK" for r in equal))
        def lookup(site, sku):
            return run("inventory", "gap", "lookup", filters={
                "warehouse_id": [site], "product_id": [sku]})["rows"][0]
        self.assertEqual(lookup(equal[0].warehouse_id, equal[0].product_id)["value"], 0)
        row = lookup("W006", "P09512")
        self.assertEqual((row["available_units"], row["reorder_level"]), (500, 74))
        self.assertEqual(value("inventory", "affected_products",
                               filters={"calculated_stock_status": ["OUT_OF_STOCK"]}), 495)
        self.assertEqual(value("inventory", "stockouts", "rank", group_by=["warehouse_id"]), 34)

    def test_suppliers(self):
        self.assertEqual(value("suppliers", "linked_suppliers"), 4291)
        self.assertEqual(value("suppliers", "suppliers", filters={"linked": ["no"]}), 709)
        self.assertEqual(value("suppliers", "products"), 10000)

    def test_invalid(self):
        for options in [dict(sql="select 1"), dict(metric=[]), dict(metric="profit"),
                        dict(start="2024-12-31"), dict(end=False), dict(limit=True),
                        dict(sort="random"), dict(filters={"sales_region": ["../"]}),
                        dict(operation="rank", group_by=["category"], limit=21),
                        dict(operation="group", group_by=["category"], limit=101),
                        dict(operation="trend", group_by=["day"]),
                        dict(operation="trend", group_by=["month", "category", "sales_region"]),
                        dict(operation="compare", group_by=["category"], entities=list("123456"))]:
            with self.assertRaises(QueryError):
                execute_query({**dict(domain="sales", operation="total", metric="transactions"), **options})
        for domain, metric, kwargs in [
            ("customers", "active", dict(start="2025-02-01")),
            ("customers", "repeat", dict(filters={"customer_type": ["Retail"], "customer_region": ["East"]})),
            ("products", "units_sold", dict(start="2025-01-02")),
            ("products", "products", dict(filters={"product_id": [f"P{i:05}" for i in range(1,12)]})),
            ("returns", "unit_return_rate_pct", dict(date_basis="return_month")),
            ("inventory", "stockouts", dict(filters={"warehouse_id": ["W026"]})),
            ("inventory", "candidate_pct", dict(filters={"calculated_stock_status": ["LOW_STOCK"]})),
        ]:
            with self.assertRaises(QueryError):
                run(domain, metric, **kwargs)

    def test_release(self):
        original = data._read
        for name in ["analytics_manifest.json", "sales_trends.json.gz"]:
            def corrupted(filename, limit):
                blob = original(filename, limit)
                if filename != name:
                    return blob
                if filename.endswith(".json"):
                    return json.dumps({**json.loads(blob), "version": "999"}).encode()
                return blob[:-1]
            with patch.object(data, "_read", corrupted), self.assertRaises(QueryError) as error:
                run("sales", "transactions")
            self.assertEqual(error.exception.code, "snapshot_unavailable")
        with patch.object(data, "_read", side_effect=FileNotFoundError("private")), self.assertRaises(QueryError) as error:
            run("sales", "transactions")
        self.assertNotIn("private", str(error.exception))
        with self.assertRaises(data.AssetError):
            data.load("../sales_trends")

    def test_lazy(self):
        with patch.object(data, "load", wraps=data.load) as loader:
            json.dumps(run("products", "transactions", "rank", group_by=["product_id"]))
            loader.assert_called_once_with("product_performance")
        rows = data.load("customer_metrics")
        self.assertIs(rows, data.load("customer_metrics"))
        with self.assertRaises(AttributeError):
            rows[0].active = 0
        self.assertEqual(data._decode.cache_info().maxsize, len(data.FILES))
