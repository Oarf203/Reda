"""AC adapters, exact approval continuations and receipts. Disposable projects only."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import activation, assertions, jobs, orchestrator, providers, streaming
from reda.pipeline import shared


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = home/'projects'/'trial'
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(home/'config'),
            REDA_PROJECTS=str(home/'projects'),REDA_STREAM_SCOPE='P0',REDA_TOOL_PROGRESS='',
            REDA_REFERENCE_ROOTS='',REDA_FIXTURE='fixture-not-a-key'))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline')))
        dashboard('create','trial')
        self.config = dict(active='mock',profiles={'mock':dict(model='sample')})
        self.settings = self.enterContext(patch.object(providers,'settings',return_value=self.config))

    def call(self,action,stage='P0',**args):
        return dashboard(action,'trial',stage,json.dumps(args))

    def reply(self,text):
        return dict(answer=text,provider='mock',model='sample')

    def model(self,*answers):
        return patch.object(providers,'ask',side_effect=[self.reply(s) for s in answers])

    def approval(self,stage='P0',choice='once'):
        row, = [a for a in self.call('security_view',stage)['approvals'] if a.get('resumable')]
        self.assertEqual(row['agent'],stage)
        self.call('security_decide',stage,id=row['id'],choice=choice)
        return row['id']

    def publish(self,key='REQ'):
        return json.dumps(dict(tool='publish_record',args=dict(key=key,value='四线风扇',evidence='用户输入')))

    def pause(self):
        with self.model(self.publish()):
            result = self.call('ask',question='保存项目需求')
        self.assertTrue(result.get('resumable'),result)
        self.assertEqual(result['reason'],'approval_required')
        self.assertFalse((self.project/'spec.md').exists())

    def test_exact_resume_and_duplicate_block(self):
        self.pause()
        ident = self.approval()
        with self.assertRaises(ValueError):
            dashboard('continue_run','trial','P1',ident)
        with self.model('已保存 REQ 到 spec.md') as ask:
            result = dashboard('continue_run','trial','P0',ident)
            self.assertEqual(ask.call_count,1)
            self.assertIn('保存',result['observed'])
            self.assertNotIn('reason',result)
            self.assertEqual(result['steps'][0]['result']['key'],'REQ')
            with self.assertRaises(ValueError):
                dashboard('continue_run','trial','P0',ident)
        self.assertEqual(len(self.call('thread')['turns']),2)
        item, = self.call('view')['deliverables']
        self.assertEqual((item['path'],item['status']),('spec.md','draft'))
        self.assertEqual(shared.operate(self.project,'P3')['facts'][0]['value'],'四线风扇')
        self.assertFalse((self.project/'reviews/P0.json').exists())

    def test_creation_grants_are_explicit_and_scoped(self):
        data = dict(scheme='default',security=dict(mode='standard',drafts=True))
        created = dashboard('create','other','',json.dumps(data))
        self.assertGreater(created['security']['grants'],0)
        with self.model(self.publish(),'已保存'):
            result = dashboard('ask','other','P0','{"question":"保存"}')
        self.assertIn('保存',result['observed'])
        self.pause()
        with self.assertRaises(ValueError):
            dashboard('create','third','',json.dumps(dict(data,security=dict(mode='standard',drafts='yes'))))
        self.assertFalse((self.project.parent/'third').exists())

    def test_changed_inputs_and_stopped_requests_do_not_replay(self):
        self.pause()
        ident = self.approval()
        (self.project/'spec.md').write_bytes(b'manual')
        with self.assertRaisesRegex(ValueError,'变化'):
            dashboard('continue_run','trial','P0',ident)
        self.call('security_stop')
        self.call('security_resume')
        with self.assertRaises(ValueError):
            dashboard('continue_run','trial','P0',ident)
        self.assertEqual((self.project/'spec.md').read_bytes(),b'manual')

    def test_rejected_never_resumes(self):
        self.pause()
        ident = self.approval(choice='rejected')
        with self.assertRaises(ValueError):
            dashboard('continue_run','trial','P0',ident)

    def test_ready_step_only_with_approved_child_identity(self):
        delegate = json.dumps(dict(tool='delegate',args=dict(stage='P2',task='保存需求')))
        with self.model(delegate,self.publish()):
            result=self.call('ask','project',question='建立需求')
        self.assertEqual(result['reason'],'approval_required')
        ident = self.approval()
        with self.model('已保存'):
            result=dashboard('continue_run','trial','P0',ident)
        self.assertEqual(result['observed'],['保存'])
        parent=self.call('thread','project')
        self.assertEqual(len(parent['turns']),1)
        child,=parent['receipts']
        self.assertTrue(child['resumed'])
        self.assertEqual(json.loads(child['result'])['steps'][0]['tool'],'publish_record')

    def test_worker_approval_follows_parent_handoff_without_reposting(self):
        delegate = json.dumps(dict(tool='delegate',args=dict(stage='P2',task='保存需求')))
        with self.model(delegate,self.publish()):
            self.call('ask','project',question='建立需求')
        last=self.call('thread','project')['turns'][-1]['id']
        self.call('handoff','project',number=1,last=last,next='等候需求回执')
        with self.model('已保存') as model:
            dashboard('continue_run','trial','P0',self.approval())
            self.assertEqual(model.call_count,1)
        parent=self.call('thread','project')
        self.assertFalse(parent['turns'])
        receipt,=parent['receipts']
        self.assertEqual(receipt['origin'],1)
        self.assertEqual(json.loads(receipt['result'])['answer'],'已保存')

    def test_streamed_cloud_once_and_second_pause_do_not_replay_first_write(self):
        self.config['profiles']['mock'].update(base_url='https://example.invalid/v1',key_env='REDA_FIXTURE',
                                               stream=True,tool_mode='text')
        with patch('reda.model.providers.request.build_opener') as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.headers = {}
            def answer(text):
                return json.dumps(dict(choices=[dict(message=dict(content=text))])).encode()
            response.read.side_effect=[answer(self.publish()),answer('已保存 REQ')]
            initial=self.call('ask',question='保存')
            self.assertTrue(initial['resumable'])
            opener.assert_not_called()
            with patch.dict(os.environ,REDA_STREAM_SCOPE=''):
                result=dashboard('continue_run','trial','P0',self.approval())
                self.assertEqual(opener.call_count,1)
                self.assertEqual(result['reason'],'approval_required')
                result=dashboard('continue_run','trial','P0',self.approval())
                self.assertEqual(result['reason'],'approval_required')
                self.assertTrue((self.project/'spec.md').exists())
                final=dashboard('continue_run','trial','P0',self.approval())
                self.assertEqual(final['observed'],['保存'])
                self.assertEqual(opener.call_count,2)
                self.assertEqual(len(final['steps']),1)

    def test_background_once_reuses_exact_input(self):
        self.config['profiles']['mock'].update(base_url='https://example.invalid/v1',key_env='REDA_FIXTURE')
        with patch.object(jobs.subprocess,'Popen'),patch('reda.model.providers.request.build_opener') as opener:
            job=jobs.enqueue(self.project,'P1','寻找参考')
            jobs.run(self.project,job['id'])
            opener.assert_not_called()
            retry=dashboard('continue_run','trial','P1',self.approval('P1'))
            response=opener.return_value.open.return_value.__enter__.return_value
            response.headers={}
            response.read.return_value=b'{"choices":[{"message":{"content":"analysis"}}]}'
            jobs.run(self.project,retry['id'])
            row=self.call('jobs')[0]
            self.assertEqual(row['state'],'done',row)
            self.assertEqual(opener.call_count,1)

    def test_protocol_mismatch_and_missing_receipts(self):
        xml = '<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="publish_record">'
        with patch('sys.stdout',new_callable=io.StringIO) as out:
            emit=streaming._emitter('P0')
            for part in ('<','｜｜DSML｜｜',' calls>',xml):
                emit(part)
            self.assertEqual(out.getvalue(),'')
        for text in (xml,'工具：{"tool":"publish_record","args":{}}','{"tool":"x"}',
                     '已保存器件清单。','已读取 design.json','DRC 已通过'):
            with self.model(text):
                reply=self.call('ask',question='进度如何')
            self.assertEqual(reply['status'],'unverified')
            self.assertNotIn('DSML',reply['answer'])
            self.assertNotIn('steps',reply)
        with self.model('{"tool":"shared_status","args":{}}','已读取 design.json'):
            result=self.call('ask',question='读取设计')
        self.assertEqual(result['reason'],'missing_receipt')
        self.assertFalse(self.call('shared_status')['records'])

    def test_menu_turn_lifetime_and_release(self):
        views=[]
        def infer(ctx,guide):
            views.append(ctx['capabilities']['tools'])
            return self.reply('{"tool":"activate_tools","args":{"group":"simulation"}}'
                              if len(views)==1 else 'ok')
        for _ in range(2):
            orchestrator.respond(self.project,'project',{},infer,None,question='简单问题')
        self.assertEqual(['sim_plan' in view for view in views],[False,True,False])
        with self.assertRaises(ValueError):
            with activation.lease(self.project,'publish_record'):
                with activation.lease(self.project,'draw_draft'):
                    self.fail()
        with activation.lease(self.project,'draw_draft'):
            pass

    def test_typed_worker_receipts_and_unrelated_checks(self):
        self.call('security_policy',scope='project',mode='auto')
        delegate=json.dumps(dict(tool='delegate',args=dict(stage='P2',task='请记下需求')))
        with self.model(delegate,self.publish('P1-SPEC'),'已保存 P1-SPEC 到 spec.md','已保存 spec.md'):
            result=self.call('ask','project',question='记下需求')
        self.assertNotIn('reason',result)
        self.assertEqual(result['observed'],['保存','派工'])
        for text in ('已保存 arch.md','已读取 spec.md'):
            report=dict(answer=text)
            assertions.verify(report,result['steps'])
            self.assertEqual(report['reason'],'missing_receipt')
        checks=[dict(tool='check_drc',status='failed',result={}),
                dict(tool='check_netlist',status='passed',result={})]
        for text,ok in [('我建议保存结果。',True),('网表检查已通过',True),
                        ('DRC 已通过',False),('ERC 通过',False),('检查全部通过',False)]:
            report=dict(answer=text)
            assertions.verify(report,checks)
            self.assertEqual('reason' not in report,ok,text)

    def test_batch_lookup_detail_survives_one_approval_not_another_turn(self):
        batch=dict(requested=2,unique=2,partial=False,conflicts=[],timed_out=False,
                   results=[dict(query=c,status='ok',codes=[c]) for c in ('C1','C2')],
                   devices={'C1':dict(notes='大'*3000),'C2':dict(mpn='EX100',package='Q4')})
        lookup=json.dumps(dict(tool='find_devices',args=dict(queries='["C1","C2"]')))
        with patch('reda.schematic.native.find_devices',return_value=batch) as native:
            with self.model(lookup,self.publish()):
                first=self.call('ask','P1',question='按查询结果保存')
            self.assertTrue(first['resumable'])
            key=first['steps'][0]['result']['query_id']
            detail=json.dumps(dict(tool='query_detail',args=dict(query_id=key,code='C2')))
            with self.model(detail,'已保存'):
                result=dashboard('continue_run','trial','P1',self.approval('P1'))
            page=result['steps'][-1]['result']
            self.assertEqual(json.loads(page['excerpt']),batch['devices']['C2'])
            self.assertFalse(page['authorized'])
            with self.model(detail,'已过期'):
                expired=self.call('ask','P1',question='查旧器件')
            self.assertEqual(expired['steps'][0]['code'],'invalid_arguments')
            native.assert_called_once()

    def test_background_search_never_uses_external_fallback(self):
        def search(**options):
            return json.dumps(dict(tool='engineering_search',args=dict(params=json.dumps(
                dict(query='EX100',kind='part',**options)))))
        with patch.object(jobs.subprocess,'Popen'),patch('reda.references.external_search.lookup') as external:
            job=jobs.enqueue(self.project,'P1','本地资料查询')
            with self.model(search(),search(external='github',public_query='EX100'),'资料不足'):
                jobs.run(self.project,job['id'])
            row,=self.call('jobs')
            steps=json.loads(row['result'])['steps']
            self.assertIn('local',steps[0]['result'])
            self.assertEqual(steps[1]['code'],'access_denied')
            external.assert_not_called()

    def test_native_protocol_cannot_mix_embedded_instructions(self):
        def infer(ctx,guide):
            return dict(answer='<|DSML|invoke>',call=('shared_status',{}),
                        assistant={'tool_calls':[{'id':'one'}]})
        with patch('reda.model.stage_tools.execute') as tool:
            response=orchestrator.respond(self.project,'P0',{},infer,None,profile=dict(tool_mode='native'))
        self.assertEqual(response['reason'],'protocol_mismatch')
        tool.assert_not_called()

    def test_time_budget_is_not_reset_on_approval(self):
        self.config['profiles']['mock']['max_seconds']=30
        clock=[0]
        def infer(*args):
            clock[0]+=21
            return self.reply(self.publish())
        with patch('reda.model.orchestrator.time.monotonic',side_effect=lambda:clock[0]), \
             patch.object(providers,'ask',side_effect=infer):
            response=self.call('ask',question='请保存')
            self.assertTrue(response['resumable'])
            clock[0]+=500  # Human waiting time does not consume any tool budget.
            result=dashboard('continue_run','trial','P0',self.approval())
            self.assertEqual(result['reason'],'budget_limit')
            self.assertEqual(result['observed'],['保存'])
            self.assertEqual(len(result['steps']),1)

    def test_archive_search_and_dispatch_receipt(self):
        with patch.object(jobs.subprocess,'Popen'):
            job=jobs.enqueue(self.project,'P1','对比')
            jobs.manage(self.project,'cancel_job',job['id'])
        with self.model('旧答复'):
            self.call('ask','project',question='旧问题')
        last=self.call('thread','project')['turns'][-1]['id']
        self.call('handoff','project',number=1,last=last,next='继续')
        archive=self.call('archive','project',number=1)
        self.assertEqual(archive['receipts'][0]['id'],job['id'])
        hits=self.call('archive','project',query='旧问题')
        self.assertEqual(hits['turns'][0]['segment'],1)
        self.assertFalse(self.call('archive','P0',query='旧问题')['turns'])

    def test_dispatch_and_draft_adapters(self):
        payload=json.dumps(dict(tool='schedule_stages',args=dict(tasks='{"P1":"调研","P3":"架构"}')))
        with self.model(payload,'排队中'),patch.object(jobs.subprocess,'Popen'):
            result=self.call('ask','project',question='安排分析')
        self.assertEqual(result['steps'][0]['result']['layers'],[['P1','P3']])
        self.call('security_policy',scope='project',mode='auto')
        args=dict(level='L0',data='{"blocks":["输入","负载"]}')
        result=self.call('draw_draft','P4',**args)
        self.assertEqual(result['level'],'L0')
        info=self.call('schematic_summary','P4')
        self.assertIn('<svg',info['svg'])
        self.assertFalse(info['can_draw'])
        self.assertFalse(info['authorized'])
        drawing,=self.call('view')['deliverables']
        self.assertEqual((drawing['preview'],drawing['path']),('schematic',result['file']))
        (self.project/result['file']).write_bytes(b'changed')
        self.assertFalse(self.call('view')['deliverables'])
