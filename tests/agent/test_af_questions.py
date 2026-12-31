"""AF-15. Keep actionable questions across tool failures and history compaction."""
import json
import os
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.model import agent_tasks, orchestrator, recall, receipts
from reda.pipeline import stages


def encoded(value):
    return json.dumps(value, ensure_ascii=False)


def question(field, text):
    return dict(field=field, question=text, impact='影响电源选择', token='PRIVATE-TOKEN',
                quotes=['PRIVATE-QUOTE'], extra=dict(text='PRIVATE-BODY'))


def step(tool, result, status='completed'):
    return dict(tool=tool, result=result, status=status)


class QuestionHistory(unittest.TestCase):
    def test_plan_then_invalid_decision_on_both_protocols(self):
        # Exercise actual planning, storage, recording and model input, offline.
        for mode in ('text', 'native'):
            with self.subTest(mode=mode), TemporaryDirectory() as folder, patch.dict(
                    os.environ, REDA_CONFIG_HOME=folder+'/config', REDA_PROJECTS=folder+'/projects',
                    REDA_REFERENCE_ROOTS=''), patch('socket.socket.connect', side_effect=AssertionError):
                project = Path(folder)/'projects'/'test'
                stages.init(project)
                calls = [('workflow_plan', dict(text='做一块 Type-C 供电的呼吸灯，单板 10 元以内，尽量小。')),
                         ('engineering_decide', dict(params='{"mode":"invalid"}')),
                         ('python_calc', dict(code='2+3'))]
                seen = []

                def infer(ctx, guide):
                    i = len(seen)
                    if mode == 'text':
                        data = json.loads(recall.encode_context(ctx))
                        seen.append([s['result'] for s in reversed(data.get('receipts', []))])
                    else:
                        seen.append([json.loads(m['content']) for m in ctx['_wire'] if m['role']=='tool'])
                    if i == len(calls):
                        return dict(answer='等待确认。')
                    name, args = calls[i]
                    if mode == 'text':
                        return dict(answer=encoded(dict(tool=name, args=args)))
                    return dict(answer='', call=calls[i],
                                assistant=dict(role='assistant', tool_calls=[dict(id=str(i))]))

                reply = orchestrator.respond(project, 'project', {}, infer, None, profile=dict(tool_mode=mode))
                self.assertEqual(len(seen), 4)
                self.assertEqual(reply['steps'][1]['status'], 'error')
                self.assertIn('error', seen[2][1])
                first = seen[1][0]
                self.assertEqual(first['next_questions'][0]['field'], 'runtime')
                for plan in (seen[2][0], seen[3][0]):
                    self.assertEqual(plan['evidence_id'], first['evidence_id'])
                    self.assertFalse(plan['authorized'])
                    self.assertEqual(plan['next_questions'], first['next_questions'])
                self.assertNotIn('"token"', encoded(seen))
                self.assertNotIn('"quotes"', encoded(seen))
                self.assertLessEqual(len(encoded(seen[3][0])), 700)
                _, source = agent_tasks.previous(project, 'project', first['evidence_id'], {'workflow_plan'})
                binding = source['suggestions']['questions'][0]['token']
                self.assertTrue(binding)
                self.assertNotIn(binding, encoded(seen))
                self.assertNotIn(binding, reply['answer'])

    def test_long_proposal_prioritizes_suggestions_before_acceptance(self):
        data = dict(evidence_id='e'*64, authorized=False, criteria=['H2.led']*800,
                    ready=['ask.runtime'], questions=[question('runtime', '重复'), question('color', '颜色？')],
                    next_questions=[question('runtime', '是否需要续航？'), question('pricing', '预算含板吗？')],
                    missing=['spec.md'], review=dict(raw='PRIVATE-REVIEW'*500))
        original = deepcopy(data)
        compact = receipts._compact(data, 'workflow_propose')
        self.assertLessEqual(len(encoded(compact)), 2200)
        self.assertTrue(compact['truncated'])
        self.assertNotIn('PRIVATE', encoded(compact))
        brief = receipts._brief(step('workflow_propose', compact))
        self.assertLessEqual(len(encoded(brief)), 700)
        self.assertEqual([q['field'] for q in brief['next_questions']], ['runtime', 'pricing'])
        self.assertEqual(brief['next_questions'][0]['impact'], '影响电源选择')
        self.assertEqual([q['question'] for q in brief['questions']], ['颜色？'])
        self.assertEqual(brief['missing'], ['spec.md'])
        self.assertEqual(brief['evidence_id'], data['evidence_id'])
        self.assertFalse(brief['authorized'])
        self.assertEqual(data, original)

    def test_decision_missing_inputs_and_bounded_questions(self):
        source = dict(mode='wish', authorized=False, snapshot='a'*64, status='DRAFT',
                      questions=[question('input_v', '输入电压？'), '电流上限？',
                                 question('size', '尺寸？'+'\x01"\\'*800), '多余问题'],
                      unknown=['load', 'input_v'], missing=['measurements.csv'],
                      blockers=['safety'], candidates=['PRIVATE-BODY'*600])
        result = receipts.summarize('engineering_decide', source)
        brief = receipts._brief(step('engineering_decide', dict(result, evidence_id='f'*64), 'DRAFT'))
        self.assertLessEqual(len(encoded(brief)), 700)
        self.assertNotIn('PRIVATE', encoded(brief))
        self.assertEqual(brief['questions'][0]['question'], '输入电压？')
        self.assertEqual(brief['questions'][1], '电流上限？')
        self.assertLessEqual(len(brief['questions']), 3)
        for key in ('mode', 'status', 'snapshot', 'unknown', 'missing', 'blockers', 'authorized'):
            self.assertEqual(brief[key], source[key])

    def test_short_and_readonly_receipts_keep_tokens_in_source_only(self):
        ask = question('runtime', '是否需要续航？')
        stage = dict(next_questions=[ask], ready=['ask.runtime'], authorized=False, token='PRIVATE-TOKEN')
        full = dict(acceptance=dict(questions=[], criteria=[]), execution_plan=dict(ready=stage['ready']),
                    suggestions=dict(questions=[ask]))
        wish = dict(questions=[ask], mode='wish', unknown=['runtime'], authorized=False,
                    replies=dict(color=dict(text='PRIVATE-ANSWER', token='PRIVATE-REPLY')))
        for tool, value in [('workflow_plan', stage), ('workflow_plan', full), ('engineering_decide', wish)]:
            with self.subTest(tool=tool, fields=list(value)):
                original = deepcopy(value)
                result = receipts._compact(value, tool)
                self.assertNotIn('PRIVATE', encoded(result))
                self.assertIn('是否需要续航？', encoded(result))
                self.assertFalse(result['authorized'])
                self.assertEqual(value, original)

    def test_gaps_with_stage_and_verification_survive_both_limits(self):
        for tool, key in [('engineering_decide', 'cards'), ('engineering_progress', 'issues')]:
            with self.subTest(tool=tool):
                row = dict(number='P1', verification='BLOCKED', missing=['spec.md'], evidence='PRIVATE'*900)
                source = dict(evidence_id='c'*64, revision='b'*64, authorized=False, production='BLOCKED',
                              next_check='P1', gaps=['P1', 'P2'], **{key:[row]})
                result = receipts._compact(source, tool)
                brief = receipts._brief(step(tool, result))
                for value in (result, brief):
                    self.assertNotIn('PRIVATE', encoded(value))
                    self.assertEqual(value[key][0], dict(number='P1', verification='BLOCKED', missing=['spec.md']))
                    for field in ('evidence_id', 'revision', 'authorized', 'production', 'next_check', 'gaps'):
                        self.assertEqual(value[field], source[field])

    def test_stage_plan_without_evidence_and_native_batch_pairing(self):
        plan = step('workflow_plan', dict(authorized=False, next_questions=[question('load', '负载类型？')],
                                          questions=['次要问题']*200))
        failed = step('engineering_decide', dict(error='缺少参数', code='invalid_arguments'), 'error')
        steps = [plan, failed, step('python_calc', dict(value=5)), step('read_input', dict(excerpt='x'*900))]
        wire = []
        for batch in ((0, 1), (2,), (3,)):
            wire.append(dict(role='assistant', tool_calls=[dict(id=str(i)) for i in batch]))
            wire.extend(dict(role='tool', tool_call_id=str(i), content=encoded(steps[i]['result']),
                             _error=steps[i]['status']=='error') for i in batch)
        original = deepcopy((wire, steps))
        for count in (3, 4):
            with self.subTest(count=count):
                messages = wire[:2*count-1]
                packed = receipts._model_wire(messages, steps[:count])
                self.assertEqual(packed[0], messages[0])
                self.assertEqual(packed[1]['tool_call_id'], '0')
                self.assertEqual(packed[2:], messages[2:])
                self.assertNotIn('PRIVATE', packed[1]['content'])
                result = json.loads(packed[1]['content'])
                self.assertEqual(result['next_questions'][0]['question'], '负载类型？')
                if count == 4:
                    self.assertLessEqual(len(encoded(result)), 700)
        self.assertEqual((wire, steps), original)

    def test_text_window_keeps_latest_page_and_earlier_questions(self):
        latest = step('read_input', dict(excerpt='新'*2100, next=dict(excerpt='page2')))
        noise = step('lookup_record', dict(value='原文'*1000))
        plan = step('workflow_plan', dict(authorized=False, evidence_id='b'*64,
                                          next_questions=[question('fan_rating', '风扇额定电流？')]))
        plan['args'] = dict(text='PRIVATE-ARGS')
        steps = [latest, noise, plan]
        context = dict(receipts=steps, operation_index=receipts.operation_index(steps[::-1]), evidence='z'*12000)
        original = deepcopy(context)
        raw = recall.encode_context(context)
        data = json.loads(raw)
        self.assertLessEqual(len(raw), 10000)
        self.assertEqual(data['operation_index'], context['operation_index'])
        self.assertEqual(data['receipts'][0], latest)
        self.assertEqual(data['receipts'][1]['number'], 1)
        self.assertLessEqual(len(recall._encode(data['receipts'])), 3400)
        self.assertIn('风扇额定电流？', encoded(data['receipts']))
        self.assertNotIn('PRIVATE', raw)
        self.assertIn(dict(omitted_steps=1), data['receipts'])
        for limit in (2, 128, 600, 2800):
            short = recall.encode_context(context, limit=limit)
            self.assertLessEqual(len(short), limit)
            self.assertNotIn('PRIVATE', short)
            self.assertIsInstance(json.loads(short).get('receipts', []), list)
        self.assertEqual(context, original)

    def test_omitted_failed_or_stale_steps_cannot_supply_questions(self):
        stale = dict(next_questions=[question('input_v', '已失效的问题？')])
        page = step('lookup_record', dict(value='x'*2000))
        for status in ('error', 'stale', 'approval_required', 'access_denied'):
            with self.subTest(status=status):
                rows = [page, page, step('workflow_plan', stale, status)]
                packed = json.loads(recall.encode_context(dict(receipts=rows)))
                self.assertEqual(packed['receipts'], [page, dict(omitted_steps=2)])
