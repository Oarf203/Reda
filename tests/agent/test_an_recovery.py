"""AN-03/04. Turn-local corrections must preserve prior work and approval gates."""
import json
import unittest
from unittest.mock import patch

from reda.core.expression import calculate
from reda.model import orchestrator, tool_errors, turn_guidance
from tests.agent import test_agent_runtime, test_ad_protocol
from tests.analysis.test_an_divider import dual
from tests.eda.test_an_passives import devices
from reda.model.pages import Pages
from reda.schematic import native


class Calculation(unittest.TestCase):
    setUp,run_calls = (getattr(test_agent_runtime.RuntimeTests,k) for k in ('setUp','run_calls'))

    def test_failure_codes_not_selected_by_exception_text(self):
        for expr,code in [('x=1','calc_shape'),('sum([1,2])','calc_shape'),('1+','calc_shape'),
                          ('log(-1)','calc_domain'),('1/0','calc_domain'),('exp(2000)','calc_limit'),
                          ('+1'*200,'calc_limit'),('sqrt()','calc_shape')]:
            with self.subTest(expr=expr), self.assertRaises(ValueError) as ctx:
                calculate(expr)
            self.assertEqual(tool_errors.classify('python_calc',ctx.exception)['code'],code)
            spoofed = tool_errors.classify('python_calc',ValueError(str(ctx.exception)))
            self.assertEqual(spoofed['code'],'tool_failed')

    def test_two_errors_then_correct_and_switch_to_structured_sweep(self):
        prompts = []
        replies = iter([('python_calc',dict(code=x)) for x in ('2*3','x=1','[0,1]','3*4','log(0)','1/0')]+[
            ('engineering_sweep',dict(params=json.dumps(dual()))),None])
        def infer(context,prompt):
            prompts.append(prompt)
            item = next(replies)
            return dict(answer=json.dumps(dict(tool=item[0],args=item[1])) if item else '已复算')
        r = orchestrator.respond(self.project,'project',{},infer,None)
        self.assertEqual([x.get('code') for x in r['steps']],
                         [None,'calc_shape','calc_shape',None,'calc_domain','calc_domain',None])
        self.assertEqual(r['steps'][0]['result']['value'],6)
        self.assertEqual(r['steps'][-1]['result']['cases'],512)
        for index in (3,6):
            self.assertIn('连续两次',prompts[index])
            self.assertIn('engineering_sweep',prompts[index])
        self.assertNotIn('连续两次',prompts[4])

    def test_repeated_failed_request_stops_before_third_identical_attempt(self):
        calls = [('python_calc',dict(code=v)) for v in ('4*3','1/0','log(-1)','1/0')]
        r = self.run_calls(*calls)
        self.assertEqual(r['reason'],'duplicate_call')
        self.assertEqual(len(r['steps']),3)
        self.assertEqual(r['steps'][0]['result']['value'],12)

    def test_errors_interrupted_by_evidence_or_different_failure_are_not_consecutive(self):
        a = dict(tool='python_calc',code='calc_domain',status='error')
        b = dict(a,code='calc_shape')
        c = dict(tool='python_calc',status='completed')
        for rows in ([a,b],[a,c,a],[a,dict(a,tool='engineering_sweep')]):
            self.assertFalse(turn_guidance.calculation_hint(rows,['engineering_sweep']))
        self.assertNotIn('engineering_sweep',turn_guidance.calculation_hint([a,a],[]))

    def test_informative_budget_stop_and_intermediate_results(self):
        r = self.run_calls(*[('python_calc',dict(code=str(i))) for i in range(13)])
        self.assertEqual(len(r['steps']),12)
        self.assertIn('12',r['answer'].split('执行回执')[0])
        self.assertIn('本批未执行',r['answer'].split('执行回执')[0])


class Protocol(unittest.TestCase):
    setUp,ask,sent = (getattr(test_ad_protocol.ProtocolTests,k) for k in ('setUp','ask','sent'))

    def test_overflow_one_focused_repair_no_partial_write(self):
        self.profile.update(tool_mode='native')
        batch = [('drop-'+str(i),'publish_record',dict(key='X',value='secret-body',evidence='xyz')) for i in (1,2)]
        self.http.side_effect = [test_ad_protocol.message('',*batch) for _ in range(2)]
        with patch('reda.model.stage_tools.execute') as execute:
            result = self.ask()
        execute.assert_not_called()
        self.assertEqual(result['reason'],'protocol_mismatch')
        first,retry = self.sent()
        self.assertNotIn('secret-body',str(retry))
        self.assertLess(len(retry['tools']),len(first['tools']))
        self.assertFalse(retry['parallel_tool_calls'])
        self.assertFalse((self.project/'spec.md').exists())


