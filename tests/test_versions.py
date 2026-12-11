from pathlib import Path
import tempfile
import unittest

from reda.engine.versions import manage
from reda.pipeline.stages import init


class VersionTests(unittest.TestCase):
    def test_edit_delete_switch_and_preview(self):
        with tempfile.TemporaryDirectory() as root:
            project = Path(root) / '例子'
            init(project)
            def request(action, **args):
                return manage(project, 'version_' + action, args)
            self.assertEqual(request('status')['mode'], 'latest')
            request('mode', mode='full')
            note = project / '设计.md'
            note.write_text('first', encoding='utf8')
            first = request('save', message='初稿')['history'][0]['id']
            self.assertEqual(request('files', id=first), ['设计.md'])
            self.assertEqual(len(request('save')['history']), 1)
            note.write_text('second', encoding='utf8')
            second = request('save')['history'][0]['id']
            self.assertNotEqual(first, second)
            self.assertEqual(request('preview', id=first, path=note.name)['text'], 'first')
            self.assertEqual(request('preview', id=second, path=note.name)['text'], 'second')
            request('mode', mode='latest')
            with self.assertRaises(ValueError):
                request('save')
            note.unlink()
            request('mode', mode='full')
            last = request('save')['history'][0]['id']
            self.assertEqual(request('files', id=last), [])
            self.assertEqual(len(request('status')['history']), 3)
