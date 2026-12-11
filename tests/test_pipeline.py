import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from reda.pipeline import stages


class PipelineTests(unittest.TestCase):
    def test_two_projects_share_rules_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cards = root / 'cards'
            shutil.copytree(stages.CARDS, cards)
            projects = [root / 'A', root / 'B']
            for project in projects:
                stages.init(project, stages.IDS[:6])
                self.assertEqual(len(list((project / '.pipeline').glob('P*.json'))), 13)
                artifact = project / 'placement.json'
                artifact.write_text('{"max_decoupling_mm":2.5}')
                (project / 'reviews').mkdir()
                (project / 'reviews/P6.json').write_text(json.dumps(dict(reviewer='test', approved=True,
                    artifact_sha256=hashlib.sha256(artifact.read_bytes()).hexdigest())))
            self.assertEqual(stages.run(projects[0], 'P6', cards)['status'], 'passed')
            self.assertEqual(stages.read_stage(projects[1], 'P6')['status'], 'pending')
            self.assertEqual(stages.run(projects[1], 'P6', cards)['status'], 'passed')
            card = cards / 'P6.json'
            data = json.loads(card.read_text())
            data['rule']['max_decoupling_mm'] = 2.0
            card.write_text(json.dumps(data))
            for project in projects:
                self.assertEqual(stages.run(project, 'P7', cards)['status'], 'blocked')
                result = stages.run(project, 'P6', cards)
                self.assertEqual(result['evidence'], dict(status='fail', measured_mm=2.5, limit_mm=2.0))

    def test_cli_dependency_and_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            def cli(*args):
                cmd = [sys.executable, '-B', '-m', 'reda.engine', *args, '--project', tmp]
                p = subprocess.run(cmd, capture_output=True, text=True, cwd=stages.CARDS.parent)
                return p.returncode, json.loads(p.stdout)
            self.assertEqual(cli('init')[0], 0)
            code, result = cli('run', 'P6')
            self.assertEqual((code, result['status'], result['requires']), (1, 'blocked', ['P5']))
            for field in ('--reason', '--owner', '--rule'):
                opts = {'--owner':'reviewer', '--reason':'prototype only', '--rule':'spacing'}
                opts[field] = ' '
                self.assertEqual(cli('decision', 'P6', 'waiver', *sum(([k,v] for k,v in opts.items()), []))[0], 2)
            for kind in ('selection','waiver','revision'):
                self.assertEqual(cli('decision','P6',kind,'--owner','test','--reason','test reason','--rule','spacing')[0], 0)
            rows = (Path(tmp) / '.pipeline/ledger.jsonl').read_text().splitlines()
            self.assertEqual([json.loads(row)['kind'] for row in rows], ['selection','waiver','revision'])
            self.assertEqual(cli('status')[1][6]['status'], 'blocked')
