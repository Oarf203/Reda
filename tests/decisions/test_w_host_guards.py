"""Host regressions using temporary ledgers and the offline T executors."""
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.pcb import test_pcb
from reda.application import candidate_flow as flow, candidate_tools as tools
from reda.caba import ledger, receipts
from reda.core import security
from reda.core.digest import fingerprint
from reda.verification import candidate_contracts


class Host:
    def start(self, body):
        request = dict(mode='propose', **body)
        view = flow.handle(self.project, dict(op='start', request=request))
        self.run_id = view['run_id']
        return view

    def session(self, op):
        return flow.handle(self.project, dict(op=op, run_id=self.run_id))


class StudyGuards(Host, unittest.TestCase):
    def setUp(self):
        self.project = Path(self.enterContext(TemporaryDirectory())).resolve()

    def study(self, samples=9):
        model = dict(x=[0, 1, 2], y=[0, 1, 2], formula='x+y', limit=5, budget=samples)
        return dict(decision=dict(snapshot=fingerprint(model), claims=[receipts.study_claim(model)]),
                    goals=[dict(kind='run_study', claim_ids=['grid'], params={})],
                    inputs=dict(study=model))

    def test_insufficient_compute_never_starts_tool_or_reservation(self):
        body = self.study()
        body['decision']['budget'] = dict(limits=dict(compute=8))
        view = self.start(body)
        self.assertEqual(view['preview']['plan']['stop'], 'budget_exhausted')
        with patch.object(tools, 'run') as run, self.assertRaises(ValueError):
            self.session('step')
        run.assert_not_called()
        current = self.session('get')
        self.assertEqual((current['spent'], current['reserved'], current['receipts']), ({}, {}, []))

    def test_partial_grid_counts_as_one_stagnant_step_across_resume(self):
        body = self.study(samples=8)
        body['decision']['budget'] = dict(stagnant=1, limits=dict(compute=8))
        self.start(body)
        result = self.session('step')
        receipt, = result['receipts']
        self.assertEqual(receipt['status'], 'UNVERIFIED')
        self.assertEqual(receipt['evidence'], [])
        self.assertEqual(receipt['actual_cost'], dict(compute=8))
        self.assertEqual(receipt['history']['cost'], result['spent'])
        self.session('pause')
        resumed = self.session('resume')
        self.assertEqual(resumed['preview']['plan']['stop'], 'no_gain')
        self.assertEqual(resumed['preview']['review']['cards']['grid']['verdict'], 'unknown')
        with self.assertRaises(ValueError):
            self.session('step')
        self.assertEqual(self.session('get')['receipts'], [receipt])

    def test_matching_model_outside_selected_claim_ids_gets_no_evidence(self):
        body = self.study()
        body['decision']['claims'].append(dict(id='other', target='R1', criterion='fit',
                                                condition='board'))
        body['goals'][0]['claim_ids'] = ['other']
        self.start(body)
        view = self.session('step')
        receipt, = view['receipts']
        self.assertEqual(receipt['status'], 'GRID_SUPPORTED')
        self.assertEqual(receipt['contract']['claim_ids'], ['other'])
        self.assertEqual(receipt['evidence'], [])
        self.assertEqual(receipt['history']['outcome'], 'unknown')
        self.assertCountEqual(view['preview']['review']['blockers'], ['grid', 'other'])

    def test_inconsistent_sample_count_is_not_current_support(self):
        body = self.study()
        self.start(body)
        raw = tools.evaluate(dict(body['inputs']['study'], mode='study'), project=self.project)
        self.assertEqual(raw['status'], 'GRID_SUPPORTED')
        raw['cost']['exact'] -= 1
        with patch.object(tools, 'evaluate', return_value=raw):
            view = self.session('step')
        receipt, = view['receipts']
        self.assertEqual(receipt['outcome'], 'unknown')
        self.assertEqual(receipt['evidence'], [])
        self.assertEqual(view['preview']['review']['cards']['grid']['verdict'], 'unknown')
        self.assertEqual(view['spent']['compute'], len(raw['samples']))

    def test_contract_upgrade_keeps_audit_but_invalidates_current_support(self):
        self.start(self.study())
        first = self.session('step')
        self.assertEqual(first['preview']['review']['cards']['grid']['verdict'], 'supported')
        with patch.object(candidate_contracts, 'VERSION', candidate_contracts.VERSION + '.next'):
            replay = self.session('get')
        self.assertEqual(replay['receipts'], first['receipts'])
        self.assertEqual(replay['spent'], first['spent'])
        self.assertEqual(replay['preview']['review']['cards']['grid']['verdict'], 'unknown')
        self.assertIn('grid', replay['preview']['review']['blockers'])

    def test_interrupted_read_keeps_reservation_without_retry(self):
        self.start(self.study())
        with patch.object(ledger, 'finish', side_effect=OSError), self.assertRaises(OSError):
            self.session('step')
        before = self.session('get')
        self.assertEqual(before['status'], 'reconciliation_required')
        self.assertEqual(before['reserved'], dict(compute=9))
        self.assertEqual(before['spent'], {})
        with patch.object(tools, 'run') as run:
            for op in ('resume', 'step'):
                with self.subTest(op=op), self.assertRaises(ValueError):
                    self.session(op)
            run.assert_not_called()
        self.assertEqual(self.session('get')['pending'], before['pending'])

    def test_interruption_after_commit_replays_same_receipt_once(self):
        self.start(self.study())
        finish = ledger.finish

        def commit_then_interrupt(*args, **kwargs):
            finish(*args, **kwargs)
            raise OSError('lost response after commit')

        with patch.object(ledger, 'finish', commit_then_interrupt), self.assertRaises(OSError):
            self.session('step')
        with patch.object(tools, 'run') as run:
            first = self.session('get')
            replay = self.session('resume')
            run.assert_not_called()
        receipt, = first['receipts']
        evidence, = receipt['evidence']
        self.assertEqual(evidence['locator'], receipt['receipt_id'])
        self.assertEqual(receipt['raw_digest'], fingerprint(receipt['raw']))
        self.assertEqual(replay['receipts'], first['receipts'])
        self.assertEqual(replay['status'], 'completed')
        self.assertEqual(replay['spent'], dict(compute=9))
        self.assertEqual(replay['reserved'], {})
        self.assertEqual(ledger.history(self.project), [receipt['history']])


