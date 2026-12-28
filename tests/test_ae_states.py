import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.pipeline import human_review, progress, stages
from reda.pipeline.prerequisites import upstream


class EvidenceVersions(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_PROJECTS=str(root),REDA_CONFIG_HOME=str(root/'config')))
        self.project = root/'fixture'
        stages.init(self.project)
        for key in stages.IDS[:4]:
            path = self.project/stages.card_for(self.project,key)['rule']['files'][0]
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_text('first',encoding='utf8')

    def sign(self,key):
        review = human_review.preview(self.project,key)
        state = human_review.submit(self.project,key,dict(reviewer='fixture',approved=True,revision=review['revision']))
        self.assertEqual(state['status'],'passed',state)

    def test_changed_parent_stays_stale_after_resigning(self):
        for key in stages.IDS[1:4]:
            self.sign(key)
        self.assertEqual(len(upstream(self.project)),4)
        self.assertEqual(progress.report(self.project)['stages'][2]['verification'],'PASS')
        stored = self.project/'.pipeline/P2.json'
        previous = stored.read_bytes()
        (self.project/'spec.md').write_text('second',encoding='utf8')
        blocked = dashboard('view','fixture')['stages'][2]['engineering']
        self.assertEqual((blocked['execution'],blocked['verification'],blocked['approval']),('completed','BLOCKED','pending'))
        self.assertIn('上游工序 P2',blocked['reasons'][0])
        self.sign('P0')
        view = dashboard('view','fixture')
        self.assertEqual(view['stages'][2]['status'],'blocked')
        self.assertIn('上游验收版本',progress.report(self.project)['stages'][2]['changed'])
        self.assertEqual(stored.read_bytes(),previous)
        files = {d['stage']:d['verification'] for d in view['deliverables']}
        self.assertEqual((files['P0'],files['P2']),('current','stale'))
        with self.assertRaisesRegex(ValueError,'上游未验收 P2'):
            upstream(self.project)
        self.assertEqual(stages.run(self.project,'P2')['status'],'failed')
        self.sign('P2')
        self.assertEqual(progress.report(self.project)['next_check'],'P4')

    def test_review_preview_cannot_cross_upstream_change(self):
        self.sign('P0')
        revision = human_review.preview(self.project,'P2')['revision']
        (self.project/'spec.md').write_text('changed',encoding='utf8')
        self.sign('P0')
        with self.assertRaisesRegex(ValueError,'前置证据'):
            human_review.submit(self.project,'P2',dict(reviewer='fixture',approved=True,revision=revision))
        self.assertFalse((self.project/'reviews/P2.json').exists())
