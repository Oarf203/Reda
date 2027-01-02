"""Local cloud approvals with an in-memory Git tree. No external HTTP or provider."""
import hashlib
import json
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.contracts import ExecutionContext
from reda.core.digest import file_sha
from reda.core.jsonio import store
from reda.engine.dashboard import dashboard
from reda.model import dispatch, stage_tools
from reda.model.pages import Pages
from reda.ops import module_references
from reda.references import catalog, module_input, sources
from tests.eda import test_synthesis as fixture


class ReferenceModules(unittest.TestCase):
    call = fixture.Synthesis.call
    register = fixture.Synthesis.register

    def setUp(self):
        fixture.Synthesis.setUp(self)
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline only')))
        self.enterContext(patch.object(catalog,'roots',side_effect=lambda project:[('project',self.p)]))
        self.license = 'MIT'
        self.net = dict(components={'timer':dict(
            props={'Designator':'U1','Manufacturer Part':'TLC555CDR','FootprintName':'SOIC8'},
            pinInfoMap={'8':dict(net='BAT',name='VCC'),'1':dict(net='GND',name='GND')})})
        self.data = json.dumps(self.net).encode()
        self.blob = hashlib.sha1(f'blob {len(self.data)}\0'.encode()+self.data).hexdigest()
        self.http = self.enterContext(patch.object(sources,'request',side_effect=self.request))
        self.ports = {n:dict(direction='in',type=t,voltage=v,ma=25)
                      for n,t,v in [('BAT','power',[3,4]),('GND','ground',[0,0])]}
        self.safety = dict(status='pass',source='fixture only',result='offline review',date='2027-01-02')

    def request(self,url,raw=False):
        if '/search/repositories?' in url:
            return json.dumps(dict(items=[dict(full_name='fixture/sparkunit',default_branch='main',
                                                license=dict(spdx_id=self.license))])).encode()
        if '/git/trees/' in url:
            entries = [dict(path=name,type='blob',mode='100644',sha=self.blob,size=len(self.data))
                       for name in ('board.enet.json','board.topology.json','reference.json','run.py')]
            return json.dumps(dict(sha='a'*40,tree=entries)).encode()
        if url.endswith('/git/blobs/'+self.blob) and raw:
            return self.data
        raise AssertionError(url)

    def ui(self,action,**args):
        return dashboard(action,'demo','project',json.dumps(args))

    def approved(self,action,**args):
        with self.assertRaises(security.ApprovalRequired) as pending:
            self.ui(action,**args)
        self.ui('security_decide',id=pending.exception.approval_id,choice='once')
        return self.ui(action,**args)

    def remote(self,query='sparkunit'):
        search = self.approved('reference_search',query=query,github='sparkunit')
        self.cid = next(c['id'] for c in search['candidates'] if c['source']=='github')
        result = self.approved('reference_fetch',id=self.cid)
        self.assertEqual([f['path'] for f in result['files']],['board.enet.json'])
        self.ui('reference_analyze',id=self.cid)
        result = self.ui('reference_compare',search=search['search'])
        self.assertEqual(self.http.call_count,3)
        self.http.side_effect = AssertionError('must not refetch when reviewing a cached reference')
        self.args = dict(id=self.cid,comparison=result['comparison'],file='board.enet.json',name='blink block')
        return self.ui('module_reference_preview',**self.args)

    def stage(self):
        view = self.remote()
        self.assertEqual(view['level'],'L1')
        self.assertEqual(view['origin']['revision'],'a'*40)
        self.assertEqual(view['refs'],['U1'])
        self.assertIn('缺少安全检查通过记录',view['gates'])
        self.assertTrue(view['can_stage'])
        data = self.ui('module_reference_stage',preview_id=view['preview_id'],**self.args)
        self.review = dict(draft_id=data['draft_id'],ports=self.ports)
        return view

    def supplement(self, view, **changes):
        review = dict(schema='reda.reference-review.v1',reference=view['binding'],reviewer='test',
                      safety=self.safety,profile=dict(rails_v={'BAT':[3.3,3.3]},source='fixture supply'))
        review.update(changes)
        self.review['review'] = 'checks/reference.json'
        store(self.p/self.review['review'],review)

    def evidence(self):
        result = self.ui('module_review',**self.review)
        info = dict(status='PASS',snapshot=result['snapshot'],ports=self.ports,refs=['U1'],
                    test='synthetic interface',result='not a hardware measurement')
        path = self.p/'checks/port-test.json'
        store(path,info)
        self.review['records'] = [dict(status='PASS',snapshot=result['snapshot'],
                                       evidence='checks/port-test.json',sha256=file_sha(path))]
        return self.ui('module_review',**self.review)

    def promote(self,result,confirmed=True):
        return self.ui('module_promote',**self.review,review_id=result['review_id'],license_confirmed=confirmed)

    def test_remote_draft_cannot_compose_or_replace_missing_proof(self):
        self.stage()
        item, = self.ui('module_drafts')
        self.assertEqual(item['draft_id'],self.review['draft_id'])
        self.assertFalse(item['authorized'])
        self.assertFalse(self.call('search_modules',query='blink'))
        self.assertEqual(self.call('synthesis_plan',slots=dict(P='supplyB',T='blink'))['missing'],['T'])
        result = self.evidence()
        self.assertFalse(result['eligible'])
        with self.assertRaises(ValueError):
            self.promote(result)
        self.assertFalse(self.call('search_modules',query='blink'))
        self.assertFalse(list((self.p/'candidates').glob('design-*')))

    def test_p1_gap_search_and_candidate_review_use_one_search_receipt(self):
        self.register('sparkunit-local',5)
        allowed = stage_tools.catalog('P1',self.p)['tools']
        pages = Pages()
        def invoke(tool, **args):
            return dispatch.execute(ExecutionContext(self.p,'P1',False,None),tool,args,'full',
                   allowed=allowed,spec={},snapshot=None,pages=pages,directory=None,wake=None,budget=None,context={})
        def approve(result):
            self.assertEqual(result['code'],'approval_required',result)
            dashboard('security_decide','demo','P1',json.dumps(dict(id=result.approval_id,choice='once')))
        with security.session(self.p,'P1'):
            preview = invoke('module_preview',query='sparkunit,sensor')
            self.assertEqual(preview['status'],'FAIL',preview)
            args = dict(preview['gaps'][0]['search'],external='github',public_query='public regulator')
            approve(invoke('engineering_search',**args))
            self.http.assert_not_called()
            result = invoke('engineering_search',**args)
            self.assertEqual(result['reason'],'module_gap',result)
            self.assertEqual(self.http.call_count,2)
            self.assertNotIn('sensor',str(self.http.call_args_list))
            self.assertNotIn('sparkunit-local',str(self.http.call_args_list))
            self.assertIn('search',result)
            cid, = result['candidate_ids']
            approve(invoke('reference_fetch',id=cid))
            self.assertEqual(self.http.call_count,2)
            files = invoke('reference_fetch',id=cid)
            self.assertEqual(files['id'],cid,files)
            self.assertEqual(self.http.call_count,3)
            report = invoke('reference_analyze',id=cid)
            self.assertEqual(report['boards'][0]['file'],'board.enet.json')
            comparison = invoke('reference_compare',search=result['search'])
            self.assertEqual(comparison['rows'][0]['id'],cid)
            self.assertNotIn('module_promote',allowed)
        args = dict(comparison=comparison['comparison'],id=cid,file='board.enet.json',name='external part')
        view = self.ui('module_reference_preview',**args)
        self.assertTrue(view['can_stage'])
        self.ui('module_reference_stage',preview_id=view['preview_id'],**args)
        self.assertEqual(len(self.ui('module_drafts')),1)
        self.assertFalse(self.call('search_modules',query='external part'))
        self.assertEqual(self.http.call_count,3)

    def test_desktop_inline_github_and_download_approvals_are_separate(self):
        args = dict(query='private-slot',github='public regulator',inline_approval=True)
        request = self.ui('reference_search',**args)
        self.assertEqual(request['external_status'],'pending')
        self.assertNotIn('private-slot',str(request))
        self.assertIn('public regulator',request['approval']['resource'])
        self.http.assert_not_called()
        self.ui('security_decide',id=request['approval']['id'],choice='once')
        changed = self.ui('reference_search',**dict(args,github='changed term'))
        self.assertNotEqual(changed['approval']['id'],request['approval']['id'])
        self.http.assert_not_called()
        result = self.ui('reference_search',**args)
        cid = next(c['id'] for c in result['candidates'] if c['source']=='github')
        self.assertEqual(self.http.call_count,2)
        self.assertNotIn('private-slot',str(self.http.call_args_list))
        download = self.ui('reference_fetch',id=cid,inline_approval=True)
        self.assertIn(cid,download['approval']['resource'])
        self.assertEqual(self.http.call_count,2)
        self.ui('security_decide',id=download['approval']['id'],choice='once')
        cached = self.ui('reference_fetch',id=cid,inline_approval=True)
        self.assertEqual(cached['id'],cid)
        self.assertEqual(self.http.call_count,3)
        with security.session(self.p,'P1'),self.assertRaises(security.AccessDenied):
            self.ui('reference_search',**args)

    def test_review_promote_revalidate_supply_and_provenance(self):
        view = self.stage()
        self.supplement(view)
        self.assertFalse(self.ui('module_review',**self.review)['eligible'])
        result = self.evidence()
        self.assertTrue(result['eligible'],result)
        self.assertEqual(result['status'],'PASS')
        with self.assertRaises(ValueError):
            self.promote(result,False)
        item = self.promote(result)
        self.assertEqual(item,self.promote(result))
        self.assertEqual(item['level'],'L2')
        self.assertEqual(len(self.call('search_modules',query='blink')),1)
        self.assertEqual(self.ui('module_drafts'),[])
        params = dict(slots=dict(P=[self.good],T=[item['id']]))
        plan = self.call('synthesis_plan',**params)
        self.assertEqual(plan['status'],'PASS',plan['attempts'])
        origin = plan['candidate']['sources']['T']['origin']
        self.assertEqual((origin['id'],origin['license'],origin['file']),(self.cid,'MIT','board.enet.json'))
        self.assertEqual(origin['review_sha256'],file_sha(self.p/self.review['review']))
        receipt = self.call('synthesis_publish',plan_id=plan['plan_id'],**params)
        self.assertFalse(receipt['authorized'])
        store(self.p/self.review['review'],{})
        self.assertIsNone(self.call('synthesis_plan',**params)['candidate'])
        self.assertEqual(self.ui('module_inspect',key=item['id'])['status'],'BLOCKED')

    def test_bad_rails_or_mismatched_review_never_clear_conflicts(self):
        view = self.stage()
        self.supplement(view,reference=dict(view['binding'],revision='b'*40))
        with self.assertRaisesRegex(ValueError,'绑定'):
            self.ui('module_review',**self.review)
        self.supplement(view,profile=dict(rails_v={'BAT':[1,1]},source='bad fixture'))
        result = self.evidence()
        self.assertFalse(result['eligible'])
        self.assertTrue(result['conflicts'])
        with self.assertRaises(ValueError):
            self.promote(result)
        self.supplement(view)
        self.assertFalse(self.ui('module_review',**self.review)['eligible'])  # stale report

    def test_license_is_independent_of_electrical_review(self):
        self.license = 'unknown'
        view = self.remote()
        self.assertFalse(view['can_stage'])
        self.assertEqual(view['level'],'L0')
        with self.assertRaises(ValueError):
            self.ui('module_reference_stage',preview_id=view['preview_id'],**self.args)
        with self.assertRaises(ValueError):
            self.ui('module_reference_preview',license='owned',**self.args)
        self.assertEqual(self.ui('module_drafts'),[])

    def test_recheck_keeps_immutable_versions_separate(self):
        view = self.stage()
        self.supplement(view)
        original = self.promote(self.evidence())
        self.assertEqual(self.ui('module_drafts'),[])
        reviewed, = self.ui('module_drafts',registered=True)
        self.assertEqual(reviewed['registered']['id'],original['id'])
        self.assertEqual(reviewed['registered']['ports'],self.ports)
        self.supplement(view,reviewer='second reviewer')
        latest = self.evidence()
        updated = self.promote(latest)
        self.assertNotEqual(original['id'],updated['id'])
        self.assertEqual(updated,self.promote(latest))
        self.assertEqual(self.ui('module_drafts',registered=True)[0]['registered']['id'],updated['id'])
        self.assertEqual(self.ui('module_inspect',key=original['id'])['status'],'BLOCKED')
        self.assertEqual(self.ui('module_inspect',key=updated['id'])['status'],'PASS')
        self.assertEqual(len(self.call('search_modules',query='blink')),2)

    def test_review_drift_during_registration_rolls_back(self):
        view = self.stage()
        self.supplement(view)
        result = self.evidence()
        original = module_references._insert
        def change(db,kind,key,data):
            original(db,kind,key,data)
            if kind=='module':
                self.supplement(view,reviewer='changed')
        with patch.object(module_references,'_insert',side_effect=change), self.assertRaises(ValueError):
            self.promote(result)
        self.assertEqual(len(self.ui('module_drafts')),1)
        self.assertEqual(self.call('search_modules',query='blink'),[])

    def test_supply_supplement_keeps_prior_attribution(self):
        idx = catalog.Index(self.p)
        entries = {name:{'sha256':idx.put(data)} for name,data in (
            ('board.enet.json',self.data),('board.topology.json',b'{"source":"previous evidence"}'))}
        def inspect(root,name):
            profile = json.loads((root/'evidence/board.topology.json').read_bytes())
            self.assertIn('previous evidence',profile['source'])
            self.assertIn('new source',profile['source'])
        with patch.object(module_input,'read',side_effect=inspect):
            module_input._model(idx,entries,'board.enet.json',dict(rails_v={'BAT':[3.3,3.3]},source='new source'))
        entries['board.topology.json']['sha256'] = idx.put(b'{"rails_v":{"BAT":[3,4]},"source":"original"}')
        with self.assertRaisesRegex(ValueError,'不能覆盖'):
            module_input._model(idx,entries,'board.enet.json',dict(rails_v={'BAT':[3.3,3.3]},source='new source'))

    def test_invalid_file_spec_analysis_and_cache_drift(self):
        view = self.remote()
        for filename in ('../board.enet.json','other.enet.json'):
            with self.assertRaises(ValueError):
                self.ui('module_reference_preview',**dict(self.args,file=filename))
        with self.assertRaises(ValueError):
            self.ui('module_reference_stage',preview_id=view['preview_id'],**dict(self.args,name='other'))
        (self.p/'spec.md').write_text('changed')
        with self.assertRaisesRegex(ValueError,'规格'):
            self.ui('module_reference_stage',preview_id=view['preview_id'],**self.args)
        (self.p/'spec.md').unlink()
        index = catalog.Index(self.p)
        report = index.get('analysis',self.cid)
        index.save('analysis',self.cid,dict(report,warnings=['different']))
        with self.assertRaisesRegex(ValueError,'分析'):
            self.ui('module_reference_preview',**self.args)
        index.save('analysis',self.cid,report)
        (index.root/view['binding']['sha256']).write_bytes(b'corrupted')
        with self.assertRaises(ValueError):
            self.ui('module_reference_preview',**self.args)
        self.assertEqual(self.ui('module_drafts'),[])
