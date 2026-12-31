"""Regressions from the fan-controller dialogue. All projects are temporary."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda import requirements
from reda.caba import wish
from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import assertions, recall, receipts, thread_store
from contextlib import closing
from reda.pipeline import progress, shared, stages
from reda.schematic import draft


class Handoff(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base/'projects'/'fan'
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(self.root.parent),
                                    REDA_CONFIG_HOME=str(base/'config')))
        stages.init(self.root)

    def call(self, action, stage='project', **data):
        return dashboard(action, 'fan', stage, json.dumps(data, ensure_ascii=False))

    def ask(self, stage, reply, question='图做到哪一步了，能投板吗？'):
        with patch('reda.model.providers.settings', return_value={'active':'mock','profiles':{}}), \
             patch('reda.model.providers.ask', return_value=dict(provider='mock',model='mock',answer=reply)) as call:
            result = self.call('ask', stage, question=question)
        return result, json.loads(recall.encode_context(call.call_args.args[2]))

    def publish(self, stage='P0', key='REQ', value='双探头调速'):
        return shared.operate(self.root,stage,'publish_record',dict(key=key,value=value,evidence='待核实'))

    def draw(self, name='R1'):
        return draft.draw(self.root, data=json.dumps(dict(pins={name+'.1':'VIN',name+'.2':'GND'})))

    def test_wish_external_charger_not_battery_charging(self):
        for supply in ('手机充电头', 'USB 充电器', '手机充电宝'):
            parsed = requirements.parse(f'用{supply}供电，哪个探头更热就按哪个调风扇')
            self.assertNotIn('charging', parsed['fields'])
            self.assertTrue(parsed['fields']['fan']['value'])
            self.assertNotIn('charge_ma',[q['field'] for q in parsed['pending']])
            self.assertTrue(any('风扇' in q['query'] for q in wish._queries(parsed,[])))
        self.assertTrue(requirements.parse('用手机充电头给锂电池充电')['fields']['charging']['value'])

    def test_discovery_is_not_citation_or_adoption(self):
        self.publish('P4','BOM-候选','风扇接口候选 C12345')
        for i in range(14):
            self.publish('P0',f'REQ-{i}')
        change = shared.operate(self.root,'P2','request_change',
                  dict(key='BOM-候选',version=1,value='C99999',reason='替换',evidence='提案'))
        _, ctx = self.ask('P5','仍需核对','请复核器件封装')
        self.assertIn(['BOM-候选',1,'P4'],ctx['record_index']['heads'])
        self.assertNotIn('C12345',str(ctx['record_index']))
        found = recall.retrieve(self.root,'P5',dict(kind='records',query='C12345'))
        self.assertEqual(found['results'][0]['ref'],'BOM-候选')
        self.assertEqual(recall.retrieve(self.root,'P5',dict(kind='records',query='C99999'))['matches'],0)
        shared.operate(self.root,'project','decide_change',dict(id=change['id'],accept=True,reason='确认变更'))
        _, ctx = self.ask('P5','仍需核对','继续')
        self.assertIn(['BOM-候选',2,'P4'],ctx['record_index']['heads'])
        self.assertEqual(shared.inputs(self.root,'P5'),({},[]))
        self.assertEqual(recall.retrieve(self.root,'P5',dict(kind='records',query='C12345'))['matches'],0)

    def test_search_across_approval_boundaries_keeps_typed_part_hits(self):
        steps = [dict(tool='find_devices',status='completed',result=dict(query_id='expired-token',
                      results=[dict(query='FAN_IC',status='ok',codes=['C32908'],mpn='FAN123')],
                      devices={})),dict(tool='find_devices',status='error',
                      result=dict(code='approval_required'))]
        with closing(thread_store.connection(self.root)) as db, db:
            for i in range(3):
                turn = db.execute("INSERT INTO turns VALUES(NULL,'P4','选型','等待审批','mock','mock','now')")
                db.execute('INSERT INTO turn_tools VALUES(?,?)',(turn.lastrowid,json.dumps(steps)))
        _,ctx = self.ask('P4','待核对','刚才查到的零件型号是什么？')
        self.assertEqual(len(ctx['part_history']['items']),1)
        self.assertFalse(ctx['part_history']['authorized'])
        self.assertNotIn('expired-token',str(ctx))
        q = dict(kind='turns',query='C32908')
        results = recall.retrieve(self.root,'P4',q)
        self.assertEqual(results['matches'],1)
        page = recall.retrieve(self.root,'P4',dict(kind='turns',id=results['results'][0]['ref']))
        self.assertIn('FAN123',page['excerpt'])
        self.assertEqual(recall.retrieve(self.root,'P5',q)['matches'],0)

    def test_uncited_lookup_uses_version_pin_until_answer(self):
        self.publish('P4','BOM','v1')
        req = shared.operate(self.root,'P5','request_change',
                  dict(key='BOM',version=1,value='v2',reason='替换',evidence='提案'))
        def infer(name,question,context,*args):
            if 'receipts' not in context:
                return dict(provider='mock',model='mock',answer='{"tool":"lookup_record","args":{"key":"BOM"}}')
            shared.operate(self.root,'project','decide_change',dict(id=req['id'],accept=True,reason='确认'))
            return dict(provider='mock',model='mock',answer='BOM v1')
        with patch('reda.model.providers.settings',return_value={'active':'mock','profiles':{}}), \
             patch('reda.model.providers.ask',side_effect=infer):
            result = self.call('ask','P5',question='请复核 BOM')
        self.assertEqual(result['reason'],'snapshot_changed')
        self.assertEqual(result['steps'][0]['status'],'stale')
        self.assertNotIn('BOM v1',result['answer'])
        old = shared.operate(self.root,'P5','lookup_record',dict(key='BOM',version=1))
        self.assertEqual((old['historical'],old['current_version']),(True,2))
        self.assertEqual(shared.inputs(self.root,'P5'),({},[]))

    def test_invalid_history_is_not_part_evidence(self):
        for results in (42, [None, dict(status='ok',codes=1),dict(status='ok',codes={'C123':True})]):
            steps = [dict(tool='find_devices',status='completed',result=dict(results=results))]
            self.assertEqual(list(recall._part_rows(steps)),[])

    def test_negative_and_conditional_receipt_claims(self):
        steps = [dict(tool='check_review',status='blocked',result={})]
        for text in ('已停止派工，等待检查通过。','已核对，但不代表验收通过。','检查通过后才能继续。',
                     '它既不是检查通过，也不是本工序签认。'):
            result = dict(answer=text)
            assertions.verify(result,steps)
            self.assertNotIn('reason',result)
        result = dict(answer='已停止派工，但 DRC 已通过。')
        assertions.verify(result,steps)
        self.assertEqual(result['reason'],'missing_receipt')
        self.assertIn('前置受阻',result['answer'])
        result = dict(answer='它不是检查通过，但其余工序均检查通过。')
        assertions.verify(result,steps)
        self.assertEqual(result['reason'],'missing_receipt')

    def test_latest_validated_drawing_beats_old_claim(self):
        old = self.draw()
        latest = self.draw('R2')
        result, ctx = self.ask('project','目前是 schematic-drafts/'+old['sha256'][:8]+'…svg，46 pins / 14 nets')
        self.assertEqual(ctx['current_draft']['sha256'],latest['sha256'])
        self.assertEqual(result['reason'],'drawing_conflict')
        self.assertIn(latest['sha256'][:12],result['answer'])
        self.assertNotIn(old['sha256'][:8],result['answer'])
        self.assertEqual(receipts.summarize('engineering_progress',progress.report(self.root))[
            'current_draft']['pins'],2)
        (self.root/latest['file']).write_text('invalid',encoding='utf8')
        _, ctx = self.ask('project','无法核对')
        self.assertEqual(ctx['current_draft']['status'],'BLOCKED')
        self.assertNotIn('sha256',ctx['current_draft'])

    def test_downgrade_does_not_displace_pin_drawing(self):
        live = self.draw()
        low = draft.draw(self.root, data=json.dumps(dict(blocks=['power','fan'])))
        self.assertEqual(low['level'],'L0')
        self.assertFalse(low['current'])
        self.assertEqual(draft.current(self.root)['sha256'],live['sha256'])

    def test_comparison_does_not_promote_old_or_separate_drawing(self):
        old = self.draw()
        live = self.draw('R2')
        low = draft.draw(self.root, data=json.dumps(dict(blocks=['power','fan'])))
        comparison = f"旧版 L1 {old['file']}，当前 L1 {live['file']} 2 pins / 2 nets。"
        answer = comparison + f"另存 L0 {low['file']}。L1 上的芯片 U1 有 16 个引脚。"
        result, _ = self.ask('project',answer)
        self.assertNotIn('reason',result)
        for wrong in (comparison.replace(live['file'],old['file']), '当前 L1 46 pins'):
            result, _ = self.ask('project',wrong)
            self.assertEqual(result['reason'],'drawing_conflict')

    def test_signed_only_by_explicit_desktop_action(self):
        self.publish('P1','REF','调研草稿')
        self.publish()
        self.assertEqual(stages.run(self.root,'P0')['status'],'failed')
        view = self.call('review_preview','P0')
        self.assertIn('双探头',view['content'])
        args = dict(reviewer='硬件复核人',approved=True,revision=view['revision'])
        with security.session(self.root,'P0'), self.assertRaises(ValueError):
            self.call('review_submit','P0',**args)
        for change in (dict(approved=1),dict(reviewer='  '),dict(revision='wrong')):
            with self.assertRaises(ValueError):
                self.call('review_submit','P0',**{**args,**change})
        self.assertFalse((self.root/'reviews/P0.json').exists())
        self.assertEqual(self.call('review_submit','P0',**args)['status'],'passed')
        self.assertEqual(progress.report(self.root)['next_check'],'P3')
        self.assertFalse(progress.report(self.root)['authorized'])
        with self.assertRaises(ValueError):
            self.call('review_submit','P0',**args)
        self.publish('P0','REQ2','增加一路')
        self.assertEqual(progress.report(self.root)['next_check'],'P2')
        with self.assertRaises(ValueError):
            self.call('review_submit','P0',**args)
        self.assertNotEqual(stages.run(self.root,'P0')['status'],'passed')

    def test_upstream_and_changed_input_block_signing(self):
        self.publish('P1','REF','参考草稿')
        with self.assertRaises(ValueError):
            self.call('review_preview','P1')
        self.publish()
        revision = self.call('review_preview','P0')['revision']
        self.publish('P0','REQ2','新约束')
        with self.assertRaises(ValueError):
            self.call('review_submit','P0',reviewer='甲',approved=True,revision=revision)
        for stage in ('P4','P10','project'):
            with self.assertRaises(ValueError):
                self.call('review_preview',stage)
        self.assertFalse((self.root/'reviews/P0.json').exists())
