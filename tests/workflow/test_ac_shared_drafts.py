"""Offline AC-06/07 and AC-17 shared-record checks. No model or sign-off."""
from contextlib import closing
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from reda.core.database import session
from reda.engine.dashboard import dashboard
from reda.engine.files import deliverable_index, files
from reda.model import conversations, recall, segments, thread_store
from reda.pipeline import catalog, shared, stages
from reda.references.handoff import specification


class ProjectCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = self.root / 'projects' / '测试板'
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(self.project.parent),
                                     REDA_CONFIG_HOME=str(self.root / 'config'), REDA_REFERENCE_ROOTS=''))
        self.enterContext(patch('socket.socket', side_effect=AssertionError('offline only')))
        stages.init(self.project)

    def act(self, stage, action='shared_status', **args):
        return shared.operate(self.project, stage, action, args)

    def publish(self, stage='P0', key='REQ-A', value='限流 1 A', evidence='用户记录 12'):
        return self.act(stage, 'publish_record', key=key, value=value, evidence=evidence)['draft']

    def propose(self, value='限流 500 mA', version=1):
        return self.act('P6', 'request_change', key='REQ-A', version=version, value=value,
                        reason='热设计', evidence='温升估算 3')['id']

    def decide(self, cid, accept):
        return self.act('project', 'decide_change', id=cid, accept=accept, reason='变更评议')


