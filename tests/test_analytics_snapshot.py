"""Offline contract checks. Regeneration tests build in memory, never publish."""
from pathlib import Path
import copy
import gzip
import hashlib
import json
import unittest

import analytics_contracts as ac
import prepare_analytics as builder

MANIFEST = json.loads((ac.ASSETS / "analytics_manifest.json").read_bytes())


def blob(name):
    return (ac.ASSETS / (name + ".json.gz")).read_bytes()


def rows(name):
    return ac.decode(name, blob(name), MANIFEST)


class PublicAssets(unittest.TestCase):
    def test_manifest_and_legacy(self):
        self.assertEqual(MANIFEST["version"], "1.0.0")
        self.assertEqual(set(MANIFEST["assets"]), set(ac.SCHEMAS))
        self.assertEqual(MANIFEST["aligned_sales_through"], "2026-12-15")
        self.assertEqual(MANIFEST["periods"], {
            "sales": {"start": "2025-01-01", "end": "2026-12-16"},
            "returns": {"start": "2025-01-02", "end": "2026-12-15"},
            "inventory": {"as_of": "2026-12-15"}})
        for file in ac.BASES:
            raw = (ac.ROOT / file).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), MANIFEST["base_sha256"][file])
        self.assertEqual(json.loads((ac.ROOT / ac.BASES[0]).read_bytes())["item"]["quantity_on_hand"], 500)

    def test_all_schemas_keys_counts_and_size(self):
        counts = {"sales_trends": 17875, "customer_metrics": 8, "product_performance": 10000,
                  "product_monthly": 235516, "return_metrics": 600,
                  "supplier_lookup": 5000, "supplier_metrics": 5000}
        for name, n in counts.items():
            meta = MANIFEST["assets"][name]
            self.assertEqual(meta["sources"], ac.SOURCES[name])
            self.assertEqual(meta["key"], meta["columns"][:ac.KEYS[name]])
            self.assertEqual(len(rows(name)), n)
            self.assertEqual(hashlib.sha256(blob(name)).hexdigest(), meta["sha256"])
            for forbidden in ("customer_id", "customer_name", "transaction_id", "supplier_name",
                              "return_id", "phone", "email", "password", "token", "api_key"):
                self.assertNotIn(forbidden, meta["columns"])
        self.assertLess(sum(m["bytes"] for m in MANIFEST["assets"].values()), 8*1024**2)

    def test_privacy_and_differencing(self):
        public = rows("customer_metrics")
        self.assertEqual(public[0][2:6], [100000, 100000, 99956, 44])
        self.assertEqual([r[2:6] for r in public if r[0] == "customer_type"],
                         [[49992,49992,49973,19], [50008,50008,49983,25]])
        regional = [r for r in public if r[0] == "customer_region"]
        self.assertEqual(len(regional), 5)
        self.assertTrue(all(r[4:6] == [None, None] for r in regional))
        regional[0][4:6] = [regional[0][3]-11, 11]
        with self.assertRaises(ValueError):
            ac.validate("customer_metrics", public, MANIFEST["periods"])
        sample = [["customer_type","Corporate",100,100,91,9,200,300],
                  ["customer_type","Retail",100,100,80,20,200,300]]
        self.assertTrue(all(r[4:6] == [None, None] for r in builder.protect_customers(sample)))
        sample[0][2:4] = [9, 9]
        self.assertEqual(builder.protect_customers(sample), [])

    def test_corruption_and_disallowed_fields(self):
        name = "supplier_lookup"
        raw = blob(name)
        for corrupt in (raw[:-1], raw + b"x", raw[:23] + bytes([raw[23]^1]) + raw[24:]):
            with self.assertRaises(ValueError):
                ac.decode(name, corrupt, MANIFEST)
        invalid = copy.deepcopy(MANIFEST)
        invalid["version"] = "unknown"
        with self.assertRaises(ValueError):
            ac.decode(name, raw, invalid)
        for bad in [[["S00001","unapproved"]], [["S00001","USA","extra"]],
                    [["S00001","USA"],["S00001","USA"]]]:
            with self.assertRaises(ValueError):
                ac.validate(name, bad, MANIFEST["periods"])
        with self.assertRaises(ValueError):
            ac.validate("product_monthly", [["2027-01","P00001",1,1,1,1,0,0,0]], MANIFEST["periods"])

    def test_rates_and_unsupported(self):
        self.assertNotEqual(ac.METRICS["transaction_return_rate_pct"], ac.METRICS["unit_return_rate_pct"])
        self.assertNotEqual(ac.DIMENSIONS["sales_region"], ac.DIMENSIONS["customer_region"])
        self.assertIn("repeat", ac.NON_ADDITIVE)
        for metric in ("profit", "forecast", "lost_revenue", "supplier_lead_time", "warehouse_sales"):
            self.assertNotIn(metric, ac.METRICS)
        for columns in ac.SCHEMAS.values():
            self.assertNotIn("warehouse_id", columns.split())
        self.assertIn("inventory history", ac.UNSUPPORTED)


