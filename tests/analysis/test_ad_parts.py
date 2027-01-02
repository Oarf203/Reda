"""Offline AD regression: real dispatch/guards, disposable projects, fake library and clock."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.contracts import ExecutionContext
from reda.model import dispatch, receipts
from reda.model.pages import Pages, LIMIT, InvalidArguments
from reda.pipeline import stages
from reda.references import hub
from reda.schematic import native


class Parts(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = home/'projects'/'trial'
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(home/'config'),
                          REDA_PROJECTS=str(self.root.parent),REDA_EDA_SMOKE='0',REDA_REFERENCE_ROOTS=''))
        self.enterContext(patch('socket.socket',side_effect=AssertionError('offline')))
        self.enterContext(patch('reda.model.providers.ask',side_effect=AssertionError('no model')))
        self.driver = self.enterContext(patch.object(native.driver,'call',side_effect=self.fake))
        stages.init(self.root)
        self.enterContext(security.session(self.root,'P3'))
        self.calls = []
        self.clock = 0
        self.enterContext(patch.object(native,'monotonic',side_effect=lambda:self.clock))
        self.answer = lambda term:self.device(term)
        self.pages = Pages()

    def device(self, code, mpn='SYN100QDR', extra=0):
        return dict(devices={code:dict(code=code,mpn=mpn,package='SYN4',pins={'1':'IN'},
                                       description='x'*extra)},board=True)

    def fake(self, action, *args, timeout=45):
        if action=='open':
            return dict(sessionId='owned',path=str(args[-1]))
        if action=='session':
            self.assertEqual(args,('close','--session','owned','--destroy'))
            return {}
        self.assertEqual(action,'invoke')
        data = json.loads(args[args.index('--args')+1])
        if data['action']=='ready':
            return dict(ready=True,board=True)
        self.calls.append(data)
        return self.answer(data['query'])

    def batch(self,*terms):
        run = ExecutionContext(self.root,'P3',False,time.monotonic()+120)
        return dispatch.execute(run,'find_devices',dict(queries=json.dumps(terms,ensure_ascii=False)),'full',
               allowed=['find_devices','query_detail'],spec={},snapshot=None,pages=self.pages,
               directory=None,wake=None,budget=None,context={})

    def resume(self):
        frame = json.dumps(self.pages.checkpoint(),ensure_ascii=False)
        self.assertLessEqual(len(frame.encode()),1024**2)
        self.pages = Pages(json.loads(frame))

    def test_only_missing_terms_cross_the_guard_after_approval(self):
        first = self.batch('c11',' C11 ','C12')
        self.assertEqual(first['unique'],2)
        self.resume()
        with patch.object(security,'authorize',wraps=security.authorize) as auth:
            mixed = self.batch('C12','c13','C12')
            approved = [c.args[4] for c in auth.call_args_list if c.args[2]=='copy']
            self.assertEqual(approved,[dict(queries='["C13"]')])
        self.assertEqual((mixed['reused'],mixed['requested'],mixed['unique']),(1,3,2))
        self.assertEqual(mixed['results'][0]['from_query_id'],first['query_id'])
        self.assertFalse(mixed['authorized'])
        self.resume()
        self.driver.reset_mock()
        cached = self.batch('c13','C11')
        self.assertEqual(cached['reused'],2)
        self.assertEqual([r['query'] for r in cached['results']],['C13','C11'])
        self.driver.assert_not_called()
        self.assertEqual(self.batch('C13','../private')['code'],'invalid_arguments')
        self.driver.assert_not_called()
        self.pages = Pages()
        with self.assertRaises(InvalidArguments):
            self.pages.detail(first['query_id'])
        self.batch('C11')
        self.assertEqual([c['query'] for c in self.calls],['C11','C12','C13','C11'])

    def test_rejected_missing_term_never_submits_or_discards_previous_hit(self):
        first = self.batch('C1')
        self.resume()
        self.driver.reset_mock()
        original = security.authorize
        def ask(*args,**kwargs):
            if args[2]=='copy':
                self.assertEqual(json.loads(args[4]['queries']),['C2'])
                raise security.ApprovalRequired('fixture',approval_id='pending')
            return original(*args,**kwargs)
        with patch.object(security,'authorize',side_effect=ask):
            paused = self.batch('C1','C2')
        self.assertEqual(paused.approval_id,'pending')
        self.driver.assert_not_called()
        self.resume()
        self.assertIn('SYN100QDR',self.pages.detail(first['query_id'],'C1')['excerpt'])
        self.assertEqual(self.batch('C1','C2')['reused'],1)
        self.assertEqual([c['query'] for c in self.calls],['C1','C2'])

    def test_killed_process_stops_then_explicit_request_only_fills_gaps(self):
        def slow(term):
            if term=='C2':
                raise ValueError('private log') from subprocess.TimeoutExpired('invoke',2)
            return self.device(term)
        self.answer = slow
        partial = self.batch('C1','C2','C3')
        self.assertEqual(partial['stop_reason'],'process_timeout')
        self.assertEqual(partial['pending_queries'],['C2','C3'])
        self.assertEqual([r['status'] for r in partial['results']],['ok','timeout','skipped'])
        self.assertNotIn('private',str(partial))
        self.assertEqual(len(self.calls),2)
        self.resume()
        self.answer = self.device
        recovered = self.batch('C3','C2','C1')
        self.assertEqual([c['query'] for c in self.calls],['C1','C2','C3','C2'])
        self.assertFalse(recovered['timed_out'] or recovered['partial'])

    def test_single_term_cannot_bypass_batch_public_word_filter(self):
        for value in ('../private','secret','https://example.invalid','project.eprj3'):
            with self.assertRaises(ValueError):
                native.lookup(value)
        self.driver.assert_not_called()

    def test_clock_expired_differs_from_killed_and_keeps_successes(self):
        def slow(term):
            self.clock += 3
            return self.device(term)
        self.answer = slow
        partial = native.find_devices(['C1','C2','C3'],timeout_s=5)
        self.assertEqual(partial['stop_reason'],'batch_deadline')
        self.assertEqual(partial['pending_queries'],['C2','C3'])
        self.assertEqual(list(partial['devices']),['C1'])

    def test_same_code_changed_across_batches_is_quarantined(self):
        self.batch('C1')
        self.answer = lambda term:self.device('C1','SYN100-OTHER')
        conflict = self.batch('C1','SYN100')
        self.assertEqual(conflict['conflicts'],['C1'])
        self.assertFalse(conflict['devices'])
        self.assertTrue(all(r['status']=='conflict' for r in conflict['results']))
        self.assertEqual(self.batch('C1')['conflicts'],['C1'])
        self.assertEqual(len(self.calls),3)

    def test_nine_slow_keywords_keep_partial_candidates_through_compaction(self):
        def slow(term):
            share = self.calls[-1]['lookupBudgetMs']
            self.clock += share/1000+0.3
            return dict(self.device('C'+term[1:],extra=2500),limited=True)
        self.answer = slow
        data = self.batch(*['M'+str(i) for i in range(9)])
        self.assertEqual(len(self.calls),9)
        self.assertLess(self.clock,90)
        self.assertEqual(data['counts'],dict(limited=9))
        self.assertTrue(data['partial'])
        self.assertFalse(data['timed_out'])
        self.assertLessEqual(len(json.dumps(data,ensure_ascii=False)),LIMIT)
        self.assertEqual(data['results'][0]['mpn'],'SYN100QDR')
        brief = receipts._brief(dict(tool='find_devices',result=data))
        self.assertLessEqual(len(json.dumps(brief,ensure_ascii=False)),700)
        self.assertEqual(brief['results'][0]['codes'],['C0'])
        self.assertEqual(brief['counts'],dict(limited=9))
        self.resume()
        self.assertIn('SYN100QDR',self.pages.detail(brief['query_id'],'C8')['excerpt'])
        self.driver.reset_mock()
        self.assertEqual(self.batch('C8')['reused'],1)
        self.driver.assert_not_called()

    def test_max_batch_keeps_status_counts_and_omission_explicit(self):
        self.answer = lambda term:self.device('C'+term[:2],extra=1000)
        terms = [f'{n:02} '+'测'*77 for n in range(32)]
        data = self.batch(*terms)
        brief = receipts._brief(dict(tool='find_devices',result=data))
        for item,limit in ((data,LIMIT),(brief,700)):
            self.assertLessEqual(len(json.dumps(item,ensure_ascii=False)),limit)
            self.assertEqual(len(item['results'])+item['omitted'],32)
            self.assertEqual(item['counts'],dict(ok=32))
        self.assertIn('SYN100QDR',self.pages.detail(data['query_id'],'C31')['excerpt'])

    @unittest.skipUnless(shutil.which('node'),'Node required to run installed adapter offline')
    def test_installed_adapter_yields_before_next_candidate_not_mid_read(self):
        adapter = Path(native.__file__).with_name('native.js').read_text(encoding='utf8')
        setup = """
        let now=0,calls=[];
        const Date={now:()=>now};
        const __CLI__={args:{action:'lookup',query:'SYN',page:'p',pcb:'b',lookupBudgetMs:700}};
        const eda={
          dmt_Project:{getCurrentProjectInfo:async()=>({uuid:'s'})},
          dmt_Schematic:{getAllSchematicsInfo:async()=>[{page:[{uuid:'p'}],parentProjectUuid:'s'}]},
          dmt_Pcb:{getAllPcbsInfo:async()=>[{uuid:'b'}]},
          lib_Device:{search:async()=>['C1','C2'].map(c=>({otherProperty:{'Supplier Part':c}})),
            getByLcscIds:async c=>{calls.push(c);return {symbolUuid:'s',otherProperty:{'Supplier Part':c}}}},
          lib_Symbol:{getGeometry:async()=>{now+=800;return {pins:[{pinNumber:1}]}}}
        };
        (async()=>{
        """
        program = setup+adapter+'\n})().then(result=>console.log(JSON.stringify({result,calls})));'
        output = subprocess.run([shutil.which('node'),'-'],input=program,capture_output=True,
                                encoding='utf8',cwd=self.root,timeout=10,check=True)
        data = json.loads(output.stdout)
        self.assertEqual(data['calls'],['C1'])
        self.assertTrue(data['result']['limited'] and data['result']['board'])
        self.assertIn('C1',data['result']['devices'])

    @unittest.skipUnless(shutil.which('node'),'Node required to run installed adapter offline')
    def test_source_placement_repairs_matching_value_formulas_only(self):
        adapter = Path(native.__file__).with_name('native.js').read_text(encoding='utf8')
        setup = """
        const rows=['C1','C2','C3','C4'],updates=[];
        let persists=0;
        const __CLI__={args:{action:'place',page:'p',parts:rows.map(r=>[r,r,0,0,r])}};
        const props=c=>({'Supplier Part':c,'Manufacturer Part':'CC',Name:'={Value}',Value:'100nF'});
        const ok=value=>({ok:true,value});
        const eda={
          dmt_Project:{getCurrentProjectInfo:async()=>({uuid:'s'})},
          dmt_Schematic:{getAllSchematicsInfo:async()=>[{page:[{uuid:'p'}],parentProjectUuid:'s'}]},
          lib_Device:{getByLcscIds:async c=>({uuid:c,otherProperty:props(c)})},
          sch_SourceDocument:{waitForPersistReady:async()=>{persists++;return ok({})}},
          sch_SourcePrimitiveComponent:{
            add:async r=>ok({primitiveId:r.designator}),
            get:async({designator:c})=>ok({primitiveId:c,properties:{
              ...props(c),Name:c==='C2'?'custom':'CC',Value:c==='C3'?'1nF':'100nF',
              'Supplier Part':c==='C4'?'C999':c,Symbol:'reserved','Unique ID':'uuid',Tolerance:'10%'}}),
            update:async args=>{updates.push(args);return ok({})}},
          sch_SourcePin:{getGeometry:async()=>ok([])}
        };
        (async()=>{
        """
        program = setup+adapter+'\n})().then(()=>console.log(JSON.stringify({updates,persists})));'
        out = subprocess.run([shutil.which('node'),'-'],input=program,capture_output=True,encoding='utf8',
                             cwd=self.root,timeout=10,check=True)
        response = json.loads(out.stdout)
        self.assertEqual(response['persists'],2)
        update, = response['updates']
        self.assertEqual(update['primitiveId'],'C1')
        self.assertEqual(update['properties'],{'Name':'={Value}','Value':'100nF','Tolerance':'10%',
                                               'Supplier Part':'C1','Manufacturer Part':'CC'})

    def test_oversize_result_keeps_index_not_fake_geometry(self):
        self.answer = lambda term:self.device(term,extra=2**20)
        data = self.batch('C1')
        self.assertTrue(data['detail_limited'] and data['partial'])
        self.resume()
        short = json.loads(self.pages.detail(data['query_id'],'C1')['excerpt'])
        self.assertNotIn('pins',short)
        self.assertEqual(short['mpn'],'SYN100QDR')
        self.assertFalse(self.pages.device_history())

    def test_external_failure_is_not_empty_result_or_implicit_fallback(self):
        def unavailable(project,actor,term,warnings):
            self.assertEqual(term,'NTC')
            warnings.append('GitHub · HTTP 403 private-detail')
            return []
        def search(**options):
            return hub.engineering_search(self.root,'P3','private-local',kind='part',**options)
        with patch.object(hub.service,'github_candidates',side_effect=unavailable) as remote, \
             patch.object(hub.research,'search',side_effect=AssertionError('fallback')):
            self.assertEqual(search()['external_status'],'not_requested')
            remote.assert_not_called()
            result = search(external='github',public_query='NTC')
            self.assertEqual(remote.call_count,1)
            self.assertEqual(result['external_status'],'unavailable')
            self.assertIn('403',str(result['warnings']))
            self.assertNotIn('private-detail',str(result))
            remote.side_effect = None
            remote.return_value = []
            self.assertEqual(search(external='github',public_query='NTC')['external_status'],'no_match')
            remote.side_effect = security.ApprovalRequired('pending')
            with self.assertRaises(security.ApprovalRequired):
                search(external='github',public_query='NTC')
