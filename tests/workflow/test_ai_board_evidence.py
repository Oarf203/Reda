"""Physical files must stay in sync with the declared P7/P8/P10 revision."""
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.core.jsonio import load_json, store
from reda.pipeline import board_evidence, human_review, progress, stages


def sha(data):
    return hashlib.sha256(data).hexdigest()


class SameBoard(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'cfg'),REDA_PROJECTS=str(root)))
        self.p = root/'review'
        stages.init(self.p, stages.IDS[:stages.IDS.index('P7')])
        self.board = self.p/'board'/'pcb.epcb2'
        self.board.parent.mkdir()
        self.board.write_bytes(b'board 1')
        self.refs = dict(board_file='board/pcb.epcb2',pcb_sha256=sha(b'board 1'))
        self.route = self.p/'routing.md'
        self.route.write_text('route\n<!-- reda-board '+json.dumps(self.refs)+' -->')
        self.drc = self.p/'pcb-drc.json'
        self.raw = dict(state='passed',totalCount=0,violations=[],failedItems=0)
        store(self.drc,dict(self.raw,**self.refs))
        (self.p/'dfm.md').write_text('dfm')
        self.fab = self.p/'fab/Gerber.zip'
        self.fab.parent.mkdir()
        self.fab.write_bytes(b'plot 1')
        self.manifest = dict(format='reda-fab-v1',files={'fab/Gerber.zip':sha(b'plot 1')},**self.refs)
        store(self.p/'fab-manifest.json',self.manifest)

    def submit(self,stage):
        preview = human_review.preview(self.p,stage)
        result = human_review.submit(self.p,stage,dict(reviewer='QA',approved=True,revision=preview['revision']))
        self.assertEqual(result['status'],'passed',result)
        return result

    def stages(self):
        return {s['key']:s['verification'] for s in progress.report(self.p)['stages']}

    def test_changing_board_or_fab_invalidates_chain(self):
        self.submit('P7')
        self.assertEqual(stages.run(self.p,'P8')['status'],'passed')
        self.submit('P9')
        signed = self.submit('P10')
        self.assertEqual(signed['evidence']['checked_files'],1)
        self.assertEqual(signed['artifacts']['fab/Gerber.zip'],sha(b'plot 1'))
        self.fab.write_bytes(b'plot 2')
        self.assertEqual(self.stages()['P10'],'BLOCKED')
        self.assertEqual(stages.run(self.p,'P10')['status'],'failed')
        self.fab.write_bytes(b'plot 1')
        self.assertEqual(stages.run(self.p,'P10')['status'],'passed')
        self.board.write_bytes(b'board 2')
        view = self.stages()
        self.assertEqual([view[k] for k in ('P7','P8')],['BLOCKED','BLOCKED'])
        self.assertEqual(stages.run(self.p,'P9')['status'],'blocked')

    def test_changed_before_sig_or_missing_attachment_digest(self):
        preview = human_review.preview(self.p,'P7')
        self.board.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            human_review.submit(self.p,'P7',dict(reviewer='QA',approved=True,revision=preview['revision']))
        path = self.p/'reviews/P7.json'
        self.assertFalse(path.exists())
        self.board.write_bytes(b'board 1')
        self.submit('P7')
        payload = load_json(path)
        del payload['attachments_revision']
        store(path,payload)
        self.assertEqual(stages.run(self.p,'P7')['status'],'failed')

    def test_same_hash_on_another_board_does_not_match(self):
        self.submit('P7')
        path = self.p/'other.epcb2'
        path.write_bytes(self.board.read_bytes())
        for report in (self.raw,dict(self.raw,**self.refs,extra='none') | {'board_file':path.name},
                       dict(self.raw,board_file='board/pcb.epcb2',pcb_sha256='0'*64)):
            store(self.drc,report)
            self.assertEqual(stages.run(self.p,'P8')['status'],'failed')

    def test_invalid_manifest(self):
        self.submit('P7')
        self.assertEqual(stages.run(self.p,'P8')['status'],'passed')
        self.submit('P9')
        invalid = [{}, {'file':'file'}, dict(self.manifest,files={}), dict(self.manifest,format='other')]
        for bad in ('../job.zip','fab/../job.zip','fab//x','fab/.pipeline/x','c:/plot.zip',
                    'fab\\x','fab/name:other','test/result.zip','fab/absent.zip'):
            invalid.append(dict(self.manifest,files={bad:sha(b'plot 1')}))
        for value in invalid:
            store(self.p/'fab-manifest.json',value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                human_review.preview(self.p,'P10')

    def test_legacy_documents_and_drc_keep_their_scope(self):
        self.route.write_text('manual routing')
        self.submit('P7')
        store(self.drc,self.raw)
        self.assertEqual(stages.run(self.p,'P8')['status'],'passed')
        self.submit('P9')
        (self.p/'fab-manifest.json').write_text('legacy report')
        self.submit('P10')
        for bad in ('<!-- reda-board ', '<!-- reda-board {} -->',self.route.read_text()+'<!-- reda-board x -->'):
            with self.assertRaises(ValueError):
                board_evidence.verify(self.p,'P7',bad)
