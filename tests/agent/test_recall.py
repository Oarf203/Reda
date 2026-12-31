import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reda.model import conversations, recall
from reda.pipeline import shared, stages


class RecallTests(unittest.TestCase):
    def setUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'sample'
        stages.init(self.project)
        self.enterContext(patch('reda.model.providers.settings', return_value={'active':'mock'}))

    def test_large_receipts_and_evidence(self):
        noise = '\\"' * 50000
        context = dict(id='P8', evidence={'status':'fail','violations':['Safe Spacing',noise]},
                       receipts=['latest result',noise], checkpoint=noise,
                       shared={'records':[], 'changes':[{'decision_reason':'thermal limit'}]},
                       handoff={'summary':noise,'next':'measure C4','updated_since':['REQ-12']})
        raw = recall.encode_context(context)
        self.assertLessEqual(len(raw),10000)
        data = json.loads(raw)
        for key, expected in [('evidence','Safe Spacing'),('receipts','latest result'),
                              ('handoff','measure C4'),('shared','thermal limit')]:
            self.assertIn(expected,str(data[key]))

    def test_fresh_check_replaces_old_failure(self):
        from reda.model import orchestrator
        contexts = []
        def infer(context, guide):
            contexts.append(context)
            if len(contexts)==1:
                return {'answer':json.dumps({'tool':'check_drc','args':{}})}
            return {'answer':'ok'}
        initial = dict(id='P8',status='failed',evidence={'status':'fail','error':'obsolete'})
        fresh = dict(id='P8',status='passed',evidence={'status':'pass','totalCount':0})
        with patch('reda.model.stage_tools.execute',return_value=fresh):
            orchestrator.respond(self.project,'P8',initial,infer,None)
        self.assertEqual(contexts[-1]['status'],'passed')
        self.assertNotIn('obsolete',recall.encode_context(contexts[-1]))

    def test_closed_change_preserves_both_reasons(self):
        def act(stage,action,**args):
            return shared.operate(self.project,stage,action,args)
        act('P0','publish_record',key='REQ-12',value='1 A',evidence='spec')
        cid=act('P6','request_change',key='REQ-12',version=1,value='500 mA',reason='heat',evidence='estimate')['id']
        act('project','decide_change',id=cid,accept=True,reason='longer charge accepted')
        act('P6','resume_change',id=cid,evidence='verified')
        act('P0','publish_record',key='REQ-1',value='other',evidence='spec')
        brief=recall.brief(act('project','shared_status'),'REQ-12')
        self.assertEqual(brief['records'][0]['value'],'500 mA')
        self.assertEqual(brief['changes'][0]['reason'],'heat')
        self.assertEqual(brief['changes'][0]['decision_reason'],'longer charge accepted')
        self.assertEqual(brief['open_change_count'],0)

    def test_archive_recall_is_scoped_and_pageable(self):
        def act(action,**args):
            return conversations.handle(self.project,'P3',action,args)
        reply=dict(provider='mock',model='mock',answer='x'*1500+' SPI_MODE_3')
        with patch('reda.model.providers.ask',return_value=reply) as model:
            act('ask',question='initial')
            for i in range(9):
                model.return_value=dict(reply,answer='other')
                act('ask',question=str(i))
            turns=act('thread')['turns']
            act('handoff',number=1,last=turns[-1]['id'],next='check interface')
            act('ask',question='SPI_MODE_3')
            ctx=model.call_args.args[2]
            self.assertEqual(ctx['handoff']['next'],'check interface')
            hit=ctx['history_hits'][0]
            self.assertIn('SPI_MODE_3',hit['excerpt'])
            query={'kind':'turns','id':hit['id']}
            page=recall.retrieve(self.project,'P3',query)
            query['offset']=page['next_offset']
            self.assertIn('SPI_MODE_3',recall.retrieve(self.project,'P3',query)['excerpt'])
            with self.assertRaises(ValueError): recall.retrieve(self.project,'P4',query)
