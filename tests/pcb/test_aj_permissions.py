"""The two PCB write approvals must remain independent and be consumed together."""
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.core import security
from reda.pipeline.stages import init


class PairedDecisionTests(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'profile')))
        self.project=root/'test'
        init(self.project)
        self.agent='P6'
        # The default standard setting is implicit. Create an explicit policy
        # in this isolated profile to exercise both one-time decisions.
        self.manage('security_policy',scope='agent',mode='auto')
        self.manage('security_policy',scope='agent',mode='standard')
        self.args=dict(board_file='engineering/tiny/pcb/main.epcb2',plan_id='a'*64)
        self.params=dict(snapshot='b'*64,source='engineering/tiny/tiny.eprj3',plan_id='a'*64)

    def manage(self,command,**args):
        return security.manage(self.project,self.agent,command,args)

    def attempt(self):
        with security.session(self.project,self.agent):
            with security.pcb_candidate_guard(self.project,self.agent,'pcb_build',self.args,self.params):
                security.checkpoint()

    def pending(self,action):
        with self.assertRaises(security.ApprovalRequired):self.attempt()
        rows=self.manage('security_view')['approvals']
        current,=[r for r in rows if r['action']==action and r['state']=='pending']
        self.assertTrue(current['once_only'])
        return current['id']

    def test_one_of_two_does_not_consume_or_publish(self):
        first=self.pending('copy')
        self.manage('security_decide',id=first,choice='once')
        second=self.pending('project')
        self.assertEqual([r['state'] for r in self.manage('security_view')['approvals'] if r['id']==first],['once'])
        self.manage('security_decide',id=second,choice='once')
        self.attempt()
        self.assertEqual(self.manage('security_view')['approvals'],[])
        self.assertNotEqual(first,self.pending('copy'))

    def test_changed_revision_does_not_inherit_project_decision(self):
        for action in ('copy','project'):
            self.manage('security_decide',id=self.pending(action),choice='once')
        self.params['snapshot']='c'*64
        new=self.pending('project')
        self.manage('security_decide',id=new,choice='rejected')
        with self.assertRaises(security.AccessDenied):self.attempt()

    def test_expiration_and_stop(self):
        for action in ('copy','project'):
            self.manage('security_decide',id=self.pending(action),choice='once')
        with patch('reda.core.security.time.time',return_value=9999999999):
            with self.assertRaises(security.ApprovalRequired):self.attempt()
        self.manage('security_stop')
        with self.assertRaises(ValueError):self.attempt()

    def test_parent_deny_and_no_policy_bypass(self):
        security.manage(self.project,'project','security_policy',dict(scope='agent',mode='read'))
        with security.session(self.project,'project'),self.assertRaises(security.AccessDenied):
            self.attempt()
        self.assertFalse(self.manage('security_view')['approvals'])
