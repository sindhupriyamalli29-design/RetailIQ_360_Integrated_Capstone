"""Offline chart, data and Streamlit widget tests. No cloud services required."""
import json
import unittest
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

import portal_heatmap as heat


DATA = json.loads((heat.ASSETS.parent / "portal_snapshot.json").read_bytes())
CELLS = pd.DataFrame(DATA["inventory_risk_matrix"])
VERSIONS = tuple(p.stat().st_mtime_ns for p in heat.FILES)


class HeatmapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = heat.load_detail(VERSIONS)

    def test_all_cells_and_gold(self):
        f = self.frame
        self.assertEqual(len(f), 250000)
        self.assertEqual(f.warehouse_id.nunique(), 25)
        self.assertEqual(f.category.nunique(), 5)
        self.assertEqual(f.quantity_on_hand.sum(), DATA["inventory"]["total_available_units"])
        groups = f.groupby(["warehouse_id", "category"], observed=True)
        self.assertEqual(len(groups), 125)
        actual = CELLS.set_index(["warehouse_id", "category"])
        for pair, rows in groups:
            q, level = rows.quantity_on_hand, rows.reorder_level
            cell = actual.loc[pair]
            self.assertEqual(cell.total_inventory_records, len(rows))
            self.assertEqual(cell.in_stock_records, (q > level).sum())
            self.assertEqual(cell.low_stock_records, ((q > 0) & (q <= level)).sum())
            self.assertEqual(cell.out_of_stock_records, (q == 0).sum())
            self.assertEqual(cell.replenishment_candidates, (q <= level).sum())
            self.assertEqual(cell.at_reorder_level, (q == level).sum())
            self.assertEqual(cell.replenishment_gap, (level - q).clip(lower=0).sum())
        for col in ["total_inventory_records", "in_stock_records", "low_stock_records",
                    "out_of_stock_records", "replenishment_candidates"]:
            self.assertEqual(CELLS[col].sum(), DATA["inventory"][col])
        rate = 100 * CELLS.replenishment_candidates.sum() / len(f)
        self.assertEqual(round(rate, 2), DATA["inventory"]["replenishment_candidate_pct"])

    def test_plotly_values_and_tooltips(self):
        for metric, field in heat.METRICS.items():
            fig = heat.chart(CELLS, metric)
            trace = fig.data[0]
            self.assertEqual((len(trace.y), len(trace.x)), (25, 5))
            for i, row in enumerate(CELLS.itertuples()):
                y, x = divmod(i, 5)
                self.assertEqual((trace.y[y], trace.x[x]), (row.warehouse_id, row.category))
                rate = 100 * row.replenishment_candidates / row.total_inventory_records
                expected = rate if field == "candidate_pct" else getattr(row, field)
                self.assertAlmostEqual(trace.z[y][x], expected)
                self.assertAlmostEqual(trace.customdata[y][x][4], rate)
                self.assertEqual(trace.customdata[y][x][5], row.replenishment_gap)
        one = heat.scoped(CELLS, "W006", "Accessories")
        self.assertEqual(len(heat.chart(one, "Stockouts").data[0].z), 1)

    def test_zero_threshold_and_healthy(self):
        f = self.frame
        zero = f[f.quantity_on_hand == 0]
        equal = f[f.quantity_on_hand == f.reorder_level]
        self.assertEqual(len(zero), 504)
        self.assertTrue((zero.calculated_stock_status == "OUT_OF_STOCK").all())
        self.assertTrue((zero.gap == zero.reorder_level).all())
        self.assertEqual(len(equal), 473)
        self.assertTrue((equal.calculated_stock_status == "LOW_STOCK").all())
        self.assertTrue((equal.gap == 0).all())
        healthy = f[f.quantity_on_hand > f.reorder_level]
        self.assertTrue((healthy.calculated_stock_status == "IN_STOCK").all())
        self.assertTrue((healthy.gap == 0).all())

    def test_drill_down_and_empty(self):
        count, rows = heat.drill_down(self.frame)
        self.assertEqual((count, len(rows)), (250000, 100))
        self.assertEqual(list(rows.columns), list(heat.COLUMNS.values()))
        self.assertTrue((rows.Status == "OUT_OF_STOCK").all())
        for term in ("p09512", " Product_09512 "):
            n, result = heat.drill_down(self.frame, "W006", status="IN_STOCK", search=term)
            self.assertEqual(n, 1)
            self.assertEqual(result[["Quantity", "Reorder level", "Gap"]].values.tolist(), [[500, 74, 0]])
        cell = CELLS.iloc[0]
        n, rows = heat.drill_down(self.frame, cell.warehouse_id, cell.category, "LOW_STOCK")
        self.assertEqual(n, cell.low_stock_records)
        self.assertTrue((rows.Category == cell.category).all())
        self.assertEqual(heat.drill_down(self.frame, search=".*")[0], 0)

    def test_streamlit_interactions_and_lazy_loading(self):
        app = AppTest.from_file("../streamlit_app.py", default_timeout=30).run()
        with patch.object(heat, "load_detail", wraps=heat.load_detail) as loader:
            app.radio[0].set_value("Inventory Risk Heatmap").run()
            self.assertFalse(app.exception)
            self.assertEqual([m.value for m in app.metric],
                             ["250,000", "25", "29,874", "504", "30,378", "12.15%"])
            self.assertIn("2026-12-15", " ".join(c.value for c in app.caption))
            self.assertEqual(app.selectbox[0].value, "Replenishment candidates")
            for measure in heat.METRICS:
                app.selectbox[0].select(measure).run()
                self.assertEqual(len(app.get("plotly_chart")), 1)
                self.assertFalse(app.exception)
            app.selectbox[1].select("W006").run()
            category = self.frame.loc[self.frame.product_id == "P09512", "category"].iloc[0]
            app.selectbox[2].select(category).run()
            loader.assert_not_called()
            app.toggle[0].set_value(True).run()
            self.assertTrue(loader.called)
            self.assertFalse(app.exception)
            app.text_input[0].input("P09512").run()
            self.assertEqual(app.dataframe[0].value.Quantity.tolist(), [500])
            app.selectbox[3].select("OUT_OF_STOCK").run()
            self.assertIn("No matching products", app.info[0].value)
            self.assertFalse(app.dataframe)
            self.assertFalse(app.exception)
            self.assertFalse(app.session_state.shortage)
            self.assertIsNone(app.session_state.pending)
            self.assertEqual(app.session_state.audit, [])
