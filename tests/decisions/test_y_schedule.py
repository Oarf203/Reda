"""Y-01..04/15 public dispatch: execution is not evidence or approval."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda import caba, knowledge
from reda.caba import ledger
from reda.model.receipts import summarize


def run(data, **options):
    return caba.evaluate(dict(data, mode='knowledge', adaptive=options))


def example():
    return dict(snapshot='rev1', review=[12,37,55],
                checks=[dict(id='rail', rule=33, subject='U2', unit='V', allowed=[4,6],
                             kind='operating_range', source='manual', when={'direct': True},
                             measurement=dict(snapshot='rev1', interval=[2,5],
                                              source='netlist', unit='V'))],
                facts=dict(direct=True), design=dict(text='给电池供电的控制器设计电源'))


class Schedule(unittest.TestCase):
    def test_replay(self):
        from scripts.acceptance.y_acceptance import replay
        self.assertTrue(replay()['ok'])

    def test_acceptance_never_inherits_pure_results(self):
        data=knowledge.example()
        run(data,goal='compare',policy='adaptive')
        warm=run(data,goal='compare',policy='adaptive')
        self.assertGreater(warm['scheduling']['stats']['subtask_hits'],0)
        for policy in ('full','shadow','adaptive'):
            complete=run(data,goal='acceptance',policy=policy)
            self.assertEqual(complete['scheduling']['stats']['subtask_hits'],0)
            self.assertEqual(complete['findings'],warm['findings'])
        del data['snapshot']
        self.assertEqual(run(data,policy='adaptive')['scheduling']['stats']['subtask_hits'],0)

    def test_early_witness_and_reopening(self):
        data = example()
        before = run(data, policy='adaptive', goal='blocker')
        self.assertEqual(before['selected'], 'check.rail')
        self.assertEqual(before['scheduling']['pending'], ['domain.design'])
        self.assertEqual(before['scheduling']['actual_cost']['steps'], 0)
        for edited in [dict(snapshot='rev2'), dict(facts={}), dict(facts={'direct':False})]:
            fresh = run(dict(data,**edited), policy='adaptive', goal='blocker')
            self.assertNotEqual(before['scheduling']['plan_id'],fresh['scheduling']['plan_id'])
            self.assertFalse(fresh['scheduling']['pending'])
            facts={r['id']:r['status'] for r in fresh['findings']}
            if edited.get('facts',{}).get('direct') is False:
                self.assertNotIn('check.rail', facts)
            else:
                self.assertEqual(facts['check.rail'], 'unknown')
                self.assertIn('check.rail', fresh['blockers'])
            self.assertEqual(fresh['scheduling']['actual_cost']['steps'],1)
            self.assertEqual(fresh['scheduling']['stats']['skipped'],int(edited.get('facts',{}).get('direct') is False))
            self.assertFalse(fresh['authorized'])
        again = run(data, goal='acceptance', policy='adaptive')
        self.assertFalse(again['scheduling']['pending'])
        self.assertEqual(again['findings'],run(data, policy='full')['findings'])
        self.assertEqual(again['production'],'BLOCKED')

    def test_shadow_does_not_run_twice_or_drop_conflict(self):
        from reda.knowledge import design
        finding = dict(id='bad', status='conflict', reason='双方输入不同', subjects=['X'],
                       level='hard', risk='high', rules=[19], title='冲突', next='复核')
        with patch.object(design,'evaluate',return_value=[finding]) as call:
            x=run(example(),goal='blocker',policy='shadow')
            call.assert_called_once()
        self.assertEqual(x['scheduling']['shadow_missed'],['bad'])
        self.assertIn('bad',x['blockers'])
        self.assertFalse(x['scheduling']['pending'])
        self.assertEqual(summarize('engineering_decide',x)['scheduling']['policy'],'shadow')

    def test_budget_not_cost_class(self):
        data = dict(example(), max_cost=0)
        for policy in ('adaptive','full','shadow'):
            with patch('reda.knowledge.design.evaluate',side_effect=AssertionError):
                result = run(data, policy=policy, budget=dict(steps=0,money=0,external_calls=0))
            self.assertEqual(result['scheduling']['pending'], ['domain.design'])
            self.assertEqual(result['scheduling']['external_calls'],0)
            self.assertIsNone(result['proposal_request'])
            self.assertIn('check.rail',result['blockers'])
        self.assertEqual(run(data)['scheduling']['actual_cost']['steps'],1)

    def test_focus_and_invalid_options(self):
        data = dict(example(),experience={'blocks':{'power':['U1']}})
        view = run(data, goal='compare',policy='adaptive',focus='experience')
        self.assertEqual(view['scheduling']['pending'],['domain.design'])
        self.assertEqual(view['status'],'BLOCKED')
        for options in [dict(goal='acceptance',focus='power'),dict(policy='ok'),
                        dict(offset=6),dict(offset=1200),dict(budget={'steps':True}),
                        dict(budget={'money':-1}),dict(budget={'external_calls':.5}),
                        dict(authorized=True),dict(hits=12)]:
            with self.subTest(options), self.assertRaises(ValueError):
                run(data,**options)

    def test_pages_disjoint_complete_and_resumable(self):
        data = dict(review=list(range(1,67)))
        offset=0
        collected=[]
        while offset is not None:
            result=run(data,offset=offset)
            page=result['scheduling']
            if not offset:
                plan=page['plan_id']
            self.assertEqual(page['plan_id'],plan)
            self.assertEqual(page['previous_offset'],offset-12 if offset else None)
            self.assertEqual(page['eligible'],66)
            self.assertEqual(len(result['findings']),66)
            self.assertIsNone(result['proposal_request'])
            collected.extend(page['page_ids'])
            offset=page['next_offset']
        self.assertEqual(collected,[r['id'] for r in result['findings']])
        self.assertEqual(len(set(collected)),66)
        self.assertEqual(run(data,offset=12)['scheduling']['page_ids'],collected[12:24])

    def test_handoff_matches_window_never_transfers_approval(self):
        data = dict(design=dict(parts=[{'ref':f'U{i}', 'mpn':'NE555P'} for i in range(25)]))
        first=run(data,policy='full')
        self.assertGreater(first['scheduling']['eligible'],40)
        for offset in (0,12):
            result=run(data,offset=offset)
            draft=result['proposal_request']
            self.assertEqual([c['condition']['topic'] for c in draft['decision']['claims']],
                             result['scheduling']['page_ids'])
            self.assertFalse(caba.evaluate(draft)['authorized'])

    def test_all_thermal_rows_survive_paging_and_exact_reuse(self):
        one=knowledge.example()['production']['thermal'][0]
        data=dict(snapshot='many',production={'thermal':[dict(one,ref=f'Q{k}') for k in range(50)]})
        full=run(data,policy='full')
        self.assertEqual(sum(r['id'].startswith('production.thermal.') for r in full['findings']),50)
        for _ in range(2):
            self.assertEqual(run(data,policy='adaptive')['findings'],full['findings'])

    def test_study_boolean_backwards_compatible(self):
        args=dict(mode='study',formula='x+y',x=[1,2],y=[3,4],limit=3)
        old=caba.evaluate(dict(args,adaptive=True))
        self.assertNotIn('scheduling',old)
        new=caba.evaluate(dict(args,adaptive=dict(policy='adaptive',goal='blocker'),fit=True))
        self.assertEqual(new['status'],old['status'])
        self.assertFalse(new['authorized'])

    def test_session_starts_fresh_and_respects_preview_cap(self):
        from reda.caba import proposals
        args=dict(mode='study',formula='x+y',x=[1,2],y=[3,4],limit=6,
                  adaptive=dict(policy='adaptive',goal='blocker',budget={'steps':2}))
        draft=proposals.expand({'task':args})
        self.assertEqual(draft['inputs']['study']['budget'],2)
        self.assertEqual(draft['goals'][0]['params']['choice'],'first_counterexample')
        self.assertTrue(caba.evaluate(dict(mode='propose',**draft))['plan']['selected'])
        with self.assertRaises(ValueError):
            proposals.expand({'task':dict(args,resume={})})
        with self.assertRaises(ValueError):
            proposals.expand({'task':dict(args,archive={})})
        with self.assertRaises(ValueError):
            proposals.expand({'task':dict(args,adaptive=dict(budget={'steps':0}))})

    def test_external_cost_ledger_pause_and_replay(self):
        project=Path(self.enterContext(TemporaryDirectory()))
        cost={'external_calls':1, 'money':0.2}
        ledger.start(project,'session','r1',{},dict(limits=cost))
        ledger.begin(project,'session','first','ask',cost)
        ledger.pause(project,'session')
        for _ in range(2):
            row=ledger.finish(project,'session','first',{'receipt_id':'rc'},cost)
            self.assertEqual(row['spent'],cost)
        with self.assertRaises(ValueError):
            ledger.resume(project,'session','r2')
        ledger.resume(project,'session','r1')
        with self.assertRaises(ValueError):
            ledger.begin(project,'session','second','ask',cost)
        with self.assertRaises(ValueError):
            ledger.start(project,'bad','r1',{},dict(limits=dict(external_calls=1.5)))
