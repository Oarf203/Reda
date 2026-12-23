"""AC-18. Ordinary-user full-flow regression: continue RVP-02 through Reda dialogue.

Only public dashboard actions are used, as the desktop UI does. The configured
model is scripted offline; no network, editor or real project is touched.
RVP-02 stays a synthetic, unverified experiment with release=False.
"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.acceptance import rvp02
from reda.engine.dashboard import dashboard
from reda.model import jobs, providers


class OrdinaryUserFlowTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = home/'projects'/'rvp02'
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=str(home/'config'),
            REDA_PROJECTS=str(home/'projects'), REDA_STREAM_SCOPE='P0', REDA_TOOL_PROGRESS='',
            REDA_REFERENCE_ROOTS='', REDA_FIXTURE='fixture-not-a-key'))
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('offline')))
        created = dashboard('create', 'rvp02')
        self.assertEqual(created['stages'], 13)
        self.config = dict(active='mock', profiles={'mock': dict(model='sample')})
        self.enterContext(patch.object(providers, 'settings', return_value=self.config))

    def call(self, action, stage='project', **args):
        return dashboard(action, 'rvp02', stage, json.dumps(args))

    def reply(self, text):
        return dict(answer=text, provider='mock', model='sample')

    def model(self, *answers):
        return patch.object(providers, 'ask', side_effect=[self.reply(a) for a in answers])

    def tool(self, name, **args):
        return json.dumps(dict(tool=name, args=args))

    def approve(self, stage='project', choice='once'):
        rows = [a for a in self.call('security_view', stage)['approvals']
                if a.get('resumable') and a['agent'] == stage]
        self.assertEqual(len(rows), 1, rows)
        self.call('security_decide', stage, id=rows[0]['id'], choice=choice)
        return rows[0]['id']

    def resume(self, stage, ident, *answers):
        with self.model(*answers) as ask:
            result = dashboard('continue_run', 'rvp02', stage, ident)
        return result, ask

    def deliverables(self):
        return {item['path']: item for item in self.call('view')['deliverables']}

    def test_ordinary_user_continues_rvp02_end_to_end(self):
        # The offline baseline the user is continuing from: RVP-02 is never a sign-off.
        baseline = rvp02.run()
        self.assertTrue(baseline['regression_ok'])
        self.assertEqual(baseline['status'], 'unverified')
        self.assertIs(baseline['release'], False)
        self.assertIs(baseline['authorized'], False)
        self.assertEqual(baseline['detected'], 12)
        self.assertEqual([e['status'] for e in baseline['experiments']], ['detected'] * 12)
        self.assertEqual(baseline['e01']['status'], 'detected')
        self.assertLess(baseline['e01']['counterexample']['margin_v'], 0)
        self.assertGreaterEqual(baseline['e01']['control']['margin_v'], 0)
        self.assertEqual(dashboard('list'), ['rvp02'])
        self.assertEqual(self.deliverables(), {})

        # 1. The user asks the master agent to continue RVP-02. It plans, then hands the
        #    requirement to the 需求规格 stage (display P1); the stage write needs approval.
        question = ('继续实现 RVP-02：四线风扇测速板，USB-C 5V 受电，3V3 稳压，MCU，'
                    '双 NTC 测温，四线风扇 PWM 调速和 TACH 测速。先整理需求和验收项。')
        plan = self.tool('workflow_plan',
                         text='USB-C 5V 受电，3.3V 稳压，MCU，双 NTC 测温，四线风扇 PWM 调速和 TACH 测速')
        delegate = self.tool('delegate', stage='P1', task='整理并保存 RVP-02 需求与验收项')
        publish = self.tool('publish_record', key='REQ-RVP02',
                            value='RVP-02 四线风扇测速板：USB-C 5V 受电、3V3 稳压、MCU、双 NTC、四线风扇 PWM/TACH',
                            evidence='用户输入')
        with self.model(plan, delegate, publish):
            paused = self.call('ask', question=question)
        self.assertEqual(paused['reason'], 'approval_required')
        self.assertEqual(paused['steps'][0]['tool'], 'workflow_plan')
        self.assertTrue(paused['steps'][0]['result']['criteria'])
        self.assertEqual((paused['steps'][1]['tool'], paused['steps'][1]['code']),
                         ('delegate', 'approval_required'))
        self.assertFalse((self.project/'spec.md').exists())
        self.assertEqual(self.call('thread', 'project')['turns'][0]['question'], question)

        ident = self.approve('P0')
        result, ask = self.resume('P0', ident, '已把 RVP-02 需求保存到 spec.md，未签核。')
        self.assertEqual(ask.call_count, 1)
        self.assertNotIn('reason', result)
        self.assertEqual(result['observed'], ['保存'])
        self.assertEqual(result['steps'][0]['targets'], ['REQ-RVP02', 'spec.md'])
        with self.assertRaises(ValueError):
            dashboard('continue_run', 'rvp02', 'P0', ident)
        parent = self.call('thread', 'project')
        self.assertEqual(len(parent['turns']), 1)
        receipt, = parent['receipts']
        self.assertTrue(receipt['resumed'])
        self.assertEqual(receipt['origin'], 1)
        record, = self.call('shared_status', 'project')['records']
        self.assertEqual((record['key'], record['owner'], record['version']), ('REQ-RVP02', 'P0', 1))
        draft = self.deliverables()['spec.md']
        self.assertEqual((draft['stage'], draft['status'], draft['title']), ('P0', 'draft', '需求规格'))
        self.assertIn('未签核', (self.project/'spec.md').read_text(encoding='utf8'))

        # 2. In the 需求规格 conversation the user records the E01/F01 limits. The same
        #    draft is regenerated in place, never duplicated.
        limits = self.tool('publish_record', key='RVP02-LIMITS',
                           value='VIH 2.3V；VIL 0.8V；ADC 绝对上限 3.6V；E01 R3.1 接 3V3；F01 R7.1 接 3V3',
                           evidence='RVP-02 合成假设，非实测')
        with self.model(limits):
            paused = self.call('ask', 'P0', question='把 E01 和 F01 的限值也记到共享记录里。')
        self.assertTrue(paused.get('resumable'), paused)
        self.assertEqual(paused['reason'], 'approval_required')
        result, _ = self.resume('P0', self.approve('P0'),
                                '已保存 RVP02-LIMITS 到共享记录，仅为合成假设，未签核。')
        self.assertNotIn('reason', result)
        self.assertEqual(result['observed'], ['保存'])
        records = {r['key']: r for r in self.call('shared_status', 'project')['records']}
        self.assertEqual(sorted(records), ['REQ-RVP02', 'RVP02-LIMITS'])
        self.assertIn('RVP02-LIMITS', (self.project/'spec.md').read_text(encoding='utf8'))
        self.assertEqual([p for p in self.deliverables() if p.endswith('.md')], ['spec.md'])

        # 3. The user asks the master to schedule two read-only stage analyses.
        tasks = json.dumps({'P2': '核对 RVP-02 的 USB-C 5V 受电与 3V3 稳压参考',
                            'P3': '核对 RVP-02 五页架构、双 NTC 与风扇 PWM/TACH 引脚意图'}, ensure_ascii=False)
        schedule = self.tool('schedule_stages', tasks=tasks, batch='rvp02-a')
        with patch.object(jobs.subprocess, 'Popen'), \
                self.model(schedule, '已派工参考与架构两道只读分析，入队不等于完成。'):
            result = self.call('ask', question='让参考与架构工序先做只读核对。')
        self.assertNotIn('reason', result)
        self.assertEqual(result['observed'], ['派工'])
        dispatched = result['steps'][0]['result']
        self.assertEqual((dispatched['scope'], dispatched['state'], dispatched['authorized']),
                         ('analysis', 'queued', False))
        self.assertEqual(dispatched['layers'], [['P2', 'P3']])
        self.assertEqual([(i['number'], i['target'], i['status']) for i in dispatched['items']],
                         [('P2', 'P1', 'queued'), ('P3', 'P2', 'queued')])
        rows = self.call('jobs', 'project')
        self.assertEqual(sorted(r['target'] for r in rows), ['P1', 'P2'])
        self.assertTrue(all(r['state'] == 'queued' and r['delivered'] is None for r in rows))

        # 4. In the schematic stage the user asks for an L1 draft built from RVP-02 pin intent.
        draft_call = self.tool('draw_draft', level='L1', data=json.dumps({'pins': rvp02.intent()}))
        with self.model(draft_call):
            paused = self.call('ask', 'P4', question='用 RVP-02 的引脚意图画一张 L1 逻辑草图，标明只是预审图。')
        self.assertTrue(paused.get('resumable'), paused)
        self.assertEqual(paused['reason'], 'approval_required')
        result, _ = self.resume('P4', self.approve('P4'),
                                '已绘制 L1 逻辑草图，仅为预审图，不是原生工程或验收网表。')
        self.assertNotIn('reason', result)
        self.assertEqual(result['observed'], ['保存', '绘图'])
        drawing = result['steps'][0]['result']
        self.assertEqual((drawing['level'], drawing['scope'], drawing['status']),
                         ('L1', 'logical_draft', 'UNVERIFIED'))
        self.assertEqual((drawing['authorized'], drawing['release'], drawing['hardware']),
                         (False, 'BLOCKED', 'UNVERIFIED'))
        self.assertEqual(drawing['pins'], len(rvp02.intent()))
        self.assertEqual(drawing['dangling'], 0)
        self.assertTrue((self.project/drawing['file']).is_file())
        summary = self.call('schematic_summary', 'P4')
        self.assertIn('<svg', summary['svg'])
        self.assertIs(summary['can_draw'], False)
        self.assertIs(summary['authorized'], False)
        preview = self.deliverables()[drawing['file']]
        self.assertEqual((preview['stage'], preview['status'], preview['preview']), ('P4', 'draft', 'schematic'))

        # 5. An unbacked completion claim is not accepted as a receipt.
        with self.model('RVP-02 回归检查通过，可以发布。'):
            claim = self.call('ask', question='RVP-02 现在是不是全部检查通过、可以发布了？')
        self.assertEqual(claim['status'], 'unverified')
        self.assertEqual(claim['reason'], 'missing_receipt')
        self.assertIn('检查', claim['answer'])
        self.assertNotIn('可以发布', claim['answer'])
        self.assertNotIn('steps', claim)
        self.assertFalse((self.project/'reviews/P0.json').exists())

        # 6. The user hands off to a new segment and finds the earlier RVP-02 turns again.
        thread = self.call('thread', 'project')
        self.assertEqual(thread['segment']['number'], 1)
        self.assertEqual(len(thread['turns']), 3)
        last = thread['turns'][-1]['id']
        self.call('handoff', 'project', number=1, last=last, next='继续核对 RVP-02 的 P2/P3 只读分析回执')
        with self.model('继续核对 RVP-02 的 P2/P3 回执。'):
            self.call('ask', question='继续 RVP-02 的只读分析。')
        thread = self.call('thread', 'project')
        self.assertEqual(thread['segment']['number'], 2)
        self.assertEqual(json.loads(thread['segment']['handoff'])['next'],
                         '继续核对 RVP-02 的 P2/P3 只读分析回执')
        self.assertEqual(len(thread['turns']), 1)
        archive = self.call('archive', 'project', number=1)
        self.assertEqual(archive['number'], 1)
        self.assertEqual(len(archive['turns']), 3)
        hits = self.call('archive', 'project', query='RVP-02')['turns']
        self.assertTrue(any(t['segment'] == 1 and t['question'] == question for t in hits))
        self.assertTrue(any(t['segment'] == 2 for t in hits))
        stage_hits = self.call('archive', 'P0', query='RVP-02')['turns']
        self.assertTrue(stage_hits)
        self.assertTrue(all(t['segment'] == 1 and '继续实现 RVP-02' not in t['question'] for t in stage_hits))
        facts = {r['key'] for r in self.call('shared_status', 'P0')['facts']}
        self.assertTrue({'REQ-RVP02', 'RVP02-LIMITS'} <= facts)

        # 7. After the whole conversation the experiment and deliverables are unchanged in status.
        final = rvp02.run()
        self.assertEqual(final['regression_ok'], True)
        self.assertEqual(final['status'], 'unverified')
        self.assertIs(final['release'], False)
        self.assertIs(final['authorized'], False)
        self.assertEqual(self.deliverables()['spec.md']['status'], 'draft')
        self.assertEqual(self.deliverables()[drawing['file']]['status'], 'draft')
        self.assertFalse(any((self.project/'reviews').glob('*.json')))

    def test_ordinary_user_rejected_or_altered_approval_does_not_write(self):
        publish = self.tool('publish_record', key='REQ-RVP02', value='四线风扇测速板', evidence='用户输入')
        with self.model(publish):
            paused = self.call('ask', 'P0', question='继续实现 RVP-02，保存需求。')
        self.assertTrue(paused.get('resumable'), paused)
        self.assertEqual(paused['reason'], 'approval_required')
        ident = self.approve('P0', choice='rejected')
        with self.assertRaises(ValueError):
            dashboard('continue_run', 'rvp02', 'P0', ident)
        self.assertFalse((self.project/'spec.md').exists())

        # A changed request needs its own approval; the user edits the target before continuing.
        changed = self.tool('publish_record', key='REQ-RVP02', value='四线风扇测速板（修订）', evidence='用户输入')
        with self.model(changed):
            paused = self.call('ask', 'P0', question='继续实现 RVP-02，保存修订后的需求。')
        self.assertTrue(paused.get('resumable'), paused)
        ident = self.approve('P0')
        target = self.project/'spec.md'
        target.write_bytes(b'manual')
        with self.assertRaisesRegex(ValueError, '变化'):
            dashboard('continue_run', 'rvp02', 'P0', ident)
        self.assertEqual(target.read_bytes(), b'manual')
        self.assertEqual(self.call('shared_status', 'project')['records'], [])

    def test_ordinary_user_gets_offline_search_and_no_external_fallback(self):
        local = self.tool('engineering_search', params=json.dumps(dict(query='SYN-NTC', kind='all')))
        with self.model(local, '本地没有找到 SYN-NTC 的资料，未联网。'):
            result = self.call('ask', question='本地有没有 SYN-NTC 的资料？')
        self.assertNotIn('reason', result)
        data = result['steps'][0]['result']
        self.assertIsNone(data['external'])
        self.assertIs(data['external_attempted'], False)
        self.assertIn(data['reason'], ('local_miss', 'local_hit', 'local_incomplete'))

        # An explicit external source needs a separate cloud approval and never runs silently.
        external = self.tool('engineering_search', params=json.dumps(
            dict(query='SYN-NTC', kind='part', external='github', public_query='SYN-NTC')))
        with self.model(external):
            paused = self.call('ask', question='用 GitHub 查一下 SYN-NTC 的公开资料。')
        self.assertTrue(paused.get('resumable'), paused)
        self.assertEqual(paused['reason'], 'approval_required')
        row, = [a for a in self.call('security_view', 'project')['approvals'] if a['action'] == 'cloud']
        self.assertEqual((row['agent'], row['resource'], row['resumable']),
                         ('project', 'GitHub · SYN-NTC', True))
        self.call('security_decide', 'project', id=row['id'], choice='rejected')
        with self.assertRaises(ValueError):
            dashboard('continue_run', 'rvp02', 'project', row['id'])


if __name__ == '__main__':
    unittest.main()
