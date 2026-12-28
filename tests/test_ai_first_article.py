"""A rehearsal can inform a first article, but must never be signed as one."""
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.core.jsonio import load_json, store
from reda.pipeline import human_review, progress, rules, stages
from reda.pipeline.evidence import SAMPLE_HOLD


class FirstArticle(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'cfg'),REDA_PROJECTS=str(root)))
        self.project = root/'sample'
        stages.init(self.project, stages.IDS[:stages.IDS.index('P11')])
        self.body = self.project/'first-article.md'
        self.signoff = self.project/'reviews/P11.json'
        self.hold = b'\xef\xbb\xbf# Plan\r\n<!-- reda-first-article unmeasured -->\r\n'
        self.body.write_bytes(self.hold)

    def test_explicit_marker_guides_user_instead_of_asking_for_signature(self):
        view = progress.report(self.project)
        self.assertEqual(view['next_action']['hint'],SAMPLE_HOLD)
        self.assertEqual(view['next_action']['action'],'recheck')
        self.assertFalse(view['stages'][-2]['document']['ready'])
        self.assertNotIn('自动生成',str(view['stages'][-2]['reasons']))
        with self.assertRaisesRegex(ValueError,'实物测量'):
            human_review.preview(self.project,'P11')
        result = stages.run(self.project,'P11')
        self.assertEqual(result['evidence'],dict(status='unverified',error=SAMPLE_HOLD))
        self.assertEqual(progress.report(self.project)['stages'][-2]['reasons'],[SAMPLE_HOLD])
        self.assertFalse(self.signoff.exists())

    def test_matching_signature_cannot_override_marker(self):
        self.signoff.parent.mkdir()
        store(self.signoff,dict(reviewer='QA',approved=True,artifact_sha256=sha256(self.hold).hexdigest()))
        with self.assertRaisesRegex(ValueError,'不可签认'):
            rules.evaluate(stages.card_for(self.project,'P11')['rule'],[self.body,self.signoff])
        self.assertEqual(stages.run(self.project,'P11')['status'],'failed')
        self.assertEqual(stages.run(self.project,'P12')['status'],'blocked')
        missing = progress.report(self.project)['stages'][-1]
        self.assertEqual(missing['reasons'],['请先验收上游工序 P12','缺少：review.md'])
        (self.project/'review.md').write_bytes(b'Engineering review only')
        item = progress.report(self.project)['stages'][-1]
        self.assertEqual(item['reasons'],['请先验收上游工序 P12'])
        self.assertEqual(item['requires'],['P11'])  # stable storage key
        self.assertFalse(item['document']['ready'])

    def test_legacy_review_and_marked_edit_during_preview(self):
        self.body.write_bytes('测量记录已核对'.encode())
        preview = human_review.preview(self.project,'P11')
        submit = dict(approved=True,reviewer='QA',revision=preview['revision'])
        self.body.write_bytes(b'# text\n<!--  REDA-FIRST-ARTICLE\tunmeasured-->')
        with self.assertRaisesRegex(ValueError,'实物测量'):
            human_review.submit(self.project,'P11',submit)
        self.assertFalse(self.signoff.exists())
        self.body.write_bytes('测量记录已核对'.encode())
        self.assertEqual(human_review.submit(self.project,'P11',submit)['status'],'passed')
        self.assertEqual(progress.report(self.project)['sample'],'PASS')
        (self.project/'review.md').write_bytes(self.hold)
        self.assertIn('revision',human_review.preview(self.project,'P12'))

    def test_pass_saved_before_guard_is_rechecked(self):
        self.body.write_bytes(b'legacy document')
        old = human_review.preview(self.project,'P11')
        human_review.submit(self.project,'P11',dict(approved=True,reviewer='QA',revision=old['revision']))
        # Reconstruct an older version's internally consistent pass over a marked file.
        self.body.write_bytes(self.hold)
        digest = sha256(self.hold).hexdigest()
        store(self.signoff,dict(load_json(self.signoff),artifact_sha256=digest))
        path = self.project/'.pipeline/P11.json'
        state = load_json(path)
        state['artifacts'][self.body.name] = digest
        state['artifacts']['reviews/P11.json'] = sha256(self.signoff.read_bytes()).hexdigest()
        store(path,state)
        view = progress.report(self.project)
        self.assertEqual(view['sample'],'BLOCKED')
        self.assertEqual(view['next_action']['hint'],SAMPLE_HOLD)
        self.assertEqual(stages.run(self.project,'P12')['status'],'blocked')
        self.assertEqual(load_json(path),state)
