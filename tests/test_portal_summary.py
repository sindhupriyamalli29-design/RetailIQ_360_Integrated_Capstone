"""Offline executive briefing checks. All Gemini client creation is intercepted."""
import copy
import json
import secrets
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import streamlit as st
from streamlit.testing.v1 import AppTest

import portal_summary as summary

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "portal_snapshot.json").read_bytes())
CHOICES = {k: list(v)[-1] for k, v in summary.OPTIONS.items()}
BUTTON = "Generate AI Executive Summary"


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.facts = summary.prepare_facts(DATA)

    def test_totals_dates_and_rankings(self):
        self.assertIn("231,227,439,710.13", self.facts["Executive overview"])
        for value in ("245,694,504,666.52", "1,000,095", "245,671.17"):
            self.assertIn(value, self.facts["Sales"])
        for value in ("East led net sales", "49,271,681,361.40", "20.05%", "North recorded", "200,317"):
            self.assertIn(value, self.facts["Regions"])
        for value in ("100,000", "10.00%", "14,467,064,956.39"):
            self.assertIn(value, self.facts["Returns"])
        for value in ("504", "29,874", "30,378", "250,000", "12.15%"):
            self.assertIn(value, self.facts["Inventory"])
        for value in ("2025-01-01 to 2026-12-16", "2025-01-02 to 2026-12-15",
                      "gold_inventory_kpis · 2026-12-15"):
            self.assertIn(value, self.facts["Sources and dates"])
        changed = copy.deepcopy(DATA)
        # Exchange region labels to exercise ranking rather than relying on fixed names.
        changed["regions"][1]["region"], changed["regions"][2]["region"] = "North", "East"
        self.assertIn("North led net sales", summary.prepare_facts(changed)["Regions"])

    def test_reject_inconsistent_snapshots(self):
        for section, key, value in [("sales", "net_sales_revenue", 1),
                                    ("returns", "transaction_return_rate_pct", 99),
                                    ("inventory", "replenishment_candidates", 1),
                                    ("inventory", "snapshot", "2024-01-01"),
                                    ("sales", "gross_revenue", float("nan"))]:
            data = copy.deepcopy(DATA)
            data[section][key] = value
            with self.assertRaises(ValueError):
                summary.prepare_facts(data)
        data = copy.deepcopy(DATA)
        data["reporting_periods"]["returns"]["end"] = "2020-01-01"
        with self.assertRaises(ValueError):
            summary.prepare_facts(data)

    def test_reject_malformed_and_unapproved_claims(self):
        for invalid in ["", None, "null", "[]", "{", "{}", json.dumps(dict(CHOICES, extra="x")),
                        '{"Sales":"net",' + json.dumps(CHOICES)[1:]]:
            with self.assertRaises(ValueError):
                summary.validate_choices(invalid)
        for claim in ["999999 transactions", "$100", "INR", "₹", "Sales will grow",
                      "Guaranteed savings", "net\nprofit", "stock", ["net"]]:
            with self.assertRaises(ValueError):
                summary.validate_choices(json.dumps(dict(CHOICES, Sales=claim)))

    def test_no_key_or_capacity(self):
        with patch("portal_business_ai.genai.Client") as client:
            reserve = Mock(return_value=False)
            label, sections = summary.generate(self.facts, lambda name: "", reserve)
            self.assertIn("Deterministic fallback", label)
            reserve.assert_not_called()
            limited, same = summary.generate(self.facts, lambda name: secrets.token_hex(), reserve)
            self.assertIn("Shared limit", limited)
            self.assertEqual(same, sections)
            client.assert_not_called()

    def test_failures_never_expose_raw_output(self):
        with patch("portal_business_ai.request_summary") as request:
            for failure in [TimeoutError("UNTRUSTED"), RuntimeError("UNTRUSTED"), "UNTRUSTED"]:
                request.side_effect = [failure]
                report = summary.as_markdown(*summary.generate(
                    self.facts, lambda name: secrets.token_hex(), lambda: True))
                self.assertIn("Deterministic fallback", report)
                self.assertNotIn("UNTRUSTED", report)
                self.assertIn("30,378", report)

    def test_only_approved_facts_cross_boundary(self):
        data = copy.deepcopy(DATA)
        data.update(audit=["PRIVATE"], item={"id": "PRIVATE"}, warehouses=["PRIVATE"])
        data["sales"]["customer_name"] = "PRIVATE"
        with patch("portal_business_ai.genai.Client") as client:
            call = client.return_value.__enter__.return_value.models.generate_content
            call.return_value.text = json.dumps(CHOICES)
            key = secrets.token_hex()
            label, sections = summary.generate(summary.prepare_facts(data),
                                                lambda name: key if name == "GEMINI_API_KEY" else "",
                                                lambda: True)
            prompt = call.call_args.kwargs["contents"]
            report = summary.as_markdown(label, sections)
            for excluded in ("PRIVATE", key, str(ROOT), "warehouse_id", "product_id", "P09512"):
                self.assertNotIn(excluded, prompt + report)
            self.assertIn("Gemini-assisted", label)
            self.assertIn(summary.OPTIONS["Management actions"]["regions"], report)
            self.assertEqual(report.count("## "), 7)
            call.assert_called_once()


