"""Offline checks for bound drafts and board deliveries. No model or native editor required."""
from contextlib import closing
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda import hardware_ir
from reda.core import security
from reda.core.digest import fingerprint, sha
from reda.core.jsonio import load_json, store
from reda.engine.dashboard import dashboard
from reda.model import board_tools, receipts, thread_store, turn_evidence
from reda.references.catalog import Index


class Deliveries(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=str(home/'config'),
                                    REDA_PROJECTS=str(home/'projects'),REDA_REFERENCE_ROOTS=''))
        self.project = home/'projects/trial'
        dashboard('create','trial')
        self.root = self.project/'candidates'/('a'*32)
        self.review = self.root/'review'
        self.review.mkdir(parents=True)
        self.input = self.project/'engineering/tiny'
        self.source = self.root/'tiny'
        self.file = self.source/'pcb/main.epcb2'
        self.config = self.project/'board-constraints.json'

    def build(self):
        for base in (self.input,self.source):
            (base/'pcb').mkdir(parents=True)
            store(base/'tiny.eprj3',dict(format='folder'))
            (base/'pcb/main.epcb2').write_bytes(b'input' if base==self.input else b'board')
        self.config.write_bytes(b'{}')
        files = hardware_ir.inventory(self.input)
        plan = dict(schema='reda.autoboard.plan.v1',id='b'*64,snapshot=fingerprint(files),
                    files=files,inputs={self.config.name:sha(b'{}')},pcb='pcb/main.epcb2',
                    source='engineering/tiny/tiny.eprj3')
        snapshot = fingerprint(hardware_ir.inventory(self.source))
        (self.review/'review-Gerber.zip').write_bytes(b'plot')
        (self.review/'review.356a').write_bytes(b'ipc')
        cam = dict(pcb_sha256=sha(b'board'),gerber_sha256=sha(b'plot'),ipc_sha256=sha(b'ipc'),
                   opens=0,shorts=0,unassigned_copper=0,production='blocked',status='PASS')
        store(self.review/'native-drc.json',dict(pcb_sha256=sha(b'board'),snapshot=snapshot,
              totalCount=0,failedItems=0,state='passed',violations=[]))
        store(self.review/'plan.json',plan)
        store(self.review/'cam.json',cam)
        store(self.review/'constraints.json',{})
        store(self.review/'solution.json',{})
        store(self.review/'review.json',dict(schema='reda.autoboard.review.v1',plan=plan['id'],
              snapshot=snapshot,input=plan['snapshot'],authorized=False,production='blocked',
              checks=dict(cam=cam,violations=0,drc='PASS',erc='UNVERIFIED')))
        self.register()

    def register(self):
        plan = load_json(self.review/'plan.json')
        review = load_json(self.review/'review.json')
        relative = lambda file:file.relative_to(self.project).as_posix()
        self.record = dict(plan=plan['id'],inputs=plan['inputs'],snapshot=review['snapshot'],
             source=relative(self.source/Path(plan['source']).name),files=hardware_ir.inventory(self.source),
             board_file=relative(self.file),engine='autoboard',status='PASS',write_status='PASS',
             native_drc='PASS',cam=review['checks']['cam'],production='blocked',authorized=False,
             evidence={relative(p):sha(p.read_bytes()) for p in self.review.iterdir()},
             erc=review['checks']['erc'],recovery='c'*64,quality=plan.get('result',{}),repairs=[],scope='fixture')
        Index(self.project).save('autoboard',plan['id'],self.record)
        self.summary = board_tools.summarize(self.record)
        self.step = dict(tool='pcb_build',status='PASS',result=receipts._compact(self.summary,'pcb_build'))
        self.save([self.step])

    def save(self, steps, outcome=None):
        with closing(thread_store.connection(self.project)) as db, db:
            tid = db.execute("""INSERT INTO turns(stage,question,answer,provider,model,created)
                           VALUES('P6','布板','完成','local','test','then')""").lastrowid
            db.execute('INSERT INTO turn_tools VALUES(?,?)',(tid,json.dumps(steps)))
            if outcome:
                db.execute('INSERT INTO turn_outcomes VALUES(?,?)',(tid,json.dumps(outcome)))
        page = dashboard('thread','trial','P6','{"page":true}')
        self.turn = page['turns'][-1]
        self.ref = dict(number=1,turn_id=tid,step=1,history_id=page['history_id'])

    def check(self, **args):
        return dashboard('turn_delivery','trial','P6',json.dumps({**self.ref,**args}))

    def test_dedup_no_counting_previews_inputs_replays_or_inherited_receipts(self):
        self.build()
        preview = dict(tool='pcb_quality',status='UNVERIFIED',result=dict(plan_id='b'*64,snapshot='d'*64))
        self.save([self.step,dict(self.step,reused=True),dict(self.step,result=dict(self.summary,replayed=True)),
                   dict(self.step,status='error'),dict(self.step,tool='read_input'),preview,
                   dict(self.step,result=dict(self.summary,reused=True)),self.step,self.step],dict(prior_steps=1))
        items = self.turn['deliveries']
        self.assertEqual([(v['kind'],v['steps']) for v in items],[('preview',[6]),('board',[8,9])])
        for step in range(1,8):
            with self.subTest(step=step), self.assertRaises(ValueError):
                self.check(step=step)
        self.assertEqual(self.check(step=8)['status'],'current')
        self.assertFalse(turn_evidence.deliveries(dict(stage='P6',steps=[dict(preview,result={})])))

    def test_verify_board_and_evidence_by_digest_and_input(self):
        self.build()
        self.assertEqual(security.classify('turn_delivery'),'read')
        self.assertNotIn('truncated',self.step['result'])
        item, = self.turn['deliveries']
        self.assertEqual(item['sha256'],sha(self.file.read_bytes()))
        for part in ('board','review','cam','drc'):
            data = self.check(part=part)
            self.assertEqual(data['status'],'current')
            self.assertFalse(data['authorized'])
            self.assertEqual(data['production'],'blocked')
            preview = data['preview']
            self.assertEqual(sha((self.project/preview['path']).read_bytes()),preview['sha256'])
        for path in [self.config,self.input/'pcb/main.epcb2',self.file,self.review/'review.json',
                     self.review/'review.356a',self.review/'review-Gerber.zip']:
            with self.subTest(file=path):
                raw = path.read_bytes()
                path.write_bytes(raw + b' ')
                stale = self.check(part='board')
                self.assertEqual(stale['status'],'inputs_changed' if path in (self.config,self.input/'pcb/main.epcb2') else 'changed')
                self.assertFalse(stale['files'])
                self.assertNotIn('preview',stale)
                path.write_bytes(raw)
        (self.review/'native-drc.json').unlink()
        self.assertEqual(self.check()['status'],'missing')

    def test_candidate_path_is_not_a_short_identifier(self):
        self.build()
        # A folder project can legitimately have a long descriptive PCB name.
        name = 'communication-board-'*4+'rev1.epcb2'
        self.file = self.file.rename(self.file.with_name(name))
        self.assertGreater(len(self.file.relative_to(self.project).as_posix()),128)
        plan = load_json(self.review/'plan.json')
        (self.input/'pcb/main.epcb2').rename(self.input/'pcb'/name)
        inputs = hardware_ir.inventory(self.input)
        store(self.review/'plan.json',dict(plan,pcb='pcb/'+name,files=inputs,snapshot=fingerprint(inputs)))
        digest = fingerprint(hardware_ir.inventory(self.source))
        report = load_json(self.review/'review.json')
        store(self.review/'review.json',dict(report,input=fingerprint(inputs),snapshot=digest))
        drc = load_json(self.review/'native-drc.json')
        store(self.review/'native-drc.json',dict(drc,snapshot=digest))
        self.register()
        self.assertEqual(self.check(part='board')['preview']['text'],'board')
        for path in ('candidates/../bad.epcb2','candidates/a/./b.epcb2','candidates/a//b.epcb2',
                     'candidates/a\\bad.epcb2','candidates/a/b:bad.epcb2'):
            self.save([dict(self.step,result=dict(self.summary,board_file=path))])
            self.assertNotIn('deliveries',self.turn)

    def test_damaged_continuation_or_replay_cannot_claim_a_delivery(self):
        self.build()
        self.save([dict(self.step,replayed=True)])
        self.assertNotIn('deliveries',self.turn)
        for raw in ('{','{"prior_steps":1,"prior_steps":0}','{"prior_steps":-1}'):
            with closing(thread_store.connection(self.project)) as db, db:
                db.execute("INSERT OR REPLACE INTO turn_outcomes VALUES(1,?)",(raw,))
            page = dashboard('thread','trial','P6','{"page":true}')
            turn = page['turns'][0]
            self.assertTrue(turn['incomplete'])
            self.assertEqual(turn['steps'],[self.step])
            self.assertNotIn('deliveries',turn)
            with self.assertRaises(ValueError):
                self.check(turn_id=1,part='board')

    def test_wrong_document_fails_even_when_report_is_rehashed(self):
        self.build()
        path = self.review/'native-drc.json'
        store(path,dict(load_json(path),pcb_sha256='0'*64))
        self.register()
        self.assertEqual(self.check(part='drc')['status'],'inconsistent')

    def test_no_path_arguments_no_partial_digest_and_no_index_rebinding(self):
        self.build()
        with self.assertRaises(ValueError):
            self.check(path='spec.md')
        with self.assertRaises(ValueError):
            self.check(history_id='a'*64)
        self.assertNotIn('preview',self.check(part='../../secrets'))
        Index(self.project).save('autoboard',self.record['plan'],dict(self.record,board_file='other.epcb2'))
        self.assertEqual(self.check()['status'],'inconsistent')
        self.save([dict(self.step,result=dict(self.summary,board_sha256=self.summary['board_sha256'][:12]))])
        self.assertEqual(self.check()['status'],'unbound')
        self.save([dict(self.step,result=dict(self.summary,receipt_sha256=None))])
        self.assertEqual(self.check()['status'],'unbound')
        self.save([dict(self.step,result=dict(self.summary,board_file='../outside.epcb2'))])
        self.assertNotIn('deliveries',self.turn)
