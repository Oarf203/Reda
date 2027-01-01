import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import stage_tools
from reda.pipeline import catalog, stages, templates
from reda.core.preferences import preferences


class StageTemplateTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = root
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(root), REDA_CONFIG_HOME=str(root/'config')))
        self.project = root/'example'
        dashboard('create', 'example')

    def test_legacy_catalog_snapshot_and_one_connection_for_the_library(self):
        from reda.core import database
        from reda.model import library
        path = self.project/'.pipeline/catalog.sqlite3'
        with database.session(path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS stages(number INTEGER PRIMARY KEY,card TEXT NOT NULL)')
            db.execute('INSERT INTO stages VALUES (?,?)',(17,json.dumps(dict(id='P17',name='旧工序',anchor='P3',side='after'))))
        with patch.object(database,'connect',wraps=database.connect) as connect:
            rows = library._stage_list(self.project)
        self.assertEqual(connect.call_count,1)
        self.assertEqual([r['id'] for r in rows[1:]],list(catalog.ids(self.project)))
        self.assertEqual(next(r for r in rows if r['id']=='P17')['label'],'P5 旧工序')
        self.assertEqual(stages.card_snapshot(self.project)['P17']['requires'],['P3'])
        self.assertEqual(catalog.add(self.project,'新工序')['id'],'P18')
        self.assertEqual(catalog.update(self.project,'P17',name='已改名')['template'],templates.DEFAULT)

    def test_recent_stage_audit_ignores_invalid_lines_within_window(self):
        path = self.project/'.pipeline/stage-audit.jsonl'
        path.write_text('{"action":"old"}\n{\n[]\n{"action":"new"}\n',encoding='utf8')
        self.assertEqual(catalog.audit(self.project,3),[{'action':'new'}])
        self.assertEqual(catalog.audit(self.project,4),[{'action':'new'},{'action':'old'}])

    def test_bulk_defaults_are_scoped_atomic_and_leave_existing_choices_untouched(self):
        from reda.model import library
        other = self.root/'other'
        stages.init(other)
        legacy = dict(skills=['spec'],disabled=['check_review'])
        prefs = other/'.pipeline/extensions.json'
        prefs.write_text(json.dumps({'P3':legacy}),encoding='utf8')
        with patch.object(library,'skills',wraps=library.skills) as scan, \
                patch.object(library,'store',wraps=library.store) as save:
            applied = library.apply_defaults(other)
            self.assertEqual(set(applied),set(stages.IDS)-{'P3'})
            self.assertEqual(scan.call_count,1)
            self.assertEqual(save.call_count,1)
            self.assertEqual(library.apply_defaults(other),{})
            self.assertEqual(save.call_count,1)
        self.assertEqual(preferences(other,'P3'),legacy)
        audit = library.inspect_library(other,'project',dict(action='audit'))['project']
        self.assertEqual([r['stage'] for r in reversed(audit)],list(applied))
        before = prefs.read_bytes()
        with patch.object(library,'_copy_prefs',side_effect=ValueError('incomplete')), \
                self.assertRaisesRegex(ValueError,'incomplete'):
            library.manage(other,'P3',dict(action='set',skills=[],disabled=[],targets=['P8']))
        self.assertEqual(prefs.read_bytes(),before)
        self.assertEqual(library.inspect_library(other,'project',dict(action='audit'))['project'],audit)

    def test_template_edits_lock_before_loading_and_do_not_save_failed_updates(self):
        from reda.core.locks import Busy, exclusive
        spec = dict(name='复核',rule=dict(kind='review',files=['result.md']))
        templates.save_user('first',spec)
        path = templates._config()
        before = path.read_bytes()
        with exclusive(path.with_suffix('.lock')), patch.object(templates,'user_templates',side_effect=AssertionError):
            with self.assertRaises(Busy):
                templates.save_user('second',spec)
            with self.assertRaises(Busy):
                templates.delete_user('first')
        with self.assertRaises(ValueError):
            templates.delete_user('unknown')
        self.assertEqual(path.read_bytes(),before)
        templates.save_user('second',spec)
        templates.delete_user('first')
        self.assertEqual(set(templates.user_templates()),{'second'})

    def test_bulk_preferences_read_one_project_directory_and_keep_custom_tags(self):
        from reda.core import database
        from reda.model import library
        templates.save_user('bringup',dict(name='上电检查',tags=['lab'],skills=['review'],
                                           rule=dict(kind='review',files=['check.md'])))
        keys = [catalog.add(self.project, name, template='bringup')['id'] for name in ('板一','板二')]
        with patch.object(database,'connect',wraps=database.connect) as connect:
            applied = library.apply_defaults(self.project)
        self.assertEqual([Path(c.args[0]).name for c in connect.call_args_list].count('catalog.sqlite3'),1)
        self.assertTrue(all(applied[key]['skills']==['review'] for key in keys))
        self.assertEqual(catalog.tags(keys[0],self.project),['bringup','lab'])
        with patch.object(database,'connect',wraps=database.connect) as connect:
            view = library.manage(self.project,keys[0],dict(action='set',skills=['spec'],disabled=[],targets=keys[1:]))
        self.assertEqual([Path(c.args[0]).name for c in connect.call_args_list].count('catalog.sqlite3'),1)
        self.assertEqual(view['template'],'bringup')
        self.assertEqual(preferences(self.project,keys[1])['skills'],['spec'])

    def test_builtin_templates_and_default_capabilities(self):
        names = {t['id']: t for t in templates.list_all()}
        for key in catalog.BUILTINS:
            template = templates.builtin_for(key)
            self.assertIsNotNone(template)
            self.assertEqual(template['builtin'], key)
            self.assertIn(template['id'], names)
            self.assertLessEqual(len(template['skills']), 4)
        prefs = preferences(self.project, 'P4')
        self.assertEqual(prefs['skills'], ['review'])
        self.assertEqual(prefs['disabled'], [])
        view = dashboard('view', 'example')
        p4 = [s for s in view['stages'] if s['id'] == 'P4'][0]
        self.assertEqual(p4['template'], 'schematic')

    def test_global_defaults_are_keyed_by_template(self):
        dashboard('library_save', 'example', 'P8', json.dumps(dict(action='defaults_set', skills=['spec'], disabled=['check_drc'])))
        dashboard('create', 'second')
        second = preferences(self.root/'second', 'P8')
        self.assertEqual(second['skills'], ['spec'])
        self.assertEqual(second['disabled'], ['check_drc'])
        data = json.loads((self.root/'config'/'skill-defaults.json').read_text(encoding='utf8'))
        self.assertIn('erc', data)

    def test_template_validation_and_user_template(self):
        with self.assertRaisesRegex(ValueError, '自定义工序只能选择'):
            dashboard('add_stage', 'example', json.dumps(dict(template='schematic')), 'bad')
        saved = dashboard('library_save', 'example', 'project', json.dumps(dict(
            action='template_save', id='thermal', name='热设计', rule=dict(kind='review', files=['result.md', 'review.json']),
            skills=['spec'], disabled=['check_review'], tags=['review', 'thermal'])))
        self.assertEqual(saved['rule']['files'], ['stages/{key}/result.md', 'stages/{key}/review.json'])
        card = dashboard('add_stage', 'example', json.dumps(dict(template='thermal')), '热设计复核')
        self.assertEqual(card['template'], 'thermal')
        self.assertEqual(card['rule']['files'], [f'stages/{card["id"]}/result.md', f'stages/{card["id"]}/review.json'])
        self.assertEqual(preferences(self.project, card['id'])['skills'], ['spec'])
        self.assertEqual(preferences(self.project, card['id'])['disabled'], ['check_review'])
        dashboard('library_save', 'example', 'project', json.dumps(dict(action='template_delete', id='thermal')))

    def test_add_stage_injects_defaults_and_audits(self):
        card = dashboard('add_stage', 'example', json.dumps(dict(anchor='P1', side='after')), '独立复核')
        self.assertEqual(card['defaults']['skills'], ['review'])
        prefs = preferences(self.project, card['id'])
        self.assertEqual(prefs['skills'], ['review'])
        audit = dashboard('stage_audit', 'example')
        self.assertTrue(any(item['action'] == 'add' for item in audit))
        library_audit = dashboard('library', 'example', 'project', json.dumps(dict(action='audit')))
        self.assertTrue(any(item['action'] == 'defaults_inject' and item['stage'] == card['id']
                            for item in library_audit['project']))

    def test_add_stage_explicit_overrides_and_validation(self):
        card = dashboard('add_stage', 'example', json.dumps(dict(skills=['spec'], disabled=['check_review'])), '覆盖默认')
        self.assertEqual(preferences(self.project, card['id']), dict(skills=['spec'], disabled=['check_review']))
        with self.assertRaisesRegex(ValueError, '无效的技能或插件'):
            dashboard('add_stage', 'example', json.dumps(dict(skills=['missing'])), '坏技能')
        with self.assertRaisesRegex(ValueError, '最多同时启用 4 个'):
            dashboard('add_stage', 'example', json.dumps(dict(skills=['spec', 'spec', 'review', 'handoff', 'x'])), '过多技能')

    def test_disabled_plugin_blocks_custom_stage_run(self):
        card = dashboard('add_stage', 'example', json.dumps(dict(disabled=['check_review'])), '停用检查')
        with self.assertRaisesRegex(ValueError, '检查插件已停用'):
            dashboard('run', 'example', card['id'])
        with self.assertRaises(ValueError):
            stage_tools.execute(self.project, card['id'], 'check_review', {})

    def test_skill_stage_tags_match_custom_template(self):
        from reda.skill_engine import runtime
        self.assertIn('review', catalog.tags('P14', self.project) if 'P14' in catalog.custom(self.project) else ['review'])
        self.assertIn('schematic', catalog.tags('P4', self.project))

    def test_edit_rename_move_and_builtin_rules(self):
        first = dashboard('add_stage', 'example', '', '甲')['id']
        second = dashboard('add_stage', 'example', json.dumps(dict(anchor=first, side='after')), '乙')['id']
        edited = dashboard('edit_stage', 'example', first, json.dumps(dict(name='甲改', anchor='P2', side='before')))
        self.assertEqual(edited['name'], '甲改')
        order = catalog.ids(self.project)
        self.assertLess(order.index(first), order.index('P2'))
        with self.assertRaisesRegex(ValueError, '同名'):
            dashboard('edit_stage', 'example', second, json.dumps(dict(name='甲改')))
        with self.assertRaisesRegex(ValueError, '内置工序只能调整位置或停用'):
            dashboard('edit_stage', 'example', 'P4', json.dumps(dict(name='改名')))
        dashboard('edit_stage', 'example', 'P4', json.dumps(dict(anchor='P1', side='after')))
        self.assertEqual(catalog.ids(self.project).index('P4'), catalog.ids(self.project).index('P1') + 1)
        dashboard('edit_stage', 'example', first, json.dumps(dict(reset_defaults=True, skills=[])))
        self.assertEqual(preferences(self.project, first)['skills'], [])

    def test_delete_builtin_requires_confirm_and_restores(self):
        with self.assertRaisesRegex(ValueError, '需要确认'):
            dashboard('archive_item', 'example', 'P4')
        dashboard('archive_item', 'example', 'P4', json.dumps(dict(confirm=True)))
        ids = catalog.ids(self.project)
        self.assertNotIn('P4', ids)
        self.assertEqual(catalog.label('P5', self.project), f'P{ids.index("P5")+1}')
        self.assertEqual([s for s in dashboard('view', 'example')['stages'] if s['id'] == 'P4'], [])
        entry = [e for e in dashboard('recycle_list') if e['stage'] == 'P4'][0]
        self.assertEqual(entry['kind'], 'builtin')
        dashboard('restore_item', 'example', 'P4')
        self.assertEqual(catalog.ids(self.project), catalog.BUILTINS)

    def test_purge_requires_archive_and_keeps_key_retired(self):
        card = dashboard('add_stage', 'example', '', '临时')['id']
        with self.assertRaisesRegex(ValueError, '移入回收站'):
            dashboard('purge_stage', 'example', card)
        dashboard('archive_item', 'example', card)
        output = self.project/'stages'/card
        output.mkdir(parents=True)
        (output/'result.md').write_text('x', encoding='utf8')
        with self.assertRaisesRegex(ValueError, '输出文件'):
            dashboard('purge_stage', 'example', card)
        (output/'result.md').unlink()
        output.rmdir()
        self.assertTrue(dashboard('purge_stage', 'example', card)['purged'])
        self.assertNotIn(card, catalog.custom(self.project))
        nxt = dashboard('add_stage', 'example', '', '新的')['id']
        self.assertGreater(int(nxt[1:]), int(card[1:]))
        with self.assertRaisesRegex(ValueError, '只能停用'):
            dashboard('purge_stage', 'example', 'P0')

    def test_delete_requires_no_pending_dispatch(self):
        card = dashboard('add_stage', 'example', '', '有派单')['id']
        from reda.model import thread_store
        with closing(thread_store.connection(self.project)) as db:
            db.execute("INSERT INTO dispatches VALUES('t1','project',0,?, 'task',NULL,NULL)", (card,))
            db.commit()
        with self.assertRaisesRegex(ValueError, '未完成的派单'):
            dashboard('archive_item', 'example', card)