class SharedDraftTests(ProjectCase):
    def test_revision_reads_wait_for_publication_only_at_stage_checks(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import contextmanager
        from threading import Event

        path = shared.shared_drafts.database_path(self.project)
        with session(path) as db:
            db.execute('CREATE TABLE legacy(id INTEGER)')
        self.assertEqual(shared.inputs(self.project,'P3'),({},[]))
        self.publish()
        self.act('P3','cite_record',key='REQ-A',version=1,evidence='引用')
        cid = self.propose()
        self.decide(cid,True)
        before = {stage:shared.input_versions(self.act(stage),stage) for stage in ('P3','P5','project')}
        self.assertEqual(before['P3'][1],['REQ-A'])
        waiting = Event()

        @contextmanager
        def trace(*args, **kwargs):
            with session(*args, **kwargs) as db:
                db.set_trace_callback(lambda sql: waiting.set() if sql=='BEGIN IMMEDIATE' else None)
                yield db

        with ThreadPoolExecutor(max_workers=1) as pool, session(path) as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute("UPDATE refs SET version=2 WHERE stage='P3'")
            for stage,expected in before.items():
                self.assertEqual(shared.current_inputs(self.project,stage),expected)
            with patch.object(shared,'db_session',trace), patch.object(shared,'operate',side_effect=AssertionError):
                check = pool.submit(shared.inputs,self.project,'P3')
                self.assertTrue(waiting.wait(5))
                self.assertFalse(check.done())
                db.commit()
                after = check.result(timeout=5)
        self.assertEqual(after, shared.input_versions(self.act('P3'),'P3'))
        self.assertEqual(after[0]['REQ-A'],2)
        self.assertNotEqual(after,before['P3'])
        with self.assertRaisesRegex(ValueError,'未知工序'):
            shared.inputs(self.project,'absent')
        with session(path) as db:
            db.execute("UPDATE events SET body='broken' WHERE action='decide_change'")
        with self.assertRaises(json.JSONDecodeError):
            shared.inputs(self.project,'P3')

    def test_record_body_budget_is_distinct_from_notes_and_matches_declaration(self):
        from reda.model import tool_registry
        for name in ('publish_record','request_change'):
            fields = tool_registry.parameters(name)['properties']
            self.assertEqual(fields['value']['maxLength'],8000)
            self.assertEqual(fields['evidence']['maxLength'],3000)
        self.publish(value='图'*8000, evidence='据'*3000)
        with self.assertRaises(ValueError):
            self.publish(key='A',value='图'*8001)
        with self.assertRaises(ValueError):
            self.propose('图'*8001)
        with self.assertRaises(ValueError):
            self.publish(key='B',evidence='据'*3001)
        self.assertIn('图'*8000, (self.project/'spec.md').read_text(encoding='utf8'))

    def test_long_notes_keep_paragraphs_and_one_requirement_per_record(self):
        value = '播放 MP4\r\n\r\n# 外部文本\n1. 收听 FM\n- 24 fps\n<script>'
        self.publish(value=value, evidence='依据：需求会话')
        self.publish(key='REQ-B', value='尺寸\n100 × 80 mm')
        body = (self.project / 'spec.md').read_text(encoding='utf8')
        self.assertIn('播放 MP4\n\n  \\# 外部文本\n\n  1\\. 收听 FM', body)
        self.assertNotIn('<script>', body)
        self.assertNotIn('依据：依据', body)
        first, second = specification(self.project)['items']
        self.assertIn('24 fps', first)
        self.assertEqual(second, '尺寸 100 × 80 mm')
        (self.project/'spec.md').write_text('- 手填\n  - 子项',encoding='utf8')
        self.assertEqual(specification(self.project)['items'], ['手填','子项'])

    def test_existing_flat_draft_is_recognized_without_rewriting_on_read(self):
        from reda.pipeline import shared_drafts
        render = shared_drafts.render
        with patch.object(shared_drafts, 'render', side_effect=lambda *a:render(*a,flat=True)):
            self.publish(value='调台\n静音')
        file = self.project/'spec.md'
        old = file.read_bytes()
        self.assertEqual(shared_drafts.managed_bytes(self.project,'P0','spec.md'),old)
        self.assertEqual(file.read_bytes(),old)
        self.assertFalse(self.publish(key='REQ-B')['alternate'])
        self.assertIn('调台\n\n  静音',file.read_text(encoding='utf8'))

    def test_readable_stage_outputs_follow_storage_keys(self):
        custom = catalog.add(self.project, '额外分析', 'P0', 'before')['id']
        for stage, path in [('P0', 'spec.md'), ('P1', 'refs/refs.md'), ('P2', 'arch.md'),
                            ('P3', 'power.md'), ('P7', 'routing.md'), (custom, f'stages/{custom}/result.md')]:
            with self.subTest(stage=stage):
                receipt = self.publish(stage, stage+'-记录', '输入 3.3 V\n![图](file:///raw) <script>')
                self.assertEqual((receipt['stage'], receipt['path'], receipt['status']), (stage, path, 'draft'))
                self.assertEqual(sha256((self.project / path).read_bytes()).hexdigest(), receipt['sha256'])
                preview = files(self.project, 'files', stage, path)['text']
                for marker in (stage+'-记录', 'v1', '3.3 V', '用户记录 12', '草稿', '未签核'):
                    self.assertIn(marker, preview)
                self.assertNotIn('![图]', preview)
                self.assertNotIn('<script>', preview)
                self.assertEqual(stages.read_stage(self.project, stage)['status'], 'passed' if stage=='P1' else 'pending')
        requirement, = specification(self.project)['items']
        self.assertIn('输入 3.3 V', requirement)
        self.assertFalse((self.project / 'reviews').exists())
        self.assertFalse((self.project / 'stages' / custom / 'review.json').exists())
        self.assertNotEqual(stages.run(self.project, 'P0')['status'], 'passed')

    def test_parts_csv_quotes_data_and_never_claims_verification(self):
        self.publish('P5', '-U1', '=1+2', '@source')
        self.publish('P5', 'U2', 'LDO, SOT-23\n引脚 "IN"', '手册 p.3')
        with (self.project / 'parts.csv').open(encoding='utf-8-sig', newline='') as stream:
            header, first, second = csv.reader(stream)
        self.assertEqual(len(header), len(first))
        self.assertEqual(first, ["'-U1", '1', 'P5', "'=1+2", "'@source", '草稿，未签核'])
        self.assertEqual(second[3], 'LDO, SOT-23\n引脚 "IN"')
        self.assertNotIn(b'\0', (self.project / 'parts.csv').read_bytes())
        self.assertFalse((self.project / 'reviews/P5.json').exists())

    def test_notes_cannot_stand_in_for_measurements_or_machine_artifacts(self):
        for stage in ('P4', 'P6', 'P8', 'P10'):
            note = self.publish(stage, 'note-'+stage)
            self.assertEqual(note['path'], f'stages/{stage}/result.md')
            for name in stages.card_for(self.project, stage)['rule']['files']:
                self.assertFalse((self.project / name).exists())

    def test_dashboard_index_matches_file_previews_and_keeps_native_inputs(self):
        self.publish()
        self.publish('P1', 'REF', '参考电压范围 5 V')
        self.publish('P4', 'PIN', '引脚意图待核对')
        (self.project / 'intent.json').write_bytes(b'{"U1.1":"GND"}')
        rows = dashboard('view', self.project.name)['deliverables']
        self.assertEqual(rows, deliverable_index(self.project))
        self.assertEqual({r['path'] for r in rows},
                         {'spec.md', 'refs/refs.md', 'stages/P4/result.md', 'intent.json'})
        for row in rows:
            page = dashboard('files', self.project.name, row['stage'], row['path'])
            self.assertFalse(page['truncated'])
            self.assertEqual(sha256(page['text'].encode()).hexdigest(), row['sha256'])
            self.assertEqual(row['status'], 'manual' if row['path'] == 'intent.json' else 'draft')

    def test_only_effective_heads_export_and_other_records_survive(self):
        self.publish()
        self.publish(key='REQ-B', value='工作电压 24 V')
        spec = self.project / 'spec.md'
        old = spec.read_bytes()
        rejected = self.propose('废案')
        self.assertEqual(spec.read_bytes(), old)
        self.assertNotIn('draft', self.decide(rejected, False))
        self.assertEqual(spec.read_bytes(), old)
        cid = self.propose()
        stale = self.propose('过期方案')
        reply = self.decide(cid, True)
        self.assertEqual((reply['status'], reply['draft']['stage']), ('review', 'P0'))
        self.assertEqual(reply['draft']['count'], 2)
        with self.assertRaisesRegex(ValueError, '过期'):
            self.decide(stale, True)
        body = spec.read_text(encoding='utf8')
        self.assertIn('REQ-A · v2', body)
        self.assertIn('500 mA', body)
        self.assertIn('温升估算 3', body)
        self.assertIn('24 V', body)
        self.assertNotIn('限流 1 A', body)
        self.assertNotIn('方案', body)
        self.assertEqual(self.act('P8', 'lookup_record', key='REQ-A', version=1)['value'], '限流 1 A')
        row, = deliverable_index(self.project)
        self.assertEqual(row['versions'], {'REQ-A': 2, 'REQ-B': 1})
        self.assertEqual((row['path'], row['bytes']), ('spec.md', spec.stat().st_size))
        self.assertEqual(row['sha256'], reply['draft']['sha256'])

    def test_index_is_read_only_and_manual_files_use_an_alternate(self):
        spec = self.project / 'spec.md'
        spec.write_bytes(b'manual')
        original, = deliverable_index(self.project)
        self.assertEqual(original['status'], 'manual')
        self.assertFalse((self.project / '.pipeline/shared.sqlite3').exists())
        self.assertFalse((self.project / 'stages').exists())
        draft = self.publish()
        self.assertTrue(draft['alternate'])
        self.assertEqual(draft['path'], 'stages/P0/spec.draft.md')
        self.decide(self.propose(), True)
        self.assertEqual(spec.read_bytes(), b'manual')
        alternate = self.project / draft['path']
        self.assertIn('500 mA', alternate.read_text(encoding='utf8'))
        self.assertEqual([r['status'] for r in deliverable_index(self.project)], ['manual', 'draft'])
        alternate.write_bytes(b'also manual')
        with self.assertRaisesRegex(ValueError, '保护'):
            self.publish(key='another')
        self.assertEqual(alternate.read_bytes(), b'also manual')
        self.assertEqual(len(self.act('project')['records']), 1)

    def test_index_does_not_trust_paths_or_broken_version_data_from_sqlite(self):
        self.publish()
        for path, versions in (('../outside', '{"REQ-A":1}'), ('spec.md', '{invalid')):
            with session(self.project / '.pipeline/shared.sqlite3') as db:
                db.execute('UPDATE shared_drafts SET path=?,versions=?', (path, versions))
            row, = deliverable_index(self.project)
            self.assertEqual((row['path'], row['status'], row['versions']), ('spec.md', 'manual', {}))
        for path in ('../outside', '.pipeline/shared.sqlite3', 'providers.json'):
            with self.assertRaises(ValueError):
                files(self.project, 'files', '', path)

    def test_edited_generated_file_preserved_even_with_tampered_manifest(self):
        self.publish()
        spec = self.project / 'spec.md'
        spec.write_bytes(b'user revision')
        row, = deliverable_index(self.project)
        self.assertEqual((row['status'], row['versions']), ('modified', {}))
        with session(self.project / '.pipeline/shared.sqlite3') as db:
            db.execute('UPDATE shared_drafts SET sha256=?', (row['sha256'],))
        alternate = self.decide(self.propose(), True)['draft']
        self.assertTrue(alternate['alternate'])
        self.assertEqual(spec.read_bytes(), b'user revision')
        self.assertIn('v2', (self.project / alternate['path']).read_text(encoding='utf8'))

    def test_existing_reference_handoff_and_signoff_location_untouched(self):
        (self.project / 'refs').mkdir()
        (self.project / 'reviews').mkdir()
        refs = self.project / 'refs/refs.md'
        review = self.project / 'reviews/P1.json'
        refs.write_bytes(b'reference handoff')
        review.write_bytes(b'pending human review')
        draft = self.publish('P1', 'REF', '对照负载范围', '手册 p.8')
        self.assertEqual(draft['path'], 'stages/P1/refs.draft.md')
        self.assertEqual(refs.read_bytes(), b'reference handoff')
        self.assertEqual(review.read_bytes(), b'pending human review')
        self.assertNotIn('reviews/P1.json', [r['path'] for r in deliverable_index(self.project)])

    def test_concurrent_creation_does_not_overwrite_or_claim_ownership(self):
        spec = self.project / 'spec.md'
        with patch('reda.pipeline.shared_drafts.security.checkpoint',
                   side_effect=lambda: spec.write_bytes(b'manual')):
            with self.assertRaises(FileExistsError):
                self.publish()
        self.assertEqual(spec.read_bytes(), b'manual')
        self.assertEqual(self.act('project')['records'], [])
        self.assertEqual(deliverable_index(self.project)[0]['status'], 'manual')

    def test_hardlinks_are_neither_previewed_nor_written(self):
        outside = self.root / 'outside.md'
        outside.write_bytes(b'outside')
        os.link(outside, self.project / 'spec.md')
        self.assertTrue(self.publish()['alternate'])
        self.assertEqual(outside.read_bytes(), b'outside')
        self.assertNotIn('spec.md', [r['path'] for r in deliverable_index(self.project)])
        with self.assertRaises(ValueError):
            files(self.project, 'files', '', 'spec.md')
        self.assertNotIn('spec.md', [r['name'] for r in files(self.project, 'files', '', '')['items']])

    def test_redirected_parent_not_followed(self):
        folder = self.root / 'outside'
        folder.mkdir()
        parent = self.project / 'refs'
        try:
            parent.symlink_to(folder, target_is_directory=True)
        except OSError:
            # Windows without symlink privileges still exercises the junction guard.
            parent.mkdir()
            from reda.core.paths import linked
            self.enterContext(patch('reda.pipeline.shared_drafts.linked',
                                    side_effect=lambda path: path == parent or linked(path)))
        result = self.publish('P1', 'ref')
        self.assertTrue(result['alternate'])
        self.assertEqual(list(folder.iterdir()), [])
        self.assertFalse((parent / 'refs.md').exists())
        with self.assertRaises(ValueError):
            files(self.project, 'files', '', 'refs')

    def test_rollback_restores_file_and_metadata_if_event_insert_fails(self):
        self.publish()
        before = deliverable_index(self.project)
        old = (self.project / 'spec.md').read_bytes()
        with session(self.project / '.pipeline/shared.sqlite3') as db:
            db.execute("""CREATE TRIGGER fail_event BEFORE INSERT ON events
                          BEGIN SELECT RAISE(ABORT, 'test rollback'); END""")
        for stage in ('P0', 'P1'):
            with self.assertRaises(sqlite3.IntegrityError):
                self.publish(stage, 'new')
        self.assertFalse((self.project / 'refs/refs.md').exists())
        self.assertEqual((self.project / 'spec.md').read_bytes(), old)
        self.assertEqual(deliverable_index(self.project), before)
        self.assertEqual(len(self.act('P0')['records']), 1)


class RequirementFactsTests(ProjectCase):
    def test_offline_conversation_reloads_facts_after_compress_and_handoff(self):
        self.publish()
        settings = {'active':'mock', 'profiles':{'mock':{}}}
        reply = dict(provider='mock', model='offline', answer='继续核对')
        with patch('reda.model.providers.settings', return_value=settings), \
                patch('reda.model.providers.ask', return_value=reply) as mock:
            def turn(action, **args):
                return conversations.handle(self.project, 'P8', action, args)
            for n in range(4):
                turn('ask', question=f'核对 {n}')
            token = dict(number=1, last=turn('thread')['turns'][-1]['id'])
            turn('compress', **token)
            turn('handoff', **token, next='复查限流')
            self.decide(self.propose(), True)
            turn('ask', question='继续')
            context = json.loads(recall.encode_context(mock.call_args.args[2]))
        fact, = context['facts']['items']
        self.assertEqual((fact['version'], fact['previous_version'], fact['source']), (2, 1, 'P6'))
        self.assertEqual(context['handoff']['updated_since'], ['REQ-A'])
        self.assertIn('500 mA', fact['value'])
        self.assertEqual(context['facts']['updated_count'], 1)

    def test_visible_requirements_do_not_cite_or_reveal_other_stage_notes(self):
        self.publish(key='VIN', value='9 V 至 12 V')
        self.publish('P2', 'REQ-EMC', '不得更改连接器')
        self.publish('P2', 'ARCH', '非需求备注')
        view = self.act('P8')
        self.assertEqual({r['key'] for r in view['facts']}, {'VIN', 'REQ-EMC'})
        self.assertNotIn('非需求备注', str(view))
        self.assertEqual(shared.input_versions(view, 'P8'), ({}, []))
        self.assertEqual(recall.retrieve(self.project, 'P8', {'query':'REQ-EMC'})['matches'], 1)
        other = self.root / 'projects' / 'other'
        stages.init(other)
        self.assertEqual(shared.operate(other, 'P8')['facts'], [])
        self.assertEqual(deliverable_index(other), [])

    def test_proposals_never_become_current_facts_and_citations_remain_pinned(self):
        self.publish()
        self.act('P3', 'cite_record', key='REQ-A', version=1, evidence='预算')
        cid = self.propose('未采用')
        fact, = self.act('P8')['facts']
        self.assertEqual((fact['value'], fact['proposed_count']), ('限流 1 A', 1))
        self.assertNotIn('未采用', str(self.act('P8')))
        self.decide(cid, False)
        self.assertNotIn('proposed_count', self.act('P8')['facts'][0])
        approved = self.decide(self.propose(), True)
        self.assertEqual(approved['affected'], [['P3', 'REQ-A']])
        fact, = self.act('P3')['facts']
        self.assertEqual((fact['owner'], fact['source'], fact['version'], fact['cited_version']),
                         ('P0', 'P6', 2, 1))
        self.assertEqual((fact['status'], fact['change_status'], fact['review_required']),
                         ('effective', 'review', True))
        self.assertEqual(fact['evidence'], '温升估算 3')
        self.assertEqual(shared.inputs(self.project, 'P3')[1], ['REQ-A'])
        self.assertEqual(shared.inputs(self.project, 'P8'), ({}, []))
        self.assertNotIn('review_required', self.act('P8')['facts'][0])
        self.act('P3', 'cite_record', key='REQ-A', version=2, evidence='预算修订')
        self.act('P3', 'review_output', id=approved['id'], key='REQ-A', evidence='已比对')
        self.act('P6', 'resume_change', id=approved['id'], evidence='已恢复')
        current, = self.act('P3')['facts']
        self.assertEqual(current['change_status'], 'closed')
        self.assertNotIn('review_required', current)

    def test_handoff_delta_survives_compression_and_heavy_receipts(self):
        self.publish()
        self.publish(key='SAFETY', value='严禁并联两路输入')
        for i in range(20):
            self.publish(key=f'NOTE-{i}', value='一般备注' * 32)
        with closing(thread_store.connection(self.project)) as db, db:
            db.executemany("""INSERT INTO turns(stage,question,answer,provider,model,created)
                              VALUES('P8',?,?,'offline','fixture','')""",
                           [(str(i), '历史文字'*200) for i in range(16)])
            db.commit()
            token = dict(number=1, last=16)
            seg = segments.operation(db, self.project, 'P8', 'compress', token)
            self.assertEqual(seg['covered'], 14)
            db.commit()
            rotated = segments.operation(db, self.project, 'P8', 'handoff', dict(token, next='继续核对'))
        handoff = json.loads(rotated['handoff'])
        versions = handoff.pop('versions')
        self.assertEqual(versions['REQ-A'], 1)
        self.decide(self.propose(), True)
        self.publish(key='NEW', value='环境 -20 ℃')
        view = self.act('P8')
        facts = recall.fact_context(view, '继续', versions)
        self.assertEqual(facts['updated_count'], 2)
        self.assertGreater(facts['omitted'], 0)
        self.assertEqual(facts['total'], len(facts['items']) + facts['omitted'])
        noisy = '\\"' * 25000
        context = dict(id='P8', shared=recall.brief(view, '继续'), facts=facts, checkpoint=noisy,
                       receipts=[{'result':'ok' * 1500}], evidence=noisy, handoff=handoff)
        raw = recall.encode_context(context)
        self.assertLessEqual(len(raw), 10000)
        wire = json.loads(raw)
        self.assertEqual(wire['facts'], facts)
        self.assertIn('继续核对', str(wire['handoff']))
        self.assertNotIn('facts', wire['shared'])
        self.assertNotIn('限流 1 A', raw)
        rows = {r['key']: r for r in wire['facts']['items']}
        self.assertEqual(rows['REQ-A']['value'], '限流 500 mA')
        self.assertEqual(rows['REQ-A']['previous_version'], 1)
        self.assertIsNone(rows['NEW']['previous_version'])
        self.assertIn('严禁', rows['SAFETY']['value'])
        self.assertNotIn('previous_version', rows['SAFETY'])
        self.assertIn('facts', context['shared'])
        automatic = json.loads(recall.encode_context({'shared':recall.brief(view, '继续', versions)}))
        self.assertEqual(automatic['facts'], facts)

    def test_precise_lookup_and_small_budget_keep_whole_versioned_entries(self):
        self.publish(key='REQ-10', value='背景'*750 + ' SPI_MODE_3 仅可用 3.3 V ' + '附录'*350)
        for i in range(9):
            self.publish(key=f'REQ-{i}', value='电压 12 V')
        view = self.act('P8')
        facts = recall.fact_context(view, '核对 REQ-10 的 SPI_MODE_3')
        first = facts['items'][0]
        self.assertTrue(first['truncated'])
        self.assertIn('SPI_MODE_3', first['value'])
        for limit in (2, 128, 600, 1000, 10000):
            raw = recall.encode_context({'facts':facts, 'checkpoint':'x'*5000}, limit=limit)
            self.assertLessEqual(len(raw), limit)
            data = json.loads(raw)
            if limit >= 600:
                self.assertEqual(data['facts']['items'][0], first)
                self.assertEqual(first['status'], 'effective')
                self.assertEqual(first['source'], 'P0')
        original = self.act('P8', 'lookup_record', key=first['key'], version=first['version'])
        self.assertIn('附录'*350, original['value'])

    def test_many_new_versions_do_not_evict_safety_or_explicit_lookup(self):
        self.publish(key='LIMIT', value='背景'*300 + '严禁并联两路输入' + '附录'*300)
        versions = {'LIMIT': 1}
        for i in range(20):
            self.publish(key=f'Rev-{i}', value='复查 3.3 V' + '细节'*100)
        view = self.act('P4')
        delta = recall.fact_context(view, '核对 Rev-0', versions)
        self.assertEqual(delta['updated_count'], 20)
        self.assertEqual(delta['items'][0]['key'], 'Rev-0')
        self.assertIn('严禁并联', delta['items'][1]['value'])
        self.assertGreater(delta['omitted'], 0)

    def test_highly_escaped_content_does_not_drop_fact_or_break_budget(self):
        self.publish(value='\x01'*500, evidence='\x02'*350)
        view = self.act('P1')
        raw = recall.encode_context({'shared':recall.brief(view, 'REQ-A')}, limit=500)
        self.assertLessEqual(len(raw), 500)
        fact, = json.loads(raw)['facts']['items']
        self.assertTrue(fact['truncated'])
        self.assertEqual((fact['key'], fact['version'], fact['status']), ('REQ-A', 1, 'effective'))

    def test_pending_change_and_receipt_survive_alongside_full_fact_budget(self):
        for i in range(24):
            self.publish(key=f'REQ-{i}', value='x'*120, evidence='y'*80)
        facts = recall.fact_context(self.act('project'), '继续')
        noise = 'n'*4000
        change = dict(key='VIN', status='proposed', id='proposal', reason='待确认')
        shared_summary = dict(facts=facts, record_count=30, open_change_count=1, changes=[change],
                              records=[dict(key=f'other-{i}', version=1, value='x'*300) for i in range(5)])
        context = dict(id='project', project='示例', progress=noise, requires=noise, evidence=noise,
                       receipts=[dict(result='z'*3350)], handoff=dict(next='复核', summary=noise),
                       shared=shared_summary, capabilities=noise, stage_directory=noise)
        raw = recall.encode_context(context)
        self.assertLessEqual(len(raw), 10000)
        wire = json.loads(raw)
        self.assertEqual(wire['facts'], facts)
        self.assertEqual(wire['receipts'], context['receipts'])
        self.assertEqual(wire['shared']['changes'], [change])
        self.assertEqual(wire['shared']['open_change_count'], 1)
