"""Bounded provider fallback with real local approvals, fake endpoints, and no network."""
import json
import os
from pathlib import Path
import socket
import ssl
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock
from urllib.error import HTTPError, URLError

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import tool_registry
from reda.pipeline import stages
from reda.references import hub, network, sources
from tests.agent import test_ah_dialogue as fixture
from tests.agent.test_ad_protocol import message


def page(data):
    response = Mock(headers={})
    response.read.return_value = json.dumps(data).encode()
    wrapper = Mock()
    wrapper.__enter__ = Mock(return_value=response)
    wrapper.__exit__ = Mock(return_value=False)
    return wrapper


PAPER = dict(message=dict(items=[dict(title=['Synthetic source'],URL='https://example.org/paper')]))


class SearchInChat(unittest.TestCase):
    setUp = fixture.Dialogue.setUp
    ask = fixture.Dialogue.ask
    thread = fixture.Dialogue.thread
    reply = fixture.Dialogue.reply

    def test_one_exact_search_card_resumes_without_repeating_model_or_approval(self):
        self.enterContext(patch.dict(os.environ,REDA_BRAVE_API_KEY='',REDA_GITHUB_TOKEN=''))
        github = self.enterContext(patch.object(sources,'github',return_value=[]))
        crossref = self.enterContext(patch('reda.references.research.build_opener')).return_value.open
        crossref.return_value = page(PAPER)
        args = dict(query='LOCAL-PRIVATE',kind='part',external='auto',public_query='TST321')
        self.http.side_effect = [fixture.call('engineering_search',args),message('已查到一条文献线索。')]
        self.assertTrue(self.ask('P1','按公开词 TST321 联网检索')['resumable'])
        card, = self.thread('P1')['pending']
        self.assertEqual(card['action'],'cloud')
        self.assertEqual(card['resource'],'自动检索 · GitHub → Crossref · TST321')
        self.assertFalse(card['task_allowed'])
        self.assertNotIn('team',card)
        self.assertEqual(self.http.call_count,1)
        github.assert_not_called()
        crossref.assert_not_called()
        self.reply(card,digest=card['digest'],choice='once')
        self.assertEqual(self.http.call_count,2)
        github.assert_called_once()
        crossref.assert_called_once()
        self.assertNotIn('LOCAL-PRIVATE',crossref.call_args.args[0].full_url)
        self.assertIn('Synthetic source',str(json.loads(self.http.call_args.args[0].data)))
        self.assertEqual(self.thread('P1')['pending'],[])
        with self.assertRaises(ValueError):
            self.reply(card,digest=card['digest'],choice='once')
        self.assertEqual(self.http.call_count,2)
        crossref.assert_called_once()


