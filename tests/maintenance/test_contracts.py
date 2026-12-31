import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda import planning
from reda.core import security
from reda.ops import edit_journal as edits
from reda.references.catalog import fingerprint


class Contracts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        (self.project/'.pipeline').mkdir()
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=tmp.name))

    def test_existing_digest_formats(self):
        value = dict(z='灯', a=1)
        self.assertEqual(planning._digest(value), hashlib.sha256('{"a":1,"z":"灯"}'.encode()).hexdigest())
        self.assertEqual(fingerprint(value), hashlib.sha256('{"a": 1, "z": "灯"}'.encode()).hexdigest())
        with self.assertRaises(ValueError):
            fingerprint(float('nan'))

    def test_capability_permissions(self):
        from reda.core.capabilities import catalog
        from reda.hardware_ir import service
        from reda.model import tool_registry
        from reda.skills.registry import SKILLS
        entries = {(item['family'],item['name']):item for item in catalog()}
        self.assertEqual(len(entries),len(service.TOOLS)+len(tool_registry.TOOLS)+len(SKILLS))
        for key in [('skill','sync_pcb'),('hardware','apply'),('hardware','restore')]:
            self.assertFalse(any(entries[key][flag] for flag in ('readonly','retry','parallel')))

    def test_index_batch_is_scoped_and_does_not_invent_evidence(self):
        from reda.references.catalog import Index
        index = Index(self.project)
        index.save('candidate','first',dict(title='a'))
        index.save('candidate','other',dict(title='b'))
        index.save('analysis','first',dict(boards=[]))
        with patch.object(index,'database',wraps=index.database) as database:
            rows = index.get_many(('candidate','analysis'),['first','missing'])
            self.assertEqual(database.call_count,1)
        self.assertEqual(rows,{('candidate','first'):dict(title='a'),('analysis','first'):dict(boards=[])})
        self.assertEqual(Index(self.project/'other').get_many(('candidate',),['first']),{})

    def test_racing_intents(self):
        args = self.project, self.project/'engineering/a.eprj3', 'P3', 'R1', 4, 5
        first, second = edits.EditIntent(*args), edits.EditIntent(*args)
        first.begin('candidate', 'backup', 'version', 'session')
        with self.assertRaises(edits.PendingEdit):
            second.begin('other', 'backup', 'version', 'session')
        self.assertEqual(edits.pending(self.project)[0]['detail']['target'], dict(x=4,y=5))
        first.finish('completed')
        self.assertEqual(edits.pending(self.project), [])

    def test_revision_approval_is_single_use(self):
        args = self.project, 'project'
        request = (*args, 'H5 复核许可、影响和回退后仅批准一次 · test', 'digest', security.control()[0])
        with self.assertRaises(security.ApprovalRequired):
            security.approve_copy_once(*request)
        ident = security.manage(*args,'security_view',{})['approvals'][0]['id']
        with self.assertRaises(ValueError):
            security.manage(*args,'security_decide',dict(id=ident,choice='project'))
        security.manage(*args,'security_decide',dict(id=ident,choice='once'))
        self.assertEqual(security.approve_copy_once(*request),ident)
        self.assertTrue(security.used_copy(*args,ident,'digest'))
        self.assertFalse(security.used_copy(self.project/'other','project',ident,'digest'))
        with self.assertRaises(security.ApprovalRequired):
            security.approve_copy_once(*request)
