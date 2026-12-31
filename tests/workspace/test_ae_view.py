import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.pipeline import catalog, stages


class ProjectReads(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.project = Path(root)/'example'
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=root, REDA_CONFIG_HOME=str(Path(root)/'settings')))
        stages.init(self.project)
        self.ledger = self.project/'.pipeline/ledger.jsonl'

    def test_read_backward_across_blocks_and_append(self):
        self.assertEqual(dashboard('decision_page','example'),dict(rows=[],next=None))
        for total in (50,51,100,125):
            with self.subTest(total=total):
                lines = [json.dumps(dict(i=i,reason='决策'*200),ensure_ascii=False) for i in range(total)]
                self.ledger.write_bytes(('\r\n\r\n'.join(lines)).encode())
                page = dashboard('decision_page','example')
                self.assertEqual(len(page['rows']),50)
                with self.ledger.open('ab') as f:
                    f.write(b'\n{"i":999}\n')
                rows = page['rows']
                while page['next']:
                    page = dashboard('decision_page','example','',page['next'])
                    rows.extend(page['rows'])
                self.assertEqual([r['i'] for r in rows], list(reversed(range(total))))
        for cursor in ('-1','bad','2','9999999'):
            with self.assertRaises(ValueError):
                dashboard('decision_page','example','',cursor)

    def test_large_project_bounded_response(self):
        from scripts.acceptance.ae_benchmark import fixture
        fixture(self.project.parent/'large','large')
        with patch.object(catalog,'custom',wraps=catalog.custom) as custom:
            view = dashboard('view','large')
        self.assertLessEqual(custom.call_count,2)
        self.assertEqual((len(view['stages']),len(view['files'])),(50,100))
        self.assertLess(len(json.dumps(view).encode()),65536)
        page = dashboard('decision_page','large')
        self.assertEqual(len(page['rows']),50)
        self.assertTrue(page['rows'][0]['reason'].endswith('9999'))
        delta = dashboard('deliverables','large','',view['stage_revision'])
        self.assertLess(len(json.dumps(delta).encode()),8192)

    def test_catalog_only_and_pruning(self):
        custom = catalog.add(self.project,'新工序',anchor='P0')
        self.ledger.write_text('not json',encoding='utf8')
        with patch('reda.pipeline.stages.read_stage',side_effect=AssertionError):
            rows = dashboard('stage_list','example')
        self.assertEqual(rows[2],dict(id=custom['id'],name='新工序',number='P3'))
        for folder in ('native-attempts','.pipeline','engineering'):
            path = self.project/folder/'a.eprj3'
            path.parent.mkdir(exist_ok=True)
            path.touch()
        with patch('reda.pipeline.catalog.label',side_effect=AssertionError):
            view = dashboard('view','example')
        self.assertNotIn('decisions',view)
        self.assertEqual(view['files'],[str(Path('engineering/a.eprj3'))])
        self.assertEqual([s['id'] for s in view['stages']],[s['id'] for s in rows])
        partial = dashboard('deliverables','example')
        self.assertEqual(partial['deliverables'],view['deliverables'])
        drawing = next(s for s in partial['stages'] if s['id']=='P4')
        self.assertFalse(drawing['can_draw'])
        self.assertIn('design.json',str(drawing['drawing']['missing']))
        self.assertIn('verification',drawing['engineering'])
        revision = view['stage_revision']
        unchanged = dashboard('deliverables','example','',revision)
        self.assertNotIn('stages',unchanged)
        (self.project/'spec.md').write_text('v1',encoding='utf8')
        changed = dashboard('deliverables','example','',revision)
        self.assertNotEqual(changed['stage_revision'],revision)
        self.assertEqual(changed['stages'][1]['id'],'P0')