class BoardAdapterGuards(unittest.TestCase):
    def test_placement_compilation_is_detached_and_respects_fixed_parts(self):
        rule = dict(kind='bypass', refs=['J1', 'R1'], source='fixture', max_mil=65)
        board = dict(source='engineering/x/x.eprj3', snapshot='s',
                     options=dict(electrical=[rule], fixed=['J1']))
        action = dict(type='place_near', params=dict(target='R1', reference='J1',
                                                      constraint_ref='spacing'))
        original = deepcopy(board)
        args = tools.compile_board(action, board)
        self.assertEqual(args['options']['movable'], ['R1'])
        args['options']['electrical'][0]['max_mil'] = 100
        self.assertEqual(board, original)
        board['options']['fixed'].append('R1')
        with self.assertRaises(ValueError):
            tools.compile_board(action, board)

    def test_incomplete_or_out_of_scope_route_cannot_be_applied(self):
        item = dict(actions=[dict(type='plan_route', params=dict(net='SIG'))],
                    id='route', context_digest='ctx', contract={}, cost=dict(compute=10))
        inputs = dict(board=dict(source='engineering/x/x.eprj3', snapshot='s'))
        report = dict(id='plan', source=inputs['board']['source'], snapshot='s',
                      selected=1, steps=[dict(op='route_pcb', net='SIG')], status='PASS',
                      baseline=dict(status='FAIL'), result=dict(status='PASS'), native_drc='UNVERIFIED')
        for change in (dict(selected=0), dict(steps=[]), dict(blockers=['unresolved']),
                       dict(status='BUDGET_EXHAUSTED'), dict(result=dict(status='FAIL'))):
            with self.subTest(change=change), patch.object(tools, 'execute', return_value=report | change):
                _, plan = tools.board_plan(None, item, inputs)
                self.assertFalse(plan['can_apply'])
        report['steps'].append(dict(op='remove_routes', net='OTHER'))
        with patch.object(tools, 'execute', return_value=report), self.assertRaises(ValueError):
            tools.board_plan(None, item, inputs)


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class BoardGuards(Host, unittest.TestCase):
    setUp = test_pcb.PCB.setUp
    setup_board = test_pcb.PCB.setup_board

    def begin_route(self, **budget):
        claim = dict(id='route', target='SIG', criterion='connectivity', condition='fixture')
        goal = dict(kind='plan_route', params=dict(net='SIG'), claim_ids=['route'])
        board = dict(self.base, options=dict(budget=400, iterations=1))
        return self.start(dict(decision=dict(snapshot=self.base['snapshot'], claims=[claim],
                                             budget=budget), goals=[goal], inputs=dict(board=board)))

    def plan(self, **budget):
        self.begin_route(**budget)
        view = self.session('step')
        receipt, = view['receipts']
        self.params = dict(run_id=self.run_id, plan_id=receipt['board_plan']['id'])
        return view

    def apply(self):
        return flow.handle(self.project, self.params, apply=True)

    def approvals(self):
        return security.manage(self.project, 'project', 'security_view', {})['approvals']

    def grant(self):
        with self.assertRaises(security.ApprovalRequired):
            self.apply()
        row, = self.approvals()
        security.manage(self.project, 'project', 'security_decide', dict(id=row['id'], choice='once'))
        granted, = self.approvals()
        return granted

    def test_revision_change_before_step_cannot_reserve_or_plan(self):
        self.begin_route()
        self.pcb.write_bytes(self.pcb.read_bytes() + b'\n')
        with patch.object(tools, 'board_plan') as plan, self.assertRaises(ValueError):
            self.session('step')
        plan.assert_not_called()
        current = ledger.get(self.project, self.run_id)
        self.assertEqual((current['pending'], current['spent'], current['receipts']), (None, {}, []))

    def assert_mismatched_report_rejected(self, **change):
        execute = tools.execute
        self.begin_route()

        def different_board(project, command, args):
            self.assertEqual(command, 'pcb_plan')
            return execute(project, command, args) | change

        with patch.object(tools, 'execute', side_effect=different_board):
            view = self.session('step')
        receipt, = view['receipts']
        self.assertFalse(receipt.get('board_plan', {}).get('can_apply'))
        self.assertNotEqual(view['status'], 'awaiting_approval')
        self.assertEqual(receipt['evidence'], [])

    def test_plan_from_another_revision_is_ineligible(self):
        self.assert_mismatched_report_rejected(snapshot=fingerprint('another revision'))

    def test_plan_from_another_source_is_ineligible(self):
        self.assert_mismatched_report_rejected(source='engineering/other/other.eprj3')

    def test_changed_revision_is_not_presented_as_awaiting_approval(self):
        before = self.plan()
        self.assertEqual(before['status'], 'awaiting_approval')
        self.pcb.write_bytes(self.pcb.read_bytes() + b'\n')
        replay = self.session('get')
        self.assertNotEqual(replay['status'], 'awaiting_approval')
        self.assertIsNone(replay['preview']['plan']['selected'])
        self.assertEqual(ledger.get(self.project, self.run_id)['receipts'], before['receipts'])

    def test_expiry_at_boundary_requires_fresh_approval_without_new_charge(self):
        before = self.plan()
        granted = self.grant()
        with patch.object(security.time, 'time', return_value=granted['expires']):
            with self.assertRaises(security.ApprovalRequired):
                self.apply()
            pending, = self.approvals()
        self.assertNotEqual(pending['id'], granted['id'])
        self.assertEqual(pending['state'], 'pending')
        self.assertFalse((self.project / 'candidates').exists())
        after = self.session('get')
        self.assertEqual(after['spent'], before['spent'])
        self.assertIsNone(after['pending'])

    def test_no_copy_approval_when_last_attempt_was_used_for_planning(self):
        view = self.plan(attempts=1)
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(len(self.approvals()), 0)
        self.assertEqual(self.session('get')['spent'], view['spent'])
        self.assertFalse((self.project / 'candidates').exists())

    def test_contract_change_invalidates_grant_even_for_same_board_and_plan_id(self):
        before = self.plan()
        self.grant()
        with patch.object(candidate_contracts, 'VERSION', candidate_contracts.VERSION + '.next'):
            with self.assertRaises(ValueError):
                self.apply()
        self.assertFalse((self.project / 'candidates').exists())
        after = self.session('get')
        self.assertEqual(after['receipts'], before['receipts'])
        self.assertEqual(after['spent'], before['spent'])
        self.assertIsNone(after['pending'])

    def test_plan_charges_reported_search_work_and_releases_remainder(self):
        view = self.plan(limits=dict(compute=400))
        receipt, = view['receipts']
        actual = receipt['raw']['spent']
        self.assertLess(actual, 400)
        self.assertEqual(receipt['actual_cost'], dict(compute=actual))
        self.assertEqual(view['spent'], receipt['history']['cost'])
        self.assertEqual(view['reserved'], {})
        self.assertEqual(view['preview']['plan']['remaining']['compute'], 400 - actual)

    def test_comparison_unavailable_after_publish_settles_as_missing_evidence(self):
        self.plan()
        self.grant()
        with patch.object(tools, 'compare', side_effect=OSError('comparison unavailable')):
            view = self.apply()
        self.assertIsNone(view['pending'])
        self.assertEqual(len(view['receipts']), 2)
        copy = view['receipts'][-1]
        self.assertTrue(copy['applied'])
        self.assertTrue((self.project / copy['source']).is_file())
        self.assertEqual(copy['status'], 'PENDING_EVIDENCE')
        self.assertIn('compare', copy['missing'])
        self.assertEqual(copy['evidence'], [])
        self.assertEqual(self.session('resume')['receipts'], view['receipts'])
