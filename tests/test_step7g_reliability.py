import json
from unittest.mock import patch
import portal_intents as pi
from test_portal_intents import Session

class Reliability(Session):
    def setUp(self):
        super().setUp()
        self.settings['GEMINI_API_KEY'] = 'mock-only'

    def respond(self, status='SUPPORTED', **intent):
        self.model.return_value.text = json.dumps(dict(status=status, intent=intent) if status == 'SUPPORTED' else dict(status=status))

    def test_supplier_recovery(self):
        self.respond('UNSUPPORTED')
        a = self.ask('Which vendors have inventory shortages?')
        self.assertEqual(a['status'], 'SUPPORTED')
        self.assertEqual(a['intent']['metric'], 'candidates')
        self.assertIn('Deterministic recovery', a['message'])
        self.model.assert_called_once()

    def test_rate_not_count(self):
        self.respond(domain='sales_returns', metric='returned_transactions', operation='total')
        a = self.ask('What percentage of purchases were returned?')
        self.assertEqual(a['status'], 'SUPPORTED')
        self.assertEqual(a['intent']['metric'], 'transaction_return_rate_pct')
        self.assertEqual(a['interpretation'], 'deterministic')
        self.model.assert_called_once()

    def test_cross_domain_recovery(self):
        self.respond('CLARIFICATION')
        a = self.ask('Which high-revenue products also have stockouts?')
        self.assertEqual(a['status'], 'SUPPORTED')
        self.assertEqual(a['period']['basis'], 'aligned_sales')
        self.assertIn('Deterministic recovery', a['message'])
        self.model.assert_called_once()

    def test_model_only_rank(self):
        self.respond(domain='sales', metric='net_sales', operation='rank', group_by=['sales_region'], limit=1)
        a = self.ask('Which region earned the most?')
        self.assertEqual(a['status'], 'SUPPORTED')
        self.assertEqual(a['interpretation'], 'gemini')
        self.model.assert_called_once()

    def test_model_only_wrong_metric(self):
        self.respond(domain='sales', metric='gross_sales', operation='total')
        a = self.ask('How much did we earn?')
        self.assertEqual(a['status'], 'SUPPORTED')
        self.assertEqual(a['interpretation'], 'deterministic')
        self.assertEqual(a['intent']['domain'], 'sales')
        self.assertEqual(a['intent']['metric'], 'net_sales')
        self.assertEqual(a['intent']['operation'], 'total')
        self.assertEqual(a['result']['rows'][0]['value'], '245694504666.52')
        self.model.assert_called_once()
