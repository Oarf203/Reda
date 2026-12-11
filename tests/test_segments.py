import json
import os
import tempfile
import unittest
from unittest.mock import patch

from reda.engine.dashboard import dashboard


class SegmentTests(unittest.TestCase):
    def test_rotate_while_delegated(self):
        def action(scope, name, **args):
            return dashboard(name,'board',scope,json.dumps(args))

        def mock(name, question, context, *args):
            if context['id']=='P8':
                action('project','handoff',number=1,last=0,next='Review incoming P8 result')
                answer='P8 evidence arrived'
            elif 'receipts' in context:
                answer='Checked'
            else:
                answer=json.dumps({'tool':'delegate','args':{'stage':'P8','task':'Check PCB'}})
            return dict(provider=name, model='test',answer=answer)

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, REDA_PROJECTS=tmp), patch('reda.model.providers.ask',side_effect=mock):
            dashboard('create','board')
            action('project','ask',question='Review board')
            current=action('project','thread')
            self.assertEqual(current['segment']['number'],2)
            receipt,=current['receipts']
            handoff=json.loads(current['segment']['handoff'])
            self.assertEqual(receipt['id'],handoff['tasks'][0]['id'])
            self.assertIn('P8 evidence arrived',receipt['result'])
            self.assertEqual(action('project','thread')['receipts'],[receipt])
            self.assertEqual(action('P8','thread')['segment']['number'],1)
            with self.assertRaises(ValueError):
                action('project','handoff',number=1,last=0,next='duplicate')

    def test_compress_archive_continue(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, REDA_PROJECTS=tmp), patch('reda.model.providers.ask',return_value=dict(provider='p',model='test',answer='result')):
            dashboard('create','board')
            def act(name,**args):
                return dashboard(name,'board','P6',json.dumps(args))
            for i in range(5):act('ask',question=str(i))
            before=act('thread')['turns'];token=dict(number=1,last=before[-1]['id'])
            self.assertEqual(act('compress',**token)['covered'], before[-3]['id'])
            act('handoff',**token,next='Continue thermal checks')
            act('ask',question='Resume')
            self.assertEqual(len(act('thread')['turns']),1)
            self.assertEqual(act('archive',number=1)['turns'],before)
