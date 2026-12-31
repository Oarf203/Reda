"""Regression cases for the file guide, local navigation, and test entry points."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts.check_repository import ROOT, audit, inventory, markdown
from scripts.isolated_regression import (
    regression_directory, test_names as resolve_modules, ui_checks, windows_temp_parent,
)


class RepositoryGuide(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.upstream = 'third_party/archify/archify/entry.mjs'
        self.put(self.upstream, 'source')
        self.put('third_party/archify/UPSTREAM.json', json.dumps({
            'files': {'archify/entry.mjs': {'sha256': sha256(b'source').hexdigest()}}
        }))
        self.catalog = 'docs/architecture/ARCHIFY-FILES.md'
        self.entry = f'| [`archify/entry.mjs`](../../{self.upstream}) | 组件 |'
        self.put(self.catalog, self.entry)
        self.put('ui/index.html', '<script src="chat/chat.js"></script><link href="theme/base.css">')
        self.put('ui/theme/base.css', 'header { background: url("../icon.svg") }')
        self.put('ui/icon.svg', '<svg/>')
        self.put('ui/chat/chat.js', '// chat')
        self.put('README.md', '[说明](docs/FILES.md#查找文件) · [前端](ui/)')
        self.put('docs/FILES.md', '')
        self.tracked = {p.relative_to(self.root).as_posix() for p in self.root.rglob('*') if p.is_file()}
        self.rows = {p: f'| [`{p}`](../{p}) | 说明 |' for p in self.tracked if p != self.upstream}

    def put(self, name, text):
        file = self.root/name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding='utf-8')

    def issues(self, extra=''):
        self.put('docs/FILES.md', '# 查找文件\n' + '\n'.join(self.rows.values()) + '\n' + extra)
        return '\n'.join(audit(self.root, self.tracked)[1])

    def test_complete_inventory_and_css_relative_to_its_own_folder(self):
        self.assertEqual(self.issues(), '')

    def test_missing_guides_and_manifest_report_paths_once(self):
        required = ['docs/FILES.md', self.catalog, 'third_party/archify/UPSTREAM.json']
        for name in required:
            (self.root/name).unlink()
        self.assertEqual(audit(self.root, self.tracked)[1],
                         [f'missing file: {name}' for name in required])

    def test_malformed_manifest_identifies_the_source(self):
        for text in ('{', '{}', '{"files":[]}', '{"files":{"entry.mjs":{}}}'):
            with self.subTest(text=text):
                self.put('third_party/archify/UPSTREAM.json', text)
                self.assertIn('invalid manifest: third_party/archify/UPSTREAM.json', self.issues())

    def test_missing_duplicate_and_untracked_paths(self):
        del self.rows['README.md']
        self.rows['old.js'] = '| [`old.js`](../old.js) | 已移动 |'
        errors = self.issues(self.rows['ui/index.html'])
        self.assertIn('missing entry: README.md', errors)
        self.assertIn('duplicate entry: ui/index.html', errors)
        self.assertIn('untracked entry: old.js', errors)

    def test_existing_target_is_not_enough_for_an_index_row(self):
        self.rows['ui/index.html'] = '| [`ui/index.html`](../README.md) | 错链 |'
        self.assertIn('wrong index link: ui/index.html', self.issues())

    def test_case_sensitive_paths_missing_headings_and_orphan_assets(self):
        self.put('ui/index.html', '<script src="Chat/chat.js"></script>')
        self.put('README.md', '[标题](docs/FILES.md#已删除)')
        errors = self.issues()
        self.assertIn('broken link: ui/index.html -> Chat/chat.js', errors)
        self.assertIn('UI asset not referenced: ui/chat/chat.js', errors)
        self.assertIn('unknown heading: README.md -> docs/FILES.md#已删除', errors)

    def test_upstream_bytes_and_missing_files(self):
        self.put(self.upstream, 'modified')
        self.assertIn('changed upstream file:', self.issues())
        self.tracked.add('new.py')
        self.assertIn('missing file: new.py', self.issues())

    def test_upstream_description_is_required_once_with_the_exact_link(self):
        for content in ('', self.entry + '\n' + self.entry):
            self.put(self.catalog, content)
            self.assertIn('upstream catalog mismatch: archify/entry.mjs', self.issues())
        self.put(self.catalog, self.entry.replace('../../' + self.upstream, '../../README.md'))
        self.assertIn('wrong upstream link: archify/entry.mjs', self.issues())

    def test_anchors_repeated_headings_and_code_samples(self):
        slugs, links = markdown(
            '# 追溯 AJ\n# 追溯 AJ\n<a id="af3"></a>\n[文件](a.md)\n'
            '`[忽略](b.md)`\n```md\n# 示例\n[忽略](c.md)\n```')
        self.assertEqual(slugs, {'追溯-aj', '追溯-aj-1', 'af3'})
        self.assertEqual(links, ['a.md'])

    def test_short_names_and_nested_js_files(self):
        self.put('tests/agent/test_demo.py', '')
        self.put('tests/ui/test-chat.mjs', '')
        self.assertEqual(resolve_modules(['-v', 'test_demo.Case.test_one', 'tests.test_demo',
                                          'tests.agent.test_demo'], self.root),
                         ['-v', 'tests.agent.test_demo.Case.test_one',
                          'tests.agent.test_demo', 'tests.agent.test_demo'])
        self.assertIn(['node', '--check', str(self.root/'ui/chat/chat.js')], ui_checks(self.root))
        self.put('tests/pcb/test_demo.py', '')
        with self.assertRaisesRegex(ValueError, 'test_demo'):
            resolve_modules(['test_demo'], self.root)


class ProjectFolders(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    @unittest.skipUnless(shutil.which('git'), 'Git required for workspace inventory')
    def test_pending_moves_exclude_local_projects_and_keep_the_index(self):
        def git(*args):
            subprocess.run(['git', *args], cwd=self.root, check=True, capture_output=True)

        git('init', '-q')
        shutil.copyfile(ROOT/'.gitignore', self.root/'.gitignore')
        old = self.root/'old.md'
        old.write_bytes(b'project note')
        git('add', '.gitignore', 'old.md')
        before = inventory(self.root)
        target = self.root/'projects/MP4-FM-AJ/README.md'
        target.parent.mkdir(parents=True)
        old.rename(target)
        for private in ('private/board.eprj3', 'MP4-FM-AJ/.local/review/index.html',
                        'BREATH-555-R3/out/review.zip', 'INV48-CN/.pipeline/stage.json'):
            path = self.root/'projects'/private
            path.parent.mkdir(parents=True)
            path.write_bytes(b'private')
        self.assertEqual(inventory(self.root, True), {'.gitignore', 'projects/MP4-FM-AJ/README.md'})
        self.assertEqual(inventory(self.root), before)

    def test_portable_diagnostics_only_ship_the_selected_inputs(self):
        from reda.engine import operations, schematic_eval
        add_samples = runpy.run_path(str(ROOT/'scripts/build-portable.py'))['add_samples']
        expected = {
            'examples/schematic-v1.esch2', 'examples/inverter48/demo.json',
            'examples/inverter48/measurements.template.json',
            *(f'projects/BREATH-555-R3/checks/offline/{n}' for n in
              ('intent.json', 'pins.enet.json', 'r3.topology.json',
               'pcb-drc-pass.json', 'pcb-drc-fail.json')),
        }
        src = self.root/'src'
        for name in expected:
            (src/name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/name, src/name)
        (src/schematic_eval.R3_OFFLINE/'private.json').write_bytes(b'private')
        (src/'examples/notes.txt').write_bytes(b'private')
        stream = BytesIO()
        with ZipFile(stream, 'w') as archive:
            add_samples(archive, src)
        with ZipFile(stream) as archive:
            self.assertCountEqual(archive.namelist(), expected)
            archive.extractall(self.root/'runtime')
        with patch.object(operations.stages, 'CARDS', self.root/'runtime/steps'):
            result = operations.evaluate()
        self.assertTrue(result['ok'], result)

    def test_r3_archive_excludes_local_state_and_preserves_the_original(self):
        project = self.root/'BREATH-555-R3'
        original = ROOT/'projects/BREATH-555-R3/archive/BREATH-555-R3.zip'
        with ZipFile(original) as archive:
            members = archive.namelist()
        self.assertEqual(len(members), 19)
        for entry in members:
            target = self.root/entry
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/'projects'/entry, target)
        for folder in ('.local', '.pipeline', 'checks/offline', 'history/early', 'archive'):
            (project/folder).mkdir(parents=True, exist_ok=True)
            (project/folder/'extra.txt').write_bytes(b'private')
        snapshot = project/'archive'/original.name
        shutil.copyfile(original, snapshot)
        report = project/'checks/review.json'
        recorded = report.read_bytes()
        package = project/'out'/original.name
        package.parent.mkdir()
        # Replacing an existing output must not change an archive sharing its inode.
        try:
            os.link(snapshot, package)
        except OSError:
            package.write_bytes(b'old package')
        subprocess.run([sys.executable, '-B', '-X', 'utf8', str(project/'review.py')],
                       cwd=self.root, check=True, capture_output=True)
        self.assertEqual(snapshot.read_bytes(), original.read_bytes())
        self.assertEqual(report.read_bytes(), recorded)
        self.assertFalse((self.root/original.name).exists())
        with ZipFile(package) as archive:
            self.assertCountEqual(archive.namelist(), members)
            self.assertIsNone(archive.testzip())
            self.assertEqual(json.loads(archive.read('BREATH-555-R3/checks/review.json')),
                             json.loads(recorded))


class RegressionCleanup(unittest.TestCase):
    def test_drive_network_and_already_extended_paths(self):
        self.assertEqual(windows_temp_parent(r'C:\TEMP'), r'\\?\C:\TEMP')
        self.assertEqual(windows_temp_parent(r'\\server\share\tmp'), r'\\?\UNC\server\share\tmp')
        self.assertEqual(windows_temp_parent(r'\\?\C:\TEMP'), r'\\?\C:\TEMP')

    def test_nested_build_cache_is_removed_even_after_a_failed_run(self):
        with self.assertRaisesRegex(RuntimeError, 'fixture failed'):
            with regression_directory() as folder:
                self.assertFalse(folder.startswith(r'\\?'))
                path = Path(windows_temp_parent(folder) if Path(folder).drive else folder)
                nested = path / ('build-' + 'a'*80) / ('b'*85) / ('c'*85)
                nested.mkdir(parents=True)
                (nested/'example.o').write_bytes(b'fixture')
                self.assertGreater(len(str(nested)), 260)
                raise RuntimeError('fixture failed')
        self.assertFalse(Path(folder).exists())
