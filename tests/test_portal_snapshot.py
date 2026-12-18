"""Run from the project root: python -m unittest discover -s tests -p test_portal_snapshot.py"""
import gzip
import json
import unittest
from decimal import Decimal

import duckdb

import prepare_portal as portal


def read_asset(name, fields):
    with gzip.open(portal.ROOT / name, "rt", encoding="ascii") as stream:
        payload = json.load(stream)
    if set(payload) != {"columns", "rows"} or payload["columns"] != fields.split():
        raise ValueError("Deployment schema mismatch")
    return payload["rows"]


class SnapshotChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((portal.ROOT / portal.SNAPSHOT).read_bytes(), parse_float=Decimal)

    def test_reporting_periods_and_legacy_fields(self):
        d = self.data
        self.assertEqual(d["reporting_periods"], {
            "sales": {"start": "2025-01-01", "end": "2026-12-16"},
            "returns": {"start": "2025-01-02", "end": "2026-12-15"},
            "inventory": {"as_of": "2026-12-15"},
        })
        self.assertEqual(d["inventory"]["snapshot"], d["inventory"]["snapshot_date"])
        self.assertEqual(d["item"], dict(warehouse_id="W006", product_id="P09512",
                                         quantity_on_hand=500, reorder_level=74))
        self.assertEqual(len(d["warehouses"]), 25)
        self.assertEqual(len(d["regions"]), 5)
        self.assertEqual(sum(r["net_sales_revenue"] for r in d["regions"]), Decimal("245694504666.52"))
        self.assertEqual(d["sales"]["net_sales_revenue"] - d["returns"]["total_refund_amount"],
                         d["returns"]["sales_after_refunds"])

    def test_threshold_and_totals(self):
        self.assertEqual(portal.status(0, 0), "OUT_OF_STOCK")
        self.assertEqual(portal.status(74, 74), "LOW_STOCK")
        self.assertEqual(portal.status(75, 74), "IN_STOCK")
        matrix = self.data["inventory_risk_matrix"]
        self.assertEqual(len(matrix), 125)
        for field, expected in dict(at_reorder_level=473, replenishment_gap=1044135,
                                    low_stock_records=29874, out_of_stock_records=504,
                                    replenishment_candidates=30378, in_stock_records=219622,
                                    total_inventory_records=250000).items():
            self.assertEqual(sum(cell[field] for cell in matrix), expected)
        for row in self.data["warehouses"]:
            self.assertEqual(row["candidates"], sum(cell["replenishment_candidates"]
                             for cell in matrix if cell["warehouse_id"] == row["warehouse_id"]))

    def test_reject_unapproved_labels_and_wrong_totals(self):
        for row in [("P00001", "unexpected", "Furniture"),
                    ("P00001", "Product_00001", "unapproved")]:
            with self.assertRaises(ValueError):
                portal.validate_product(row, 1)
        with self.assertRaises(ValueError):
            portal.verify(self.data["sales"], ["net_sales_revenue"], [Decimal("245694504666.51")])

    def test_public_schema(self):
        d = self.data
        self.assertEqual(set(d), set("sales regions inventory returns warehouses item "
                                     "inventory_risk_matrix reporting_periods".split()))
        self.assertEqual(set(d["inventory"]), {*portal.STOCK, "snapshot"})
        self.assertEqual(set(d["sales"]), set(portal.SALES))
        self.assertEqual(set(d["returns"]), set(portal.RETURNS))
        for row in d["regions"]:
            self.assertEqual(set(row), {*portal.SALES, "region", "revenue_contribution_pct"})
        for row in d["warehouses"]:
            self.assertEqual(set(row), {"warehouse_id", "candidates"})
        for row in d["inventory_risk_matrix"]:
            self.assertEqual(set(row), set("warehouse_id category total_inventory_records "
                "in_stock_records low_stock_records out_of_stock_records replenishment_candidates "
                "at_reorder_level replenishment_gap".split()))


@unittest.skipUnless(portal.DATABASE.is_file(), "Requires local analyst database")
class SourceReconciliation(unittest.TestCase):
    def setUp(self):
        self.db = duckdb.connect(str(portal.DATABASE), read_only=True)
        self.addCleanup(self.db.close)

    def test_regeneration_and_size(self):
        assets = portal.build(self.db)
        for name, blob in assets.items():
            saved = (portal.ROOT / name).read_bytes()
            if name.endswith(".gz"):
                self.assertEqual(gzip.decompress(blob), gzip.decompress(saved))
            else:
                self.assertEqual(blob.strip(), saved.strip())
        self.assertLess(sum(map(len, assets.values())), 2 * 1024**2)

    def test_every_exported_row(self):
        for file, fields, model, order, n in [
            (portal.PRODUCTS, "product_id product_name category", "main_gold.dim_product", "1", 10000),
            (portal.INVENTORY, "warehouse_id product_id quantity_on_hand reorder_level calculated_stock_status",
             "main_silver.silver_inventory", "1,2", 250000),
        ]:
            rows = read_asset(file, fields)
            self.assertEqual(len(rows), n)
            cursor = self.db.execute(f"SELECT {','.join(fields.split())} FROM {model} ORDER BY {order}")
            for row in rows:
                self.assertEqual(tuple(row), cursor.fetchone())
            self.assertIsNone(cursor.fetchone())

    def test_matrix_against_independent_sql(self):
        expected = self.db.execute("""
            SELECT warehouse_id, category, count(*), countif(quantity_on_hand > reorder_level),
                   countif(quantity_on_hand BETWEEN 1 AND reorder_level), countif(quantity_on_hand=0),
                   countif(quantity_on_hand<=reorder_level), countif(quantity_on_hand=reorder_level),
                   sum(greatest(reorder_level-quantity_on_hand, 0))
            FROM main_silver.silver_inventory JOIN main_gold.dim_product USING(product_id)
            GROUP BY 1,2 ORDER BY 1,2
        """).fetchall()
        matrix = json.loads((portal.ROOT / portal.SNAPSHOT).read_bytes())["inventory_risk_matrix"]
        fields = ("warehouse_id category total_inventory_records in_stock_records low_stock_records "
                  "out_of_stock_records replenishment_candidates at_reorder_level replenishment_gap").split()
        self.assertEqual([tuple(cell[k] for k in fields) for cell in matrix], expected)


if __name__ == "__main__":
    unittest.main()
