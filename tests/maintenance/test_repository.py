"""Regression cases for the file guide, local navigation, and test entry points."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from scripts.check_repository import audit, markdown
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