@unittest.skipUnless(builder.portal.DATABASE.exists(), "Requires the offline DuckDB source")
class SourceChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = builder.connect()
        cls.addClassCleanup(cls.db.close)

    def sql(self, query):
        return self.db.execute(query).fetchall()

    def test_sales_regions_and_categories(self):
        source = self.sql("""
            select s.transaction_date::varchar,s.region,s.category,count(*),sum(s.quantity),
                   sum(s.gross_amount)*100,sum(s.net_amount::decimal(18,2))*100
            from main_silver.silver_sales s group by 1,2,3 order by 1,2,3
        """)
        public = rows("sales_trends")
        self.assertEqual(len(public),len(source))
        for row, expected in zip(public,source):
            self.assertEqual(tuple(row),expected)
        self.assertEqual(sum(r[-1] for r in public if r[1]=="East"), 4927168136140)
        self.assertEqual(sum(r[-1] for r in public if r[2]=="Furniture"), 5010214765109)
        self.assertEqual(sum(r[3] for r in public), 1000095)
        self.assertEqual(sum(r[-1] for r in public), 24569450466652)

    def test_returns_and_monthly_cohorts(self):
        expected = self.sql("""
            select left(r.return_date,7),s.category,r.return_reason,count(distinct r.transaction_id),
                   sum(r.return_quantity::int),sum(r.refund_amount::decimal(18,2))*100
            from raw.returns r join main_silver.silver_sales s using(transaction_id)
            where r.return_status='COMPLETED' group by 1,2,3 order by 1,2,3
        """)
        self.assertEqual([tuple(x) for x in rows("return_metrics")],expected)
        monthly = rows("product_monthly")
        self.assertEqual(sum(r[6] for r in monthly),100000)
        self.assertEqual(sum(r[8] for r in monthly),1446706495639)
        self.assertTrue(all(r[6] <= r[2] and r[7] <= r[3] for r in monthly))
        expected = self.sql("""
            select left(transaction_date::varchar,7),s.product_id,count(*),sum(s.quantity),
              sum(s.gross_amount)*100,sum(s.net_amount::decimal(18,2))*100,
              count(r.return_id),coalesce(sum(r.return_quantity::int),0),
              coalesce(sum(r.refund_amount::decimal(18,2)),0)*100
            from main_silver.silver_sales s left join raw.returns r using(transaction_id)
            group by 1,2 order by 1,2
        """)
        self.assertEqual(len(monthly),len(expected))
        for row, oracle in zip(monthly,expected):
            self.assertEqual(tuple(row),oracle)

    def test_customer_master_region(self):
        public = rows("customer_metrics")
        expected = self.sql("""
            select c.region,count(distinct c.customer_id),count(*),sum(s.net_amount::decimal(18,2))*100
            from raw.customers c join main_silver.silver_sales s using(customer_id)
            group by c.region order by 1
        """)
        self.assertEqual([(r[1],r[2],r[6],r[7]) for r in public if r[0]=="customer_region"],expected)
        self.assertEqual(self.sql("""select count(*) from (select customer_id
            from main_silver.silver_sales group by 1 having count(*)>=2)""")[0][0], public[0][4])

    def test_aligned_products_and_inventory(self):
        products = rows("product_performance")
        fields = ac.SCHEMAS["product_performance"].split()
        records = [dict(zip(fields,r)) for r in products]
        for field, total in {"transactions":1000095,"net_100":24569450466652,
                             "aligned_transactions":999995,"inventory_records":250000,
                             "stockouts":504,"low_stock":29874,"at_threshold":473,"gap":1044135}.items():
            self.assertEqual(sum(r[field] for r in records),total)
        leader = max((r for r in records if r["stockouts"]),key=lambda r:r["aligned_net_100"])
        self.assertEqual((leader["product_id"],leader["aligned_net_100"],leader["gap"]),
                         ("P03785",5836782626,172))
        aligned = dict(self.sql("""select product_id,sum(net_amount::decimal(18,2))*100
                     from main_silver.silver_sales where transaction_date <= '2026-12-15' group by 1"""))
        self.assertEqual({r["product_id"]: r["aligned_net_100"] for r in records},aligned)

    def test_supplier_coverage_and_independent_exposure(self):
        self.assertEqual([tuple(r) for r in rows("supplier_lookup")],
                         self.sql("select supplier_id,country from raw.suppliers order by 1"))
        lookup = rows("supplier_metrics")
        self.assertEqual(sum(r[1]>0 for r in lookup),4291)
        self.assertEqual(sum(r[1]==0 for r in lookup),709)
        sales = dict(self.sql("""select p.supplier_id,sum(s.net_amount::decimal(18,2))*100
            from main_silver.silver_sales s join raw.products p using(product_id) group by 1"""))
        stock = dict(self.sql("""select p.supplier_id,countif(i.quantity_on_hand=0)
            from raw.inventory i join raw.products p using(product_id) group by 1"""))
        fields = ac.SCHEMAS["supplier_metrics"].split()
        for row in lookup:
            self.assertEqual(row[fields.index("net_100")],sales.get(row[0],0))
            self.assertEqual(row[fields.index("stockouts")],stock.get(row[0],0))

    def test_in_memory_regeneration(self):
        for name, payload in builder.build(self.db).items():
            self.assertEqual(hashlib.sha256(payload).digest(),
                             hashlib.sha256((ac.ROOT / name).read_bytes()).digest(), name)