class Search(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.project = root/'projects'/'board'
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'settings'),REDA_REFERENCE_ROOTS='',
                                     REDA_PROJECTS=str(self.project.parent),REDA_GITHUB_TOKEN='',REDA_BRAVE_API_KEY=''))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline only')))
        self.open = self.enterContext(patch('urllib.request.OpenerDirector.open'))
        stages.init(self.project)

    def lookup(self,external='auto',term='TST321',query='LOCAL-PRIVATE'):
        return hub.engineering_search(self.project,'P1',query,kind='part',external=external,public_query=term)

    def decide(self,choice='once'):
        item, = dashboard('security_view','board')['approvals']
        self.assertEqual(item['action'],'cloud')
        self.assertNotIn('LOCAL-PRIVATE',str(item))
        dashboard('security_decide','board','P1',json.dumps(dict(choice=choice,id=item['id'])))
        return item['resource']

    def test_automatic_skip_unconfigured_and_recover_after_transport_failure(self):
        with self.assertRaises(security.ApprovalRequired):
            self.lookup()
        self.open.assert_not_called()
        self.assertEqual(self.decide(),'自动检索 · GitHub → Crossref · TST321')
        self.open.side_effect = [URLError(TimeoutError('private-path')),page(PAPER)]
        result = self.lookup()
        self.assertEqual(result['external_status'],'hit')
        self.assertEqual(result['external_source'],'crossref')
        self.assertEqual(result['attempts'][0]['code'],'timeout')
        self.assertEqual(result['skipped'],[dict(source='brave',code='missing_key')])
        self.assertEqual(result['external']['results'][0]['title'],'Synthetic source')
        self.assertFalse(result['authorized'])
        self.assertTrue(result['untrusted'])
        self.assertNotIn('private-path',str(result))
        for call in self.open.call_args_list:
            self.assertNotIn('LOCAL-PRIVATE',call.args[0].full_url)
            self.assertIn('TST321',call.args[0].full_url)
        with self.assertRaises(security.ApprovalRequired):
            self.lookup()
        self.assertEqual(self.open.call_count,2)

    def test_exact_plan_changes_require_new_approval_and_hit_stops(self):
        with self.assertRaises(security.ApprovalRequired):
            self.lookup()
        self.decide()
        os.environ['REDA_BRAVE_API_KEY']='private-header'
        with self.assertRaises(security.ApprovalRequired):
            self.lookup()
        rows = dashboard('security_view','board')['approvals']
        pending, = [r for r in rows if r['state']=='pending']
        self.assertIn('Brave → GitHub → Crossref',pending['resource'])
        self.assertNotIn('private-header',str(rows))
        self.open.assert_not_called()
        dashboard('security_decide','board','P1',json.dumps(dict(choice='once',id=pending['id'])))
        self.open.return_value = page(dict(web=dict(results=[dict(url='https://example.org',title='Fixture')])))
        result = self.lookup()
        self.assertEqual([r['source'] for r in result['attempts']],['brave'])
        self.assertEqual(self.open.call_count,1)
        self.assertNotIn('private-header',str(result))

    def test_no_match_switch_and_no_implicit_change_of_explicit_provider(self):
        with self.assertRaises(security.ApprovalRequired):
            self.lookup()
        self.decide()
        self.open.side_effect = [page(dict(items=[])),page(dict(message=dict(items=[])))]
        result = self.lookup()
        self.assertEqual(result['external_status'],'no_match')
        self.assertEqual(len(result['attempts']),2)
        self.assertEqual(self.open.call_count,2)
        failed = self.lookup('brave')
        self.assertFalse(failed['external_attempted'])
        self.assertEqual(failed['external_status'],'missing_key')
        self.assertIn('REDA_BRAVE_API_KEY',str(failed['warnings']))
        self.assertEqual(self.open.call_count,2)
        self.assertFalse(dashboard('security_view','board')['approvals'])

    def test_rejected_stopped_and_untrusted_terms_never_switch(self):
        for word in ('secret','sk-example','../data','board.eprj3','C:/Users/file','abc.json'):
            with self.subTest(word=word),self.assertRaises(ValueError):
                self.lookup(term=word)
        with self.assertRaises(security.ApprovalRequired):
            self.lookup()
        self.decide('rejected')
        with self.assertRaises(security.AccessDenied):
            self.lookup()
        self.open.assert_not_called()
        with self.assertRaises(security.ApprovalRequired):
            self.lookup(term='TST322')
        self.decide()
        with patch.object(sources,'github',side_effect=security.AccessDenied('stop')),self.assertRaises(security.AccessDenied):
            self.lookup(term='TST322')
        self.open.assert_not_called()

    def test_desktop_approval_exact_public_query_and_paper(self):
        def run(query,public):
            return dashboard('reference_search','board','P1',json.dumps(dict(query=query,auto=public)))
        self.assertEqual(run('TLC555','TST321')['external_status'],'not_needed')
        self.assertFalse(dashboard('security_view','board')['approvals'])
        first = run('LOCAL-PRIVATE','TST321')
        self.assertEqual(first['external_status'],'pending')
        self.assertNotIn('LOCAL-PRIVATE',str(first['approval']))
        self.open.assert_not_called()
        self.assertEqual(first['approval']['resource'],self.decide())
        self.open.side_effect = [page(dict(items=[])),page(PAPER)]
        answer = run('LOCAL-PRIVATE','TST321')
        self.assertFalse(answer['candidates'])
        self.assertEqual(answer['external']['results'][0]['url'],'https://example.org/paper')
        self.assertEqual(answer['external_status'],'hit')

    def test_schema_and_local_first(self):
        data = tool_registry.validate('engineering_search',dict(query='TLC555',external='auto',public_query='TST321'))
        result = hub.execute(self.project,'P1','engineering_search',data['params'])
        self.assertEqual(result['reason'],'local_hit')
        self.assertEqual(result['external_status'],'not_needed')
        self.assertFalse(result['external_attempted'])
        self.assertFalse(dashboard('security_view','board')['approvals'])
        self.open.assert_not_called()

    def test_provider_diagnostics_hide_details(self):
        cert = ssl.SSLCertVerificationError()
        cert.verify_code = 10
        for exc,code in [(cert,'tls_expired'),(ssl.SSLCertVerificationError(),'tls_verify'),
                         (socket.gaierror('secret'),'dns'),(TimeoutError('secret'),'timeout'),
                         (ConnectionResetError('secret'),'network'),(ValueError('secret'),'invalid_response')]:
            result=network.failure(URLError(exc) if isinstance(exc,OSError) else exc)
            self.assertEqual(result.code,code)
            self.assertNotIn('secret',str(result))
        for status in (401,403,429,502):
            problem = network.failure(HTTPError('https://private.invalid',status,'secret',{},None))
            self.assertEqual(problem.code,'http_'+str(status))
            self.assertNotIn('secret',str(problem))

    def test_windows_context_only_removes_expired_records(self):
        ctx = network._windows_context()
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode,ssl.CERT_REQUIRED)
        default = Mock()
        default.get_ca_certs.side_effect = [[{'notAfter':'Jan  1 01:00:00 2020 GMT'},
                                             {'notAfter':'Jan  1 01:00:00 2099 GMT'}],[b'expired',b'current']]
        with patch.dict(os.environ,SSL_CERT_FILE='',SSL_CERT_DIR=''),patch.object(network.os,'name','nt'), \
             patch.object(ssl,'create_default_context',side_effect=[default,ctx]) as create:
            self.assertIs(network._windows_context(),ctx)
            self.assertEqual(create.call_args.kwargs['cadata'],ssl.DER_cert_to_PEM_cert(b'current'))
        with patch.dict(os.environ,SSL_CERT_FILE='custom'),patch.object(ssl,'create_default_context',return_value=ctx) as create:
            self.assertIs(network._windows_context(),ctx)
            create.assert_called_once_with()
