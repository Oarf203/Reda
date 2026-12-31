"""Research first, foreground clarification, and a single version-bound desktop review."""
import json
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.digest import sha
from reda.core.jsonio import load_json, store
from reda.engine.dashboard import dashboard
from reda.model import stage_tools, questions
from reda.model.pages import Pages
from reda.ops.workspace import EngineeringSnapshot, SnapshotChanged
from reda.pipeline import stages, progress, human_review
from tests.agent import test_ah_dialogue as fixture
from tests.agent.test_ad_protocol import message


REPORT = dict(key='REFS',value='采集板方案甲可行，带宽有限，待确认是仅显示还是保存每帧。',
              evidence='模拟资料 V1，仅供调研')
SPEC = dict(key='SPEC',value='采集板只显示最新值，验收时检查刷新频率。',evidence='答复选择最新值')


class ResearchFirst(unittest.TestCase):
    setUp = fixture.Dialogue.setUp
    ask = fixture.Dialogue.ask
    thread = fixture.Dialogue.thread
    reply = fixture.Dialogue.reply

    def write(self,stage):
        card, = self.thread(stage)['pending']
        self.assertEqual(card['action'],'project')
        self.assertEqual(card['preview']['path'],'refs/refs.md' if stage=='P1' else 'spec.md')
        return self.reply(card,digest=card['digest'],choice='once')

    def files(self):
        report = self.project/'refs/refs.md'
        report.parent.mkdir(exist_ok=True)
        report.write_text(REPORT['value'],encoding='utf8')
        spec = self.project/'spec.md'
        spec.write_text(SPEC['value'],encoding='utf8')
        return report,spec

    def preview(self):
        return dashboard('review_preview','trial','P0')

    def sign(self,preview):
        request = dict(reviewer='测试评审人',approved=True,revision=preview['revision'])
        return dashboard('review_submit','trial','P0',json.dumps(request))

    def test_end_to_end_question_and_one_signature(self):
        view = dashboard('view','trial')
        self.assertEqual([(s['number'],s['id'],s['name']) for s in view['stages'][:3]],
            [('P1','P1','调研和可行性分析'),('P2','P0','需求确认'),('P3','P2','架构选型')])
        first = stage_tools.catalog('P1',self.project)
        self.assertEqual(first['inputs'],['refs/refs.md'])
        self.assertNotIn('check_review',first['tools'])
        self.assertIn('check_handoff',first['tools'])
        self.assertIn('refs/refs.md',stage_tools.catalog('P0',self.project)['inputs'])
        self.http.side_effect = [fixture.call('publish_record',REPORT),message('报告已交给需求确认。')]
        self.assertTrue(self.ask('P1','帮我调研一块采集板并保存报告')['resumable'])
        self.write('P1')
        self.assertFalse((self.project/'spec.md').exists())
        self.assertFalse((self.project/'reviews').exists())
        current = progress.report(self.project)
        self.assertEqual(current['next_action']['action'],'clarify_requirements')
        self.assertEqual(current['next_check'],'P2')
        self.assertEqual(current['stages'][0]['approval'],'not_required')
        self.assertEqual(current['stages'][0]['document']['status'],'handed_off')
        check = stage_tools.execute(self.project,'P1','check_handoff',{})
        self.assertEqual(check['status'],'handed_off')
        self.assertFalse(check['authorized'])
        self.assertEqual(load_json(self.project/'.pipeline/P1.json')['status'],'pending')
        with self.assertRaisesRegex(ValueError,'一次核对'):
            dashboard('review_preview','trial','P1')
        self.http.side_effect = [fixture.call(questions.NAME,fixture.ASK),fixture.call('publish_record',SPEC),
                                 message('需求草稿已保存，请核对两份文档。')]
        result = self.ask('P0','请汇总调研结果并集中问我，再保存需求规格')
        self.assertTrue(result['awaiting_input'])
        sent = json.loads(self.http.call_args.args[0].data)
        self.assertIn('research_report',str(sent))
        self.assertIn(REPORT['value'],str(sent))
        question, = self.thread('P0')['pending']
        self.assertEqual(question['kind'],'question')
        self.assertTrue(self.reply(question,answers=fixture.CHOICE)['resumable'])
        self.assertFalse((self.project/'spec.md').exists())
        self.write('P0')
        self.assertFalse((self.project/'reviews').exists())
        self.assertEqual(progress.report(self.project)['next_action']['joint_file'],'refs/refs.md')
        preview = self.preview()
        self.assertIn(REPORT['value'],preview['research']['content'])
        self.assertIn(SPEC['value'],preview['content'])
        self.assertEqual(self.sign(preview)['status'],'passed')
        self.assertEqual([p.name for p in (self.project/'reviews').iterdir()],['P0.json'])
        approval = load_json(self.project/'reviews/P0.json')
        self.assertEqual(approval['research_sha256'],sha((self.project/'refs/refs.md').read_bytes()))
        self.assertEqual(approval['artifact_sha256'],sha((self.project/'spec.md').read_bytes()))
        current = progress.report(self.project)
        self.assertEqual(current['next_check'],'P3')
        self.assertTrue(current['stages'][0]['document']['joint_signed'])
        self.assertFalse(current['authorized'])
        self.assertEqual(self.thread('P0')['pending'],[])

    def test_change_either_document_before_or_after_review(self):
        report,spec = self.files()
        for file in (report,spec):
            preview = self.preview()
            file.write_bytes(file.read_bytes()+b' v2')
            with self.assertRaisesRegex(ValueError,'变化'):
                self.sign(preview)
            self.assertEqual(self.sign(self.preview())['status'],'passed')
            self.assertEqual(progress.report(self.project)['next_check'],'P3')
            file.write_bytes(file.read_bytes()+b' v3')
            current = progress.report(self.project)
            self.assertEqual(current['next_check'],'P2')
            self.assertEqual(current['stages'][1]['document']['status'],'stale')
            self.assertFalse(current['stages'][0]['document']['joint_signed'])
            self.assertEqual(stages.run(self.project,'P2')['status'],'blocked')
        self.assertFalse((self.project/'reviews/P1.json').exists())

    def test_single_document_review_and_invalid_report_cannot_pass(self):
        report,spec = self.files()
        (self.project/'reviews').mkdir()
        store(self.project/'reviews/P0.json',dict(approved=True,reviewer='fixture',artifact_sha256=sha(spec.read_bytes())))
        self.assertEqual(stages.run(self.project,'P0')['status'],'failed')
        for data in (b'',b'   ',b'\x00',b'\xff',b'x'*(256*1024+1)):
            report.write_bytes(data)
            self.assertEqual(progress.report(self.project)['next_check'],'P1')
            with self.assertRaises(ValueError):
                self.preview()
        self.assertEqual(stages.run(self.project,'P0')['status'],'blocked')
        self.assertFalse((self.project/'reviews/P1.json').exists())

    def test_research_changes_while_question_open(self):
        report,spec = self.files()
        spec.unlink()
        self.http.side_effect = [fixture.call(questions.NAME,fixture.ASK)]
        self.ask('P0','请根据调研结果确认需求')
        card, = self.thread('P0')['pending']
        report.write_bytes(b'other version')
        with self.assertRaises(ValueError):
            self.reply(card,answers=fixture.CHOICE)
        self.assertEqual(self.http.call_count,1)
        self.assertFalse(spec.exists())

    def test_question_scope_and_disabled_input_do_not_attach_report(self):
        self.files()
        self.profile['data_scope'] = 'question'
        self.http.side_effect = [message('仅回答本问题'),message('不能读取')]
        self.ask('P0','说明流程')
        self.profile['data_scope'] = 'full'
        store(self.project/'.pipeline/extensions.json',dict(P0=dict(skills=[],disabled=['read_input'])))
        self.ask('P0','请汇总调研结论')
        for call in self.http.call_args_list:
            self.assertNotIn(REPORT['value'],str(json.loads(call.args[0].data)))

    def test_no_agent_signatures_or_reversed_dependencies(self):
        self.files()
        with security.session(self.project,'P0'),self.assertRaises(security.AccessDenied):
            human_review.preview(self.project,'P0')
        for stage,anchor in [('P1','P0'),('P0','P2')]:
            with self.assertRaisesRegex(ValueError,'先后顺序'):
                stages.catalog.update(self.project,stage,anchor=anchor,side='after')
        self.assertEqual(stages.catalog.ids(self.project)[:3],('P1','P0','P2'))

    def test_hidden_step_cannot_bypass_joint_review(self):
        self.files()
        for hidden,blocked in [('P1','P0'),('P0','P2')]:
            dashboard('archive_item','trial',hidden,json.dumps(dict(confirm=True)))
            view = dashboard('view','trial')
            row = next(s for s in view['stages'] if s['id']==blocked)
            self.assertEqual(row['engineering']['blocked_by'],hidden)
            self.assertIn('回收站',row['engineering']['reasons'][0])
            self.assertNotIn('next_action',row['engineering'])
            self.assertEqual(stages.run(self.project,blocked)['status'],'blocked')
            with self.assertRaises(ValueError):
                human_review.preview(self.project,blocked)
            dashboard('restore_item','trial',hidden)
        self.assertEqual(self.sign(self.preview())['status'],'passed')

    def test_paged_read_checks_source_permissions_and_shared_state(self):
        report,_ = self.files()
        args = dict(file='refs/refs.md')
        with patch('reda.pipeline.shared.current_inputs',return_value=({},['TEMP'])):
            with self.assertRaisesRegex(ValueError,'复核共享输入'):
                stage_tools.execute(self.project,'P0','read_input',args)
            self.assertEqual(progress.report(self.project)['next_check'],'P1')
        for policy in ('ask','deny'):
            security.manage(self.project,'P1','security_policy',dict(mode='custom',rules=dict(read=policy)))
            with self.assertRaises(security.AccessDenied):
                stage_tools.execute(self.project,'P0','read_input',args)
            self.http.side_effect = [message('请先核对读取权限')]
            self.ask('P0','查看调研报告')
            self.assertNotIn(REPORT['value'],str(json.loads(self.http.call_args.args[0].data)))
        self.assertTrue(report.exists())

    def test_long_report_reads_in_order_and_rejects_changes(self):
        report,_ = self.files()
        body = '甲乙🌱三\n'*3900+'末行测温验证'
        report.write_text(body,encoding='utf-8-sig',newline='')
        snapshot = EngineeringSnapshot(self.project)
        pages = Pages()
        def read(cursor=None):
            args = dict(file='refs/refs.md')
            if cursor:
                args['cursor'] = cursor
            return stage_tools.execute(self.project,'P0','read_input',args,pages=pages,snapshot=snapshot)
        first = read()
        self.assertTrue(first['truncated'])
        self.assertIn('P1',snapshot.dependencies)
        line = first
        parts = [line['excerpt']]
        while line['truncated']:
            line = read(line['next']['excerpt'])
            self.assertTrue(line['excerpt'])
            parts.append(line['excerpt'])
        self.assertEqual(''.join(parts),body)
        report.write_bytes(b'new')
        with self.assertRaises(SnapshotChanged):
            read(first['next']['excerpt'])
