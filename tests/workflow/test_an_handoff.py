"""AN-07. The dashboard, chat reply and check tool must agree on the same report."""
import json
import unittest
from unittest.mock import patch

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import reference_turn, stage_tools
from reda.model.pages import Pages
from reda.schematic import native
from tests.agent import test_ah_dialogue as fixture
from tests.agent.test_ad_protocol import message
from tests.analysis.test_an_divider import dual
from tests.eda.test_an_passives import circuit, devices
from tests.workflow import test_ah8_research as research


class Handoff(unittest.TestCase):
    setUp = fixture.Dialogue.setUp
    ask = fixture.Dialogue.ask
    thread = fixture.Dialogue.thread
    reply = fixture.Dialogue.reply
    write = research.ResearchFirst.write

    def save(self,report=research.REPORT,answer='调研稿已保存，尚未交接。建议核实温漂。'):
        self.http.side_effect = [fixture.call('publish_record',report),message(answer)]
        self.assertTrue(self.ask('P1','请保存报告，并回复待核实项')['resumable'])
        return self.write('P1')

    def test_answer_tracks_live_handoff_and_keeps_technical_advice(self):
        result = self.save()
        reply = result['answer'].split('执行回执')[0]
        doc, = dashboard('view','trial')['deliverables']
        self.assertTrue(doc['handed_off'])
        self.assertFalse(doc['joint_signed'])
        self.assertIn('已交给 P2',reply)
        self.assertIn('待两份文档同版签认',reply)
        self.assertNotIn('尚未交接',reply)
        self.assertIn('建议核实温漂',reply)
        self.assertFalse((self.project/'reviews').exists())
        status = stage_tools.execute(self.project,'P1','check_handoff',{})
        self.assertEqual(status['confirmation_stage'],'P2')
        self.assertFalse(status['joint_signed'])
        self.assertEqual(status['sha256'],doc['sha256'])
        self.http.side_effect = [message('请确认输入。')]
        self.ask('P0','根据调研汇总要求')
        self.assertIn(research.REPORT['value'],str(json.loads(self.http.call_args.args[0].data)))

    def test_unsuitable_candidate_cannot_be_passed_down(self):
        case = dual()
        case['limits']['current_ma'] = 1
        data = dict(research.REPORT,value='@divider '+json.dumps(case))
        result = self.save(data,'调研报告已交给需求确认。')
        self.assertNotIn('已交给',result['answer'])
        self.assertIn('未通过',result['answer'])
        with self.assertRaisesRegex(ValueError,'未通过'):
            stage_tools.execute(self.project,'P0','read_input',dict(file=reference_turn.PATH))
        self.assertFalse((self.project/'reviews').exists())

    def test_moved_confirmation_uses_current_number_without_dropping_advice(self):
        from reda.pipeline import catalog
        catalog.add(self.project,'额外分析','P0','before')
        result = self.save(answer='尚未交接，建议核实温漂。请把测试板交给实验室。')
        reply = result['answer'].split('执行回执')[0]
        self.assertIn('已交给 P3 需求确认',reply)
        self.assertNotIn('尚未交接',reply)
        self.assertIn('建议核实温漂。请把测试板交给实验室。',reply)
        self.assertFalse((self.project/'reviews').exists())

    def test_sweep_to_approved_compact_design_preserves_revision_and_query(self):
        params = json.dumps(dual(),ensure_ascii=False)
        self.http.side_effect = [fixture.call('engineering_sweep',dict(params=params)),
            fixture.call('publish_record',dict(research.REPORT,value='@divider '+params)),message('请核对。')]
        result = self.ask('P1','复算分压并生成报告')
        self.assertEqual(result['reason'],'approval_required')
        study = result['steps'][0]['result']
        self.assertEqual((study['cases'],study['failed']),(512,0))
        self.assertEqual(study['worst_error']['upper'],['R1',2020])
        self.assertEqual(study['source'],dual()['source'])
        self.assertFalse((self.project/reference_turn.PATH).exists())
        self.assertIn('已交给 P2',self.write('P1')['answer'])

        parts = devices()
        del parts['C17520']
        rows = [dict(query=k,status='ok',codes=[k]) for k in parts]
        batch = native._batch(4,list(parts),rows,parts,set())
        key = Pages().cache('find_devices',batch)['query_id']
        data = dict(circuit(),query_ids=[key])
        self.http.side_effect = [fixture.call('find_devices',dict(queries=json.dumps(list(parts)))),
            *[fixture.call('query_detail',dict(query_id=key,code=c)) for c in parts],
            fixture.call('prepare_design',dict(data=json.dumps(data))),message('请核对草稿。')]
        target = self.project/'design.json'
        with patch.object(native,'find_devices',return_value=batch) as lookup:
            result = self.ask('P4','查料并准备分压设计草稿')
            self.assertEqual(result['steps'][-2]['result']['next_action'],'prepare_design')
            self.assertFalse(target.exists())
            card, = self.thread('P4')['pending']
            self.assertEqual(card['action'],'project')
            result = self.reply(card,digest=card['digest'],choice='once')
            self.assertEqual(result['steps'][-1]['status'],'completed')
            lookup.assert_called_once()
        saved = json.loads(target.read_text(encoding='utf8'))
        self.assertEqual(saved['divider_revision'],study['revision'])
        self.assertEqual(saved['offers']['C49678']['ratings']['nF'],100)
        self.assertFalse((self.project/'native-schematic.json').exists())
        self.assertFalse((self.project/'reviews').exists())

    def test_no_replay_or_stale_or_hidden_approval(self):
        steps = self.save()['steps']
        step, = steps
        for flag in ('truncated','replayed','reused'):
            self.assertIsNone(reference_turn.saved_status(self.project,[dict(step,**{flag:True})],0))
            edited = dict(step['result'],**{flag:True})
            self.assertIsNone(reference_turn.saved_status(self.project,[dict(step,result=edited)],0))
        self.assertIsNone(reference_turn.saved_status(self.project,steps,1))
        edited = dict(step['result']['draft'],alternate=True)
        self.assertIsNone(reference_turn.saved_status(self.project,[dict(step,result=dict(step['result'],draft=edited))],0))
        with patch.object(security,'denied_actions',side_effect=lambda root,key,*a,**k: key=='P0'):
            status = reference_turn.check_handoff(self.project)
            self.assertNotIn('joint_signed',status)
            self.assertNotIn('同版签认',reference_turn.saved_status(self.project,steps,0))
        with patch.object(security,'denied_actions',return_value={'read'}):
            self.assertNotIn('已交给',reference_turn.saved_status(self.project,steps,0))
        (self.project/'spec.md').write_text(research.SPEC['value'],encoding='utf8')
        preview = research.ResearchFirst.preview(self)
        research.ResearchFirst.sign(self,preview)
        self.assertIn('已同版签认',reference_turn.saved_status(self.project,steps,0))
        (self.project/'spec.md').write_text('新需求',encoding='utf8')
        self.assertIn('待两份文档同版签认',reference_turn.saved_status(self.project,steps,0))
        (self.project/reference_turn.PATH).write_text('新报告',encoding='utf8')
        self.assertNotIn('已交给',reference_turn.saved_status(self.project,steps,0))
        self.assertTrue((self.project/'reviews/P0.json').is_file())
