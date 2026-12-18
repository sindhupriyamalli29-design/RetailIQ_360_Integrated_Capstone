"""Cross-domain controls reconciled separately against read-only Gold and Silver."""
import unittest

from portal_queries import execute_query
from portal_semantics import QueryError


def query(domain, metric, operation="total", **kwargs):
    return execute_query(dict(domain=domain, metric=metric, operation=operation, **kwargs))


class CrossDomain(unittest.TestCase):
    def test_aligned_sales(self):
        result = query("sales_inventory", "net_sales")
        self.assertEqual(result["period"]["end"], "2026-12-15")
        row = result["rows"][0]
        self.assertEqual((row["transactions"], row["value"], row["inventory_records"]),
                         (999995, "245679461348.00", 250000))
        sales = query("sales", "net_sales", end="2026-12-15")
        self.assertEqual(row["net_sales"], sales["rows"][0]["value"])

    def test_stockout_leader(self):
        result = query("sales_inventory", "net_sales", "rank", group_by=["product_id"],
                       filters={"has_stockout": ["yes"]})
        self.assertEqual(result["matched_groups"], 495)
        row = result["rows"][0]
        self.assertEqual((row["product_id"], row["value"], row["stockouts"], row["gap"]),
                         ("P03785", "58367826.26", 1, 172))

    def test_cohort_totals(self):
        result = query("sales_returns", "sales_after_refunds")["rows"][0]
        self.assertEqual((result["value"], result["returns"], result["returned_units"]),
                         ("231227439710.13", 100000, 324694))
        rows = query("sales_returns", "transaction_return_rate_pct", "group",
                     group_by=["category"])["rows"]
        self.assertEqual(sum(r["transactions"] for r in rows), 1000095)
        self.assertEqual(sum(r["returns"] for r in rows), 100000)
        for row in rows:
            self.assertEqual(row["value"], format(100*row["returns"]/row["transactions"], ".2f"))

    def test_supplier_rollup(self):
        row = query("suppliers", "supplier_exposure")["rows"][0]
        self.assertEqual((row["value"], row["stockouts"], row["gap"]), (30378, 504, 1044135))
        self.assertEqual(query("suppliers", "supplier_sales")["rows"][0]["value"], "245694504666.52")
        result = query("suppliers", "gap", "rank", group_by=["supplier_ref"])
        self.assertIn("fault", " ".join(result["limitations"]))

    def test_invalid_joins(self):
        for domain, metric, field in [
            ("sales_inventory", "net_sales", "warehouse_id"),
            ("sales_returns", "returns", "return_reason"),
            ("suppliers", "reliability", "supplier_ref"),
            ("products", "transactions", "sales_region"),
            ("customers", "net_sales", "sales_region"),
        ]:
            with self.assertRaises(QueryError):
                query(domain, metric, "group", group_by=[field])
        with self.assertRaises(QueryError):
            query("sales_inventory", "transactions", end="2026-12-16")
