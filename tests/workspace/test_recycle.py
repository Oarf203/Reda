"""Trash management must never run against the user's workspace."""
import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from reda.core import security
from reda.core.locks import writer
from reda.engine.dashboard import dashboard
from reda.model.thread_store import connection
from reda.pipeline import catalog


class RecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.tmp/'projects'
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(self.root),
                                     REDA_CONFIG_HOME=str(self.tmp/'settings'), REDA_REFERENCE_ROOTS=''))

    def archive(self, name):
        dashboard('create', name)
        folder = self.root/name
        (folder/'design').mkdir()
        (folder/'design'/'板子.txt').write_text('demo', encoding='utf8')
        dashboard('archive_item', name)
        return folder

    def empty(self, view=None, **extra):
        payload = dict(confirm=True, snapshot=(view or dashboard('recycle_view'))['snapshot'])
        return dashboard('recycle_empty', artifact=json.dumps({**payload, **extra}))

    def test_empty_workspace_paths_and_legacy_restore(self):
        view = dashboard('recycle_view')
        self.assertEqual(view['root'], str(self.root))
        self.assertEqual(view['items'], [])
        folder = self.archive('温控风扇')
        (folder/'.pipeline/archived.json').write_text('{"archived":true}', encoding='utf8')
        item, = dashboard('recycle_view')['items']
        self.assertEqual(item['path'], str(folder))
        self.assertFalse(item['retained'])
        dashboard('restore_item', '温控风扇')
        self.assertEqual(dashboard('list'), ['温控风扇'])
        self.assertEqual((folder/'design/板子.txt').read_text(encoding='utf8'), 'demo')

    def test_clears_only_archived_projects_and_keeps_local_audit(self):
        dashboard('create', 'active')
        untouched = self.root/'not-a-project'
        untouched.mkdir()
        (untouched/'keep').touch()
        first = self.archive('1')
        (first/'.pipeline/archived.json').write_text('{"archived":true}', encoding='utf8')
        second = self.archive('温控风扇')
        result = self.empty()
        self.assertFalse(result['errors'])
        self.assertEqual({item['project'] for item in result['removed']}, {'1', '温控风扇'})
        self.assertFalse(first.exists() or second.exists())
        self.assertTrue((untouched/'keep').exists())
        self.assertEqual(dashboard('list'), ['active'])
        self.assertEqual(dashboard('recycle_list'), [])
        self.assertTrue(any(row['resource'] == 'recycle_empty' and row['outcome'] == 'completed'
                            for row in dashboard('security_view', '1')['audit']))

    def test_requires_explicit_confirmation_and_rejects_paths_or_agent_context(self):
        folder = self.archive('A')
        for extra in ({'confirm':False}, {'confirm':1}, {'path':'../other'}, {'snapshot':''}):
            with self.assertRaises(ValueError):
                self.empty(**extra)
        with self.assertRaises(ValueError):
            dashboard('recycle_empty')
        with self.assertRaises(ValueError):
            dashboard('recycle_empty', 'A')
        view = dashboard('recycle_view')
        with security.session(folder, 'project'), self.assertRaises(ValueError):
            self.empty(view)
        self.assertTrue((folder/'design/板子.txt').is_file())

    def test_stale_preview_after_add_restore_or_rearchive(self):
        a = self.archive('A')
        initial = dashboard('recycle_view')
        b = self.archive('B')
        with self.assertRaisesRegex(ValueError, '已变化'):
            self.empty(initial)
        both = dashboard('recycle_view')
        dashboard('restore_item', 'B')
        with self.assertRaisesRegex(ValueError, '已变化'):
            self.empty(both)
        dashboard('archive_item', 'B')
        with self.assertRaisesRegex(ValueError, '已变化'):
            self.empty(both)
        self.assertTrue(a.is_dir() and b.is_dir())

    def test_mixed_stage_retention_and_active_project(self):
        dashboard('create', 'active')
        project = self.root/'active'
        disposable, evidence, dispatched = [dashboard('add_stage', 'active', '', name)['id']
                                           for name in ('临时', '保留', '派单')]
        output = project/'stages'/evidence
        output.mkdir(parents=True)
        (output/'proof.txt').touch()
        with closing(connection(project)) as db, db:
            db.execute("INSERT INTO dispatches VALUES('t','project',0,?,'test',1,'done')", (dispatched,))
        for key in (disposable, evidence, dispatched, 'P4'):
            dashboard('archive_item', 'active', key, '{"confirm":true}')
        by_id = {item['stage']:item for item in dashboard('recycle_view')['items']}
        self.assertEqual(by_id[evidence]['path'], str(output))
        self.assertEqual(by_id[disposable]['path'], str(project/'.pipeline/catalog.sqlite3'))
        self.assertIn('派工', by_id[dispatched]['retained'])
        self.assertEqual(self.empty()['removed'], [dict(project='active', stage=disposable)])
        self.assertEqual(set(catalog.custom(project)), {evidence, dispatched})
        self.assertTrue((output/'proof.txt').is_file())
        self.assertEqual(len(dashboard('recycle_list')), 3)
        self.assertTrue(all(item['retained'] for item in dashboard('recycle_view')['items']))
        dashboard('restore_item', 'active', 'P4')

    def test_preview_uses_one_catalog_and_purge_rechecks_the_archive(self):
        dashboard('create', 'A')
        project = self.root/'A'
        first, second = [dashboard('add_stage','A','',name)['id'] for name in ('甲','乙')]
        for stage in (first,second):
            dashboard('archive_item','A',stage)
        state = project/'.pipeline'/f'{second}.json'
        state.write_bytes(b'{')
        with patch.object(catalog,'definitions',wraps=catalog.definitions) as definitions:
            items = dashboard('recycle_view')['items']
        self.assertEqual(definitions.call_count, 1)
        self.assertTrue(items[1]['evidence'])
        self.assertIn('无法核实', items[1]['retained'])
        with self.assertRaisesRegex(ValueError,'无法核实'):
            dashboard('purge_stage','A',second)
        previous = items[0]['archive_id']
        dashboard('restore_item','A',first)
        dashboard('archive_item','A',first)
        with self.assertRaisesRegex(ValueError,'已变化'):
            catalog.purge(project,first,archive_id=previous)
        self.assertEqual(set(catalog.custom(project)),{first,second})

    def test_policy_busy_and_bad_marker_never_remove_protected_items(self):
        a, b, c, d = [self.archive(name) for name in ('A', 'B', 'C', 'D')]
        security.manage(a, 'project', 'security_policy', dict(scope='project', mode='read'))
        (b/'.pipeline/archived.json').write_text('{}', encoding='utf8')
        with writer(c):
            result = self.empty()
        self.assertEqual({e['project'] for e in result['errors']}, {'A','C'})
        self.assertTrue(all((p/'design/板子.txt').exists() for p in (a, b, c)))
        self.assertFalse(d.exists())
        self.assertEqual(len(dashboard('recycle_list')), 3)

    def test_same_name_does_not_reuse_approvals_or_affect_other_projects(self):
        project = self.archive('A')
        dashboard('create', 'B')
        for folder in (project, self.root/'B'):
            security.manage(folder, 'project', 'security_policy', dict(scope='project', mode='auto'))
            with self.assertRaises(security.ApprovalRequired):
                security.authorize(folder, 'project', 'cloud', 'demo', 'text')
            approval, = dashboard('security_view', folder.name)['approvals']
            security.manage(folder, 'project', 'security_decide', dict(id=approval['id'], choice='project'))
        self.assertFalse(self.empty()['errors'])
        dashboard('create', 'A')
        for key in ('approvals', 'policies'):
            self.assertFalse(dashboard('security_view', 'A')[key])
            self.assertTrue(dashboard('security_view', 'B')[key])

    def test_pending_dispatch_prevents_removal(self):
        project = self.archive('pending')
        with closing(connection(project)) as db, db:
            db.execute("INSERT INTO dispatches VALUES('t','project',0,'P4','test',NULL,NULL)")
        self.assertIn('未完成', self.empty()['errors'][0]['reason'])
        self.assertTrue((project/'design/板子.txt').exists())

    def test_nested_link_is_rejected_before_deleting_files(self):
        project = self.archive('A')
        outside = self.tmp/'outside'
        outside.mkdir()
        (outside/'keep').touch()
        link = project/'design'/'link'
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.assertTrue(self.empty()['errors'])
        self.assertTrue((outside/'keep').exists())
        self.assertTrue((project/'design/板子.txt').is_file())
        self.assertEqual(len(dashboard('recycle_list')), 1)

    def test_partial_failure_remains_listed_for_retry(self):
        project = self.archive('retry')
        original = Path.rmdir

        def refuse(path):
            if path == project:
                raise PermissionError('busy')
            return original(path)

        with patch.object(Path, 'rmdir', refuse):
            self.assertTrue(self.empty()['errors'])
        self.assertEqual(dashboard('recycle_list')[0]['project'], project.name)
        self.assertFalse(self.empty()['errors'])
        self.assertFalse(project.exists())
