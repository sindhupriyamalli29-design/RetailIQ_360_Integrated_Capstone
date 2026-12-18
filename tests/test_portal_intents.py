"""Offline, authenticated analytical turns on the real public release."""
import hmac
import secrets
import time
import unittest
from unittest.mock import Mock, patch

import portal_intents as pi


class Session(unittest.TestCase):
    def setUp(self):
        self.password = secrets.token_urlsafe(22)
        self.settings = {"REVIEWER_PASSWORD": self.password}
        self.state = self.session()
        self.reserve = Mock(return_value=True)
        self.turn = 0
        guard = patch("portal_business_ai.genai.Client")
        self.client = guard.start()
        self.addCleanup(guard.stop)
        self.model = self.client.return_value.__enter__.return_value.models.generate_content

    def session(self):
        nonce = secrets.token_bytes(32)
        return dict(reviewer_nonce=nonce, reviewer_tag=hmac.digest(nonce, self.password.encode(), "sha256"),
                    until=time.time()+1800)

    def ask(self, text):
        self.turn += 1
        return pi.submit(text, self.turn, self.state, self.settings.get, self.reserve)

    def verified(self, text):
        answer = self.ask(text)
        self.assertEqual(answer["status"], "SUPPORTED", (text, answer["message"]))
        self.assertTrue(answer["sources"])
        self.assertIn("basis", answer["period"])
        return answer["result"]["rows"]


class Questions(Session):
    def test_sales(self):
        for text in ["Which region generated the most revenue?", "Where were our sales highest?",
                     "Rank territories by net sales."]:
            row = self.verified(text.rstrip("."))[0]
            self.assertEqual((row["sales_region"], row["value"]), ("East", "49271681361.40"))
        rows = self.verified("Compare East and West revenue")
        self.assertEqual([r["sales_region"] for r in rows], ["East", "West"])
        self.assertEqual(len(self.verified("Monthly net sales in 2025")), 12)

    def test_customer(self):
        self.assertEqual(self.verified("How many buyers purchased more than once?")[0]["value"], 99956)
        self.assertEqual(self.verified("How many Retail customers are registered?")[0]["value"], 50008)
        self.assertEqual(self.verified("And Corporate?")[0]["value"], 49992)
        self.assertEqual(self.verified("Repeat customers in East")[0]["status"], "WITHHELD")

    def test_inventory(self):
        first = self.verified("What is the stock of P09512 in W006?")[0]
        self.assertEqual(first["value"], 500)
        second = self.verified("What about W007?")[0]
        self.assertEqual((second["warehouse_id"], second["product_id"]), ("W007", "P09512"))

    def test_category_chain(self):
        self.assertEqual(self.verified("Which category generated the highest revenue?")[0]["category"], "Furniture")
        north = self.verified("What about the North region?")[0]
        compared = self.verified("Compare that with South.")
        self.assertEqual(compared[0]["value"], north["value"])
        answer = self.ask("What was the return rate for that category?")
        self.assertEqual(answer["period"]["basis"], "cohort")
        self.assertEqual(answer["intent"]["filters"], {"category": ["Furniture"]})

    def test_products_and_returns(self):
        self.assertEqual(len(self.verified("Show five highest selling products by units")), 5)
        self.assertEqual(self.verified("Total refunds")[0]["value"], "14467064956.39")
        self.assertIn("category", self.verified("Which category had the highest refund amount?")[0])
        self.assertEqual(self.ask("Monthly return events")["period"]["basis"], "return_month")

    def test_suppliers(self):
        self.assertEqual(self.verified("How many suppliers have no products?")[0]["value"], 709)
        self.assertEqual(self.verified("Which suppliers are linked to stockouts?")[0]["value"], 3)

    def test_cross_domain(self):
        row = self.verified("Which high-revenue products also have stockouts?")[0]
        self.assertEqual((row["product_id"], row["value"]), ("P03785", "58367826.26"))
        self.assertEqual(self.ask("Product sales and returns")["period"]["basis"], "cohort")

    def test_ambiguity(self):
        for question in ["Show the five highest-selling products.", "Monthly returns",
                         "Which region is best?", "Which high-revenue products also have inventory shortages?"]:
            self.assertEqual(self.ask(question)["status"], "CLARIFICATION", question)
        self.model.assert_not_called()

    def test_reset(self):
        self.verified("Registered Retail customers")
        self.assertEqual(self.ask("Show passwords")["status"], "UNSUPPORTED")
        self.assertEqual(self.ask("And Corporate?")["status"], "CLARIFICATION")

    def test_qualified_metrics(self):
        self.assertEqual(self.verified("Total sales after refunds")[0]["value"], "231227439710.13")
        self.assertEqual(len(self.verified("Monthly takings by region in 2025")), 60)
        self.assertEqual(self.verified("Repeat shoppers")[0]["value"], 99956)
        self.assertEqual(self.verified("Total reimbursements")[0]["value"], "14467064956.39")
        self.assertEqual(self.ask("Monthly highest revenue")["status"], "CLARIFICATION")
        self.assertEqual(self.ask("Stockout rate")["status"], "CLARIFICATION")
