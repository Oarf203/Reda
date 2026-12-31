"""AM-11. Interrupt after a real local publication using the isolated editor fixture."""
import json
import unittest
from unittest.mock import patch

from reda.model import orchestrator, stage_tools, turn_guidance
from reda.model.receipts import _compact
from reda.pipeline import stages
from reda.schematic import workflow
from tests.eda import test_ac15_16_schematic as fixtures


class ReceiptRecovery(unittest.TestCase):
    def setUp(self):
        self.eda = fixtures.Native()
        self.addCleanup(self.eda.doCleanups)
        self.eda.setUp()
        self.root = self.eda.root

    def interrupt(self, change=False):
        tick = [0.0]
        calls = []
        render = workflow.build

        def long_draw(*args, **kwargs):
            result = render(*args, **kwargs)
            tick[0] += 326.535
            if change:
                (self.root/'design.json').write_text('{}')
            return result

        def ask(ctx, prompt):
            calls.append('ask')
            self.assertEqual(calls, ['ask'])
            return dict(answer=json.dumps(dict(tool='draw_native',args=dict(mode='source'))))

        with patch.object(workflow,'build',side_effect=long_draw) as build, \
                patch('reda.model.orchestrator.time.monotonic', side_effect=lambda:tick[0]):
            out = orchestrator.respond(self.root,'P4',{},ask,None,question='画原生图并核对网表',
                                       profile=dict(tool_mode='text',max_seconds=300))
            build.assert_called_once()
        self.assertEqual((out['reason'],out['status']),('budget_limit','unverified'))
        self.assertEqual([s['status'] for s in out['steps']], ['pass'])
        self.assertEqual(stages.read_stage(self.root,'P4')['status'],'pending')
        return out['answer'].split('\n\n执行回执')[0]

    def test_timeout_keeps_result_and_distinguishes_stage_check(self):
        text = self.interrupt()
        self.assertIn('原理图已保存',text)
        self.assertIn('4 个引脚',text)
        self.assertIn('网表',text)
        self.assertIn('时间上限',text)
        self.assertNotIn('工序通过',text)
        self.assertFalse((self.root/'reviews').exists())
        self.assertEqual(stage_tools.execute(self.root,'P4','check_netlist',{})['status'],'passed')

    def test_changed_input_stops_resume(self):
        text = self.interrupt(change=True)
        self.assertIn('重新核对',text)
        self.assertNotIn('原理图已保存',text)
        self.assertNotIn('继续网表',text)

    def test_inherited_or_invalid_steps_do_not_claim_current_work(self):
        data = workflow.build(self.root)
        step = dict(tool='draw_native',status='pass',result=data)
        bad = [dict(step,replayed=True),dict(step,reused=True),dict(step,status='error'),
               dict(step,result=dict(data,authorized=True)),dict(step,result=dict(data,level='L2')),
               dict(step,result=dict(data,revision='a'*64)),dict(step,result=dict(data,release='PASS')),
               dict(step,result=dict(data,error='partial')),dict(step,result=dict(data,replayed=True))]
        for steps,prior in [([step],1),([step,dict(step,status='BLOCKED')],0)]+[([s],0) for s in bad]:
            answer = dict(reason='budget_limit',answer='停止')
            turn_guidance.fallback(answer,steps,project=self.root,stage='P4',inherited=prior)
            self.assertNotIn('原理图已保存',answer['answer'])

    def test_missing_access_and_stage_failure_do_not_offer_a_blind_rerun(self):
        step = dict(tool='draw_native',status='pass',result=workflow.build(self.root))
        read = stages.read_stage
        for status,text in [('skipped','已停用'),('blocked','检查未通过'),('failed','检查未通过'),
                            ('checking','等待'),('running','等待')]:
            def state(project,stage,**kwargs):
                return dict(id=stage,status=status) if stage=='P4' else read(project,stage,**kwargs)
            with patch.object(stages,'read_stage',side_effect=state):
                answer = dict(reason='model_error',answer='中断')
                turn_guidance.fallback(answer,[step],project=self.root,stage='P4')
                self.assertIn(text,answer['answer'])
                self.assertNotIn('继续网表',answer['answer'])
        with patch('reda.core.security.denied_actions',return_value={'read'}), patch.object(workflow,'inspect') as inspect:
            answer = dict(reason='budget_limit',answer='中断')
            turn_guidance.fallback(answer,[step],project=self.root,stage='P4')
            inspect.assert_not_called()
            self.assertNotIn('原理图已保存',answer['answer'])

    def test_superseded_registration_is_not_a_failure_of_the_new_drawing(self):
        from reda.engine.project_view import overview
        first = self.eda.build()
        self.assertEqual(stages.run(self.root,'P4')['status'],'passed')
        second = self.eda.build(previous=first['revision'])
        self.assertNotEqual(first['revision'],second['revision'])
        state = next(s for s in overview(self.root)['stages'] if s['id']=='P4')
        self.assertEqual((state['status'],state['registration']['state']),('blocked','ready'))
        self.assertEqual(state['registration']['revision'],second['revision'])
        step = dict(tool='draw_native',status='pass',result=second)
        answer = dict(reason='budget_limit',answer='中断')
        turn_guidance.fallback(answer,[step],project=self.root,stage='P4')
        self.assertIn('继续网表核对',answer['answer'])
        self.assertNotIn('检查未通过',answer['answer'])
        self.assertNotIn('已登记',answer['answer'])
        self.assertEqual(stages.read_stage(self.root,'P4')['native_revision'],first['revision'])

    def test_disabled_check_does_not_offer_an_inactive_button(self):
        from reda.core.jsonio import store
        step = dict(tool='draw_native',status='pass',result=self.eda.build())
        store(self.root/'.pipeline/extensions.json',dict(P4=dict(skills=[],disabled=['check_netlist'])))
        answer = dict(reason='budget_limit',answer='中断')
        turn_guidance.fallback(answer,[step],project=self.root,stage='P4')
        self.assertIn('原理图已保存',answer['answer'])
        self.assertIn('插件',answer['answer'])
        self.assertNotIn('继续网表',answer['answer'])

    def test_long_results_keep_identity_and_check_is_not_repeated(self):
        data = workflow.build(self.root)
        receipt = _compact(dict(data,pending=['长'*5000]),'draw_native')
        self.assertEqual(receipt['pins'],4)
        self.assertLessEqual(len(json.dumps(receipt,ensure_ascii=False)),2200)
        step = dict(tool='draw_native',status='pass',result=receipt)
        checked = stage_tools.execute(self.root,'P4','check_netlist',{})
        answer = dict(reason='model_error',answer='中断')
        turn_guidance.fallback(answer,[step,dict(tool='check_netlist',status='passed',result=checked)],
                               project=self.root,stage='P4')
        self.assertIn('网表检查已登记',answer['answer'])
        self.assertNotIn('继续网表',answer['answer'])
