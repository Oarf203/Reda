import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from reda.model import recall, receipts
from reda.model.contract_errors import Failure


def recorded(tool, args, result):
    with patch('reda.engine.operations.record'):
        return receipts.record_step(None, 'P3', Mock(), Mock(), [], tool, args,
                                    (result, 2), False, 1, 1, 1, 1)


class TurnIndex(unittest.TestCase):
    def test_orchestrator_passes_proposal_and_reused_lookup_to_both_protocols(self):
        from reda.model import orchestrator
        from reda.pipeline import shared, stages
        for mode in ('text', 'native'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                project = Path(folder)/'sample'
                stages.init(project)
                shared.operate(project, 'P0', 'publish_record',
                               dict(key='REQ', value='长原文'*950, evidence='e'))
                proposal = dict(key='REQ', version=1, value='候选内容', reason='修改理由', evidence='e')
                calls = [('request_change', proposal), ('lookup_record', dict(key='REQ')),
                         ('lookup_record', dict(key='REQ', version=1))]
                contexts = []

                def infer(context, guide):
                    i = len(contexts)
                    contexts.append(json.loads(recall.encode_context(context)))
                    if i==len(calls):
                        return dict(answer='待审批')
                    tool, args = calls[i]
                    if mode=='text':
                        return dict(answer=json.dumps(dict(tool=tool, args=args)))
                    return dict(answer='', call=calls[i], assistant=dict(tool_calls=[dict(id=str(i))]))

                reply = orchestrator.respond(project, 'P3', {}, infer, None, profile=dict(tool_mode=mode))
                self.assertEqual(len(contexts), 4)
                self.assertNotIn('operation_index', contexts[0])
                self.assertEqual([len(c['operation_index']) for c in contexts[1:]], [1, 2, 3])
                index = contexts[-1]['operation_index']
                self.assertEqual(index[0]['id'], reply['steps'][0]['result']['id'])
                self.assertEqual(index[-1]['reused_from'], 2)
                self.assertTrue(all(r['target']=='REQ' and r['version']==1 for r in index))
                self.assertNotRegex(str(index), '长原文|候选内容|修改理由')
                if mode=='text':
                    self.assertEqual(contexts[-1]['receipts'][-1], dict(omitted_steps=2))

    def test_text_and_native_keep_early_proposal_and_reuse(self):
        proposal = dict(id='a1b2c3', status='proposed')
        args = dict(key='REQ-限流', version=3, value='私人正文', evidence='私人依据', reason='私人原因')
        first = recorded('request_change', args, proposal)
        self.assertEqual(first['result'], proposal)
        lookup = recorded('lookup_record', dict(key=args['key']),
                          dict(key=args['key'], version=3, current_version=3, value='私人原文'))
        steps = [first, lookup, dict(lookup, reused=True, reused_from=2)]
        steps += [dict(tool='read_input', status='completed', targets=[f'file{i}.md'],
                       result=dict(excerpt='x'*2000)) for i in range(4)]
        original = deepcopy(steps)
        index = receipts.operation_index(steps)
        self.assertEqual([r['number'] for r in index], list(range(1, 8)))
        self.assertEqual(index[0], dict(number=1, tool='request_change', target=args['key'],
                                       version=3, status='proposed', id=proposal['id']))
        self.assertEqual(index[2]['reused_from'], 2)
        self.assertNotIn('私人', str(index))
        noise = 'x'*16000
        for native in (False, True):
            context = dict(id='P3', operation_index=index, evidence=noise, checkpoint=noise,
                           shared=dict(changes=[], records=[]), capabilities=dict(tools=['read_input']))
            if native:
                context.update(_wire=[dict(content='私人参数')], _allowed=['read_input'])
            else:
                context['receipts'] = list(reversed(steps))
            raw = recall.encode_context(context)
            self.assertLessEqual(len(raw), 10000)
            data = json.loads(raw)
            self.assertEqual(data['operation_index'], index)
            self.assertNotIn('私人', raw)
            if native:
                self.assertNotIn('receipts', data)
            else:
                self.assertEqual(data['receipts'], [steps[-1], dict(omitted_steps=6)])
        self.assertEqual(steps, original)

    def test_no_raw_parameters_error_data_or_nested_bodies(self):
        denied = recorded('lookup_record', dict(key='私人记录', version=88),
                          Failure('access_denied', '私人报错', key='私人记录', id='私人标识'))
        steps = [denied,
                 dict(tool='board_query', status='completed', query='私人查询', args=dict(key='私人编号'),
                      result=dict(boards=[dict(file='私人路径')], excerpt='私人摘要')),
                 dict(tool='delegate', status='completed', result=dict(stage='4', answer='私人对话')),
                 dict(tool='cite_record', status='completed', result=dict(cited='VIN', version=2),
                      reused=True, reused_from=True),
                 dict(tool='request_change', status='denied', targets=['私人目标'], result=dict(id='私人编号')),
                 dict(tool='lookup_record', status='completed', code='access_denied',
                      result=dict(key='私人编号', version=1))]
        index = receipts.operation_index(steps)
        self.assertNotIn('私人', str(index))
        self.assertEqual(index[0], dict(number=1, tool='lookup_record', status='error'))
        self.assertEqual(index[2]['target'], '4')
        self.assertEqual((index[3]['target'], index[3]['version']), ('VIN', 2))
        self.assertNotIn('reused_from', index[3])
        for row in index[4:]:
            self.assertEqual(set(row), {'number', 'tool', 'status'})
        self.assertEqual(receipts.operation_index([]), [])

    def test_full_turn_oversize_locators_and_small_windows(self):
        steps = [dict(tool='request_change', status='proposed', targets=['REQ-A'], base=4,
                      result=dict(id='0123456789abcdef'))]
        steps += [dict(tool='read_input', status='completed', targets=['长'*5000+str(i)+'.md'],
                       result=dict(sha256='f'*64), reused=True, reused_from=2)
                  for i in range(2, 65)]
        index = receipts.operation_index(steps)
        self.assertEqual(len(index), 64)
        self.assertLessEqual(len(index[-1]['target']), 96)
        context = dict(operation_index=index, receipts=[dict(result='z'*3350)],
                       evidence='x'*20000, progress='x'*5000)
        original = deepcopy(context)
        full = json.loads(recall.encode_context(context))
        packed = full['operation_index']
        rows = [dict(zip(packed['columns'], row)) for row in packed['rows']]
        self.assertEqual([row['number'] for row in rows], list(range(1, 65)))
        self.assertEqual(rows[0]['id'], '0123456789abcdef')
        self.assertEqual(rows[-1]['reused_from'], 2)
        self.assertEqual(full['receipts'], context['receipts'])
        for limit in (2, 64, 512, 1800, 10000):
            raw = recall.encode_context(context, limit=limit)
            self.assertLessEqual(len(raw), limit)
            section = json.loads(raw).get('operation_index')
            if limit >= 512:
                self.assertIn('read_input', str(section))
            self.assertNotIn('excerpt', str(section))
        self.assertEqual(context, original)
        tail = receipts.operation_index(steps*2)
        self.assertEqual([row['number'] for row in tail], list(range(65, 129)))

    def test_full_turn_preserves_proposal_ids_and_latest_receipt(self):
        steps = [dict(tool='request_change', status='proposed', targets=['REQ-'+str(i)+'x'*70],
                      base=100+i, result=dict(id=f'{i:016x}')) for i in range(64)]
        noise = 'z'*4000
        facts = recall.fact_context(dict(facts=[dict(key=f'R{i}',version=1,value=noise,evidence=noise)
                                                 for i in range(25)]))
        context = dict(operation_index=receipts.operation_index(steps), facts=facts,
                       id='P3', project=noise, status='pending', progress=noise, evidence=noise,
                       current_draft=noise, receipts=[dict(result='x'*3350),*reversed(steps)])
        raw = recall.encode_context(context)
        self.assertLessEqual(len(raw), 10000)
        data = json.loads(raw)
        self.assertEqual(data['facts'], facts)
        self.assertEqual(data['receipts'][0], context['receipts'][0])
        index = data['operation_index']
        rows = [dict(zip(index['columns'], row)) for row in index['rows']]
        self.assertEqual([(r['number'], r['version'], r['id']) for r in rows],
                         [(i+1, 100+i, f'{i:016x}') for i in range(64)])


class SharedReceipts(unittest.TestCase):
    def test_short_receipts_are_unchanged(self):
        for value in (dict(records=[dict(key='R', version=1)],
                           changes=[dict(id='abc', key='R', status='proposed', base=1, reason='热')]),
                      dict(key='R', version=1, current_version=2, historical=True, value='原文')):
            self.assertIs(receipts._compact(value), value)

    def test_short_change_survives_long_record_with_review_details(self):
        change = dict(id='c1', key='REQ', status='review', base=1,
                      pending=[['P2', 'REQ']], decision_reason='已采纳')
        view = dict(records=[dict(key='REQ', version=2, value='x'*3000)], changes=[change])
        compact = recorded('shared_status', {}, view)['result']
        self.assertEqual(compact['changes'], [change])
        self.assertEqual(compact['records'], [dict(key='REQ', version=2)])

    def test_visible_changes_before_record_bodies_and_closed_history(self):
        changes = [dict(id='pending', key='VIN', base=1, status='review', evidence='x'*3000)]
        changes += [dict(id=str(i), key='VOUT', base=i, status='closed') for i in range(1, 80)]
        changes.append(dict(id='new', key='VOUT', base=80, status='proposed', reason='y'*3000))
        view = dict(records=[dict(key='VIN', value='z'*3000, version=2)],
                    discoverable=[dict(key='未打开记录', version=1)], changes=changes)
        original = deepcopy(view)
        step = recorded('shared_status', {}, view)
        compact = step['result']
        self.assertTrue(step['truncated'])
        self.assertLessEqual(len(json.dumps(compact, ensure_ascii=False)), 2200)
        self.assertEqual(compact['open_change_count'], 2)
        self.assertEqual(compact['change_count'], len(changes))
        self.assertEqual(compact['changes'][:2], [
            dict(id='new', key='VOUT', base=80, status='proposed'),
            dict(id='pending', key='VIN', base=1, status='review')])
        self.assertNotIn('未打开记录', str(compact))
        self.assertEqual(receipts._brief(step), compact)
        self.assertEqual(view, original)

    def test_long_historical_lookup_keeps_both_versions(self):
        locator = dict(key='REQ-温升', version=3, current_version=8, historical=True, owner='P0')
        step = recorded('lookup_record', dict(key=locator['key'], version=3),
                        dict(value='\x01'*3000, evidence='x'*3000, **locator))
        compact = step['result']
        self.assertLessEqual(len(json.dumps(compact, ensure_ascii=False)), 2200)
        for key, value in locator.items():
            self.assertEqual(compact[key], value)
        self.assertEqual(receipts.operation_index([step])[0]['version'], 3)
        head = receipts._compact(dict(value='x'*3000, key='REQ', version=9))
        self.assertEqual((head['key'], head['version']), ('REQ', 9))
