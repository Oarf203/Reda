"""AF-05. Stop at the requested write only, without another provider response."""
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from reda.model import assertions
from reda.model.turn_goals import completion


def proposal():
    return dict(tool='request_change', status='proposed', base=3, targets=['REQ-T'],
                result=dict(id='ac624fa1e008a37d', status='proposed'))


def published():
    draft = dict(path='spec.md', status='draft', sha256='a'*64, stage='P0', count=2, alternate=False)
    return dict(tool='publish_record', status='completed', targets=['REQ-T', 'spec.md'],
                result=dict(key='REQ-T', version=1, draft=draft))


class GoalTests(unittest.TestCase):
    def test_real_writes_stop_with_no_followup_inference(self):
        from reda.core import security
        from reda.model import orchestrator
        from reda.pipeline import shared, stages

        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=str(root/'config'),
                                     REDA_PROJECTS=str(root/'projects'), REDA_REFERENCE_ROOTS=''))
        project = root/'projects'/'fixture'
        stages.init(project)
        security.manage(project, 'P0', 'security_policy', dict(scope='project', mode='auto'))

        def run(question, name, **args):
            call = json.dumps(dict(tool=name, args=dict(key='REQ-T', evidence='test', **args)))
            infer = Mock(side_effect=[dict(answer=call)])
            reply = orchestrator.respond(project, 'P0', {}, infer, None, question=question)
            infer.assert_called_once()
            self.assertNotIn('reason', reply)
            return reply['answer'].split('\n\n执行回执')[0]

        saved = run('只保存需求草稿', 'publish_record', value='初稿')
        self.assertIn('spec.md', saved)
        answer = run('为 REQ-T 提交一份提案并返回编号', 'request_change',
                     version=1, value='改稿', reason='调整')
        view = shared.operate(project, 'P0')
        change, = view['changes']
        self.assertEqual(change['status'], 'proposed')
        self.assertEqual(view['records'][0]['value'], '初稿')
        for marker in (change['id'], 'REQ-T v1', '待审批'):
            self.assertIn(marker, answer)
        self.assertFalse((project/'reviews/P0.json').exists())

    def test_submit_once(self):
        for question in ('只提交一份提案。', '请提交变更提案后返回编号',
                         '请基于 REQ-T v3，提出一份 v4 变更提案，完成后只返回提案编号，不签认。',
                         '针对 REQ-T 提交一次提案，直接回复 ID，不要批准。', '提交一次后告知提案编号'):
            with self.subTest(question=question):
                step = proposal()
                step['result']['value'] = '不应显示的正文'
                before = deepcopy(step)
                answer = completion(question, [step])
                self.assertEqual(step, before)
                for marker in (step['result']['id'], 'REQ-T', 'v3', '待审批', '未生效', '未签认'):
                    self.assertIn(marker, answer)
                self.assertNotIn(step['result']['value'], answer)
                reply = dict(answer=answer)
                assertions.verify(reply, [step])
                self.assertNotIn('reason', reply)

    def test_versioned_edits_with_a_single_id_response(self):
        requests = [
            '请基于 Demo 共享记录 REQ-T v3 提交一份 v4 提案。修改以下两点：'
            '1. 接口说明用表格。2. 更新颜色示例。提交后给我编号，不签核。',
            '基于现行 REQ-T v3，另提一份 v4 候选 D，保留原提案 old，不批准。'
            '下附示例。改一处：标题用短句。提交一次后仅返回新提案编号。候选 C：旧标题。',
            '基于当前 REQ-T v3，另提一份候选 X。只修正二处，完成后直接返回提案编号：\n'
            '1. 用小写。2. 删除重复段落。']
        for question in requests:
            with self.subTest(question=question):
                self.assertIn(proposal()['result']['id'], completion(question, [proposal()]))
                for extra in ('还需核验版本。', '继续派工。', '再提交一份。', '并返回摘要。',
                              '另一个键也要改。', '还要回读。', '安排下一步。'):
                    self.assertIsNone(completion(question + extra, [proposal()]))
                self.assertIsNone(completion(question.replace('编号', '编号和变更清单'), [proposal()]))

    def test_no_unattested_base_from_text(self):
        step = proposal()
        del step['base']
        question = '请基于 REQ-T v3 提交一份提案后返回编号'
        self.assertIn('回执未列基版', completion(question, [step]))
        self.assertIsNone(completion('提交一份提案', [step]))
        read = dict(tool='lookup_record', status='completed',
                    result=dict(key='REQ-T', version=3, current_version=3, historical=False))
        self.assertIn('基版 REQ-T v3。', completion(question, [read, step]))
        read['result']['historical'] = True
        self.assertIsNone(completion(question, [read, step]))
        step['result'].update(key='REQ-T', base=3)
        self.assertIn('基版 REQ-T v3。', completion(question, [step]))
        step['base'] = 2
        self.assertIsNone(completion(question, [step]))

    def test_ambiguous_or_additional_work_is_left_to_the_caller(self):
        for question in (
                '提交提案', '提交一次后告知编号', '提案编号是什么？', '查看变更提案，告诉我编号', '我已提交一份提案',
                '不要提交一份提案', '如何提交一份提案', '只在确认后提交一份提案', '请拟一份提案',
                '基于 REQ v3 提交一份提案', '基于 REQ-T v2 提交一份提案', '提交一份 v5 提案',
                '为 REQ-T、REQ-U 提交一份提案', '请分别提交两份提案并返回编号',
                '提交一份提案并批准', '提交一份提案并保存草稿', '提交一份提案，核验后返回编号',
                '提交一份提案，告诉我编号后继续派工', '提交一份提案，返回编号和对比表',
                '先核验再提交一份提案', '提交一份提案后查询状态', '请提交一份提案，并回读原文',
                '提交一份提案后返回编号。把下一步交给电源工序。'):
            with self.subTest(question=question):
                self.assertIsNone(completion(question, [proposal()]))

    def test_only_direct_matching_success(self):
        question = '为 REQ-T 提交一份变更提案，返回编号'
        valid = proposal()
        for changes in (dict(status='error'), dict(status='stale'), dict(status='approval_required'),
                        dict(tool='delegate'), dict(tool='shared_status'), dict(tool='publish_record'),
                        dict(base=True), dict(base=0), dict(base='3'), dict(result=None),
                        dict(reused=True), dict(truncated=True),
                        dict(targets=[]), dict(targets=['REQ-U']), dict(targets=['REQ-T', 'REQ-U'])):
            with self.subTest(changes=changes):
                self.assertIsNone(completion(question, [dict(valid, **changes)]))
        for changes in (dict(status='closed'), dict(status='error'), dict(key='REQ-U'),
                        dict(error='failed'), dict(id=''), dict(id=None), dict(id='x\n已签认')):
            with self.subTest(changes=changes):
                self.assertIsNone(completion(question, [dict(valid, result=dict(valid['result'], **changes))]))
        read = dict(tool='shared_status', status='completed', result=dict(changes=[valid['result']]))
        self.assertTrue(completion(question, [read, valid]))
        for steps in (None, [], [{}], [read], [valid, read], [valid, valid], [published(), valid],
                      [dict(read, status='stale'), valid], [dict(tool='delegate', status='completed',
                       result=dict(answer='已提交一份提案', steps=[valid]))]):
            self.assertIsNone(completion(question, steps))

    def test_save_single_unsigned_draft(self):
        step = published()
        for question in ('只保存草稿', '请保存一份需求规格草稿。', '把这份需求保存为草稿，不要放行。',
                         '请将以上内容保存为草稿即可。',
                         '保存 REQ-T 草稿到 spec.md，不签核'):
            with self.subTest(question=question):
                answer = completion(question, [step])
                for marker in ('草稿', 'spec.md', 'REQ-T', 'v1', '未签认'):
                    self.assertIn(marker, answer)
                reply = dict(answer=answer)
                assertions.verify(reply, [step])
                self.assertNotIn('reason', reply)
        path = 'stages/P0/spec.draft.md'
        step['result']['draft'].update(path=path, alternate=True)
        step['targets'][1] = path
        self.assertIn(path, completion('保存规格草稿', [step]))
        self.assertIsNone(completion('保存草稿到 spec.md', [step]))

    def test_no_broad_save_or_extra_tasks(self):
        for question in ('保存', '请保存', '保存项目需求', '保存需求', '处理项目需求', '草稿已保存',
                         '保存一份提案', '如何保存草稿', '别保存草稿', '保存两份草稿', '保存草稿吗？',
                         '保存 REQ-U 草稿', '保存 REQ-T 和 REQ-U 草稿', '保存草稿到 arch.md',
                         '保存草稿后核验', '保存草稿，并继续派工', '保存草稿，接着提交提案',
                         '保存草稿，返回正文', '保存草稿并签认', '保存草稿。再写一个键。'):
            with self.subTest(question=question):
                self.assertIsNone(completion(question, [published()]))

    def test_no_save_without_actual_draft(self):
        step = published()
        for changes in (dict(status='error'), dict(status='stale'), dict(tool='draft_edit'),
                        dict(result=dict(step['result'], status='failed')),
                        dict(result=dict(step['result'], version=False)),
                        dict(targets=['other', 'spec.md']), dict(result=dict(key='REQ-T', version=1))):
            self.assertIsNone(completion('保存草稿', [dict(step, **changes)]))
        for draft in (None, {}, 'saved', dict(path='spec.md'), dict(status='draft'),
                      dict(step['result']['draft'], path='../spec.md'),
                      dict(step['result']['draft'], sha256=''), dict(step['result']['draft'], status='error')):
            with self.subTest(draft=draft):
                result = dict(step['result'], draft=draft)
                self.assertIsNone(completion('保存草稿', [dict(step, result=result)]))