class Details(unittest.TestCase):
    setUp = test_agent_runtime.RuntimeTests.setUp

    def test_large_receipt_keeps_electrical_limitations_and_version(self):
        from reda.model.receipts import _compact
        pending = [f'R{i} 缺少独立阻容要求' for i in range(1,201)]
        facts = dict(status='UNVERIFIED',total=200,checked=0,unknown=pending)
        result = dict(status='pass',scope='engineering_schematic',level='L3',revision='1'*64,parts=200,
                      chip_supply='not_applicable',device_check=dict(status='pass',passives=facts),
                      passives=facts,pending=pending,release='BLOCKED',hardware='UNVERIFIED',authorized=False)
        for name in ('draw_native','audit_native','check_netlist'):
            row = _compact(dict(status='passed',evidence=result) if name=='check_netlist' else result,name)
            self.assertLessEqual(len(json.dumps(row,ensure_ascii=False)),2200)
            item = row.get('evidence',row)
            self.assertTrue(item['truncated'])
            self.assertEqual(item['pending_count'],200)
            self.assertEqual(item['passives']['status'],'UNVERIFIED')
            for key in ('revision','chip_supply','release','hardware','authorized'):
                self.assertEqual(item[key],result[key])
        self.assertEqual(len(result['device_check']['passives']['unknown']),200)

    def setUpBatch(self):
        parts = devices()
        del parts['C17520']
        rows = [dict(query=code,status='ok',codes=[code]) for code in parts]
        data = native._batch(4,list(parts),rows,parts,set())
        pages = Pages()
        key = pages.cache('find_devices',data)['query_id']
        return pages,key,data

    def test_four_complete_codes_only_four_detail_reads_and_compact_reuse(self):
        pages,key,data = self.setUpBatch()
        prompts = []
        calls = iter([('find_devices',dict(queries=json.dumps(list(data['devices']))))]+
                     [('query_detail',dict(query_id=key,code=c)) for c in data['devices']]+
                     [('query_detail',dict(query_id=key,code=c.lower(),offset=0)) for c in data['devices']])
        def infer(context,prompt):
            prompts.append(prompt)
            name,args = next(calls)
            return dict(answer=json.dumps(dict(tool=name,args=args)))
        with patch.object(native,'find_devices',return_value=data), patch.object(Pages,'detail',autospec=True,
                side_effect=Pages.detail) as read:
            result = orchestrator.respond(self.project,'P4',{},infer,None)
        steps = result['steps']
        self.assertEqual(len(steps),9)
        self.assertEqual(read.call_count,4)
        self.assertEqual(steps[4]['result']['next_action'],'prepare_design')
        self.assertEqual(steps[4]['result']['candidates'],list(data['devices']))
        for nth,step in enumerate(steps[5:],2):
            self.assertEqual((step['reused_from'],step['attempts']),(nth,0))
            self.assertNotIn('excerpt',step['result'])
            self.assertFalse(step['result']['authorized'])
        self.assertIn('prepare_design',result['answer'].split('执行回执')[0])

    def test_permission_checked_even_if_same_page_and_digest_are_cached(self):
        from types import SimpleNamespace
        from reda.core import security
        from reda.core.contracts import ExecutionContext
        from reda.model import dispatch,part_queries
        pages,key,_ = self.setUpBatch()
        args = dict(query_id=key,code='C17604')
        first,_ = part_queries.detail(pages,[],args,())
        steps = [dict(tool='query_detail',status='completed',result=first)]
        run = ExecutionContext(self.project,'P4',False,None)
        with patch.object(security,'guard',side_effect=security.AccessDenied('已撤回')), \
                patch.object(part_queries,'detail',wraps=part_queries.detail) as read:
            result = dispatch.execute(run,'query_detail',args,'full',allowed=['query_detail'],spec={},
                 snapshot=None,pages=pages,directory=None,wake=None,budget=None,context={},
                 control=SimpleNamespace(lookup=lambda *a:None,steps=steps))
        self.assertEqual(result['code'],'access_denied')
        read.assert_not_called()
        first['sha256']='1'*64
        with self.assertRaisesRegex(ValueError,'已变化'):
            part_queries.detail(pages,steps,args,())

    def test_incomplete_part_does_not_prompt_a_design_or_hide_missing_fields(self):
        from reda.model.part_queries import detail
        pages,_,data = self.setUpBatch()
        del data['devices']['C17604']['symbol']
        key = pages.cache('find_devices',dict(data,timings_ms=dict(lookup=12)))['query_id']
        self.assertEqual(pages.cache('find_devices',dict(data,timings_ms=dict(lookup=8)))['query_id'],key)
        steps = []
        for code in data['devices']:
            row,_ = detail(pages,steps,dict(query_id=key,code=code),['prepare_design','find_devices'])
            self.assertLessEqual(len(json.dumps(row,ensure_ascii=False)),2200)
            steps.append(dict(tool='query_detail',status='completed',result=row))
        self.assertNotIn('next_action',row)
        self.assertEqual(row['missing_fields'],{'C17604':['symbol']})

    def test_pages_need_contiguous_offsets_and_complete_evidence(self):
        from reda.model.part_queries import detail
        _,_,data = self.setUpBatch()
        code = 'C17604'
        data['devices'][code]['description'] = 'A'*2400
        pages = Pages()
        key = pages.cache('find_devices',data)['query_id']
        steps = []
        def read(c,offset=0,allowed=('prepare_design','find_devices')):
            value,source = detail(pages,steps,dict(query_id=key,code=c,offset=offset),allowed)
            steps.append(dict(tool='query_detail',status='completed',result=value,reused=bool(source)))
            return value
        for c in data['devices']:
            if c!=code:
                read(c)
        self.assertNotIn('next_action',read(code,2400))
        first = read(code)
        self.assertEqual(read(code)['next_offset'],first['next_offset'])
        self.assertNotIn('next_action',first)
        self.assertEqual(read(code,first['next_offset'])['next_action'],'prepare_design')
        self.assertNotIn('next_action',read(code,allowed=()))
        pages = Pages()
        with self.assertRaises(ValueError):
            read(code)

    def test_new_conflict_blocks_reuse_and_concise_design(self):
        from reda.model.part_queries import detail
        from reda.model.catalog_design import expand_rows
        pages,key,batch = self.setUpBatch()
        args = dict(query_id=key,code='C17604')
        first,_ = detail(pages,[],args,())
        pages.cache('find_devices',dict(batch,conflicts=['C17604'],devices={},partial=True))
        with self.assertRaisesRegex(ValueError,'冲突'):
            detail(pages,[dict(tool='query_detail',result=first,status='completed')],args,())
        with self.assertRaisesRegex(ValueError,'冲突'):
            expand_rows(dict(query_ids=[key],sheets=dict(A=['R1 C17604 A B'])),pages.device_history())