def page(app, name):
    app.radio[0].set_value(name).run()
    assert not app.exception


def click(app, label):
    next(b for b in app.button if b.label == label and not b.disabled).click().run()
    assert not app.exception


class SummaryUI(unittest.TestCase):
    def setUp(self):
        st.cache_resource.clear()
        self.addCleanup(st.cache_resource.clear)
        mock = patch("portal_business_ai.genai.Client")
        self.client = mock.start()
        self.addCleanup(mock.stop)
        self.call = self.client.return_value.__enter__.return_value.models.generate_content
        self.call.return_value.text = json.dumps(CHOICES)
        self.password = secrets.token_urlsafe(24)

    def dashboard(self):
        app = AppTest.from_file("../streamlit_app.py", default_timeout=30)
        app.secrets["REVIEWER_PASSWORD"] = self.password
        app.secrets["GEMINI_API_KEY"] = secrets.token_urlsafe(24)
        app.run()
        page(app, "Executive Dashboard")
        return app

    def unlock(self, app):
        app.text_input[0].input(self.password)
        click(app, "Unlock reviewer controls")

    def test_gate_session_and_reruns(self):
        app = self.dashboard()
        self.assertNotIn(BUTTON, [b.label for b in app.button])
        self.unlock(app)
        self.client.assert_not_called()
        click(app, BUTTON)
        self.assertIn("Gemini-assisted", app.code[0].value)
        self.assertEqual(len(app.get("download_button")), 1)
        app.selectbox[0].select("North").run()
        app.run()
        self.assertIn("1,000,095", app.code[0].value)
        page(app, "Inventory Risk Heatmap")
        page(app, "Executive Dashboard")
        self.assertIn("Gemini-assisted", app.code[0].value)
        other = self.dashboard()
        self.unlock(other)
        self.assertNotIn("executive_summary", other.session_state)
        self.assertFalse(other.code)
        app.session_state["until"] = 0
        app.run()
        self.assertFalse(app.code)
        self.assertFalse(app.get("download_button"))
        self.call.assert_called_once()

    def test_shared_cooldown_and_pending_inventory(self):
        app = self.dashboard()
        self.unlock(app)
        page(app, "AI Inventory Advisor")
        click(app, "Simulate Stock Shortage")
        advisor = self.client.return_value.models.generate_content
        advisor.return_value.text = json.dumps({"recommendations": [
            dict(warehouse_id="W006", product_id="P09512", recommendation="Mock stock check")]})
        click(app, "Generate Gemini recommendation")
        advisor.assert_called_once()
        pending = dict(app.session_state.pending)
        page(app, "Executive Dashboard")
        click(app, BUTTON)
        self.assertIn("Shared limit", app.code[0].value)
        self.call.assert_not_called()
        self.assertEqual(pending, app.session_state.pending)
        st.cache_resource.clear()
        click(app, BUTTON)
        self.call.assert_called_once()
        self.assertEqual(pending, app.session_state.pending)
        self.assertEqual(app.session_state.audit, [])
        page(app, "Human Approval")
        click(app, "Approve")
        self.assertEqual(app.session_state.audit[0]["recommendation_id"], pending["recommendation_id"])
        self.assertEqual(app.session_state.audit[0]["execution_status"], "NOT_EXECUTED")
