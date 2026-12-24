import json
import unittest

from reda.model import receipts, recall, tool_registry
from reda.model.budget import RunBudget


class ContextAndBudget(unittest.TestCase):
    def test_reservations_checkpoint_and_cost(self):
        profile = dict(max_tools=3, max_seconds=10, max_tokens_total=100,
                       max_cost=.01, input_price=100, output_price=200)
        now = 0
        budget = RunBudget(profile, clock=lambda:now)
        budget.consume(reserved=2)
        with self.assertRaises(ValueError):
            budget.consume(reserved=2)
        budget.consume()
        budget.refund_unstarted()
        budget.account(dict(usage=dict(prompt=10,completion=20)))
        now = 4
        saved = budget.checkpoint()
        now = 500
        restored = RunBudget(profile,saved,clock=lambda:now)
        self.assertEqual((restored.remaining,restored.tokens,restored.spent),(2,30,.005))
        self.assertIsNone(restored.stop_reason(2))
        self.assertIn('额度',restored.stop_reason(3))
        restored.account(dict(usage=dict(prompt=10,completion=20)))
        self.assertIn('费用',restored.stop_reason())
        now += 6
        self.assertIn('时间',restored.stop_reason())

    def test_native_context_omits_only_duplicate_tool_names(self):
        tools = sorted(tool_registry.MASTER)
        context = dict(capabilities=dict(tools=tools,inputs=['spec.md']),status='pending',
                       requires=['P0'],progress={'P0':'passed'},evidence={'status':'unverified'})
        before = recall.encode_context(context)
        after = recall.encode_context(dict(context,_allowed=tools))
        self.assertLess(len(after),len(before))
        self.assertEqual(json.loads(after),dict(context,capabilities={'inputs':['spec.md']}))
        self.assertEqual(json.loads(recall.encode_context(dict(context,_allowed=[])))['capabilities']['tools'],tools)

    def test_structured_truncation_keeps_evidence_and_negative_outcomes(self):
        source = dict(results=['器件'*100]*30,missing=['R1'],status='blocked',authorized=False,
                      release='BLOCKED',sha256='a'*64,revision='v1',query_id='b'*64,untrusted=True)
        result = receipts._compact(source)
        self.assertTrue(result['truncated'])
        self.assertEqual(result['counts'],dict(results=30,missing=1))
        for key in ('status','release','authorized','sha256','revision','query_id','untrusted'):
            self.assertEqual(result[key],source[key])
        self.assertLessEqual(len(json.dumps(result,ensure_ascii=False)),2200)
        self.assertEqual(len(source['results']),30)
