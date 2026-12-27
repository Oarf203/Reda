"""P2 and CS regression. Mock only HTTP, exercise the real conversation and file gates."""
import io
import json
import os
from unittest import TestCase

from reda.engine.dashboard import dashboard
from reda.model import adapters, assertions, profiles, turn_guidance, tool_registry
from reda.pipeline import shared
from test_ad_protocol import message
import test_ah_dialogue as fixtures


SPEC = dict(key='spec.md',value='合成需求：需要 USB 接口。',evidence='测试输入')
DRAFT = dict(key='REFS',value='USB 接口的参考设计与差异待核对，暂无可采纳来源。',evidence='spec.md v1；测试项目无匹配资料')
CS = dict(model='deepseek-flash',base_url='https://api.deepseek.com',protocol='responses',
          stream=True,data_scope='full',tool_mode='text')


def event_call(i,name,args):
    """Responses SSE has no [DONE]. A function item id differs from its call_id."""
    raw = json.dumps(args,ensure_ascii=False)
    item = dict(type='function_call',id='fc_'+str(i),call_id='call_'+str(i),name=name,arguments='')
    result = dict(status='completed',output=[dict(item,status='completed',arguments=raw)],
                  usage=dict(input_tokens=4,output_tokens=3,total_tokens=7))
    rows = [('response.output_item.added',dict(item=item,output_index=0)),
            ('response.function_call_arguments.delta',dict(output_index=0,delta=raw[:4])),
            ('response.function_call_arguments.delta',dict(output_index=0,delta=raw[4:])),
            ('response.function_call_arguments.done',dict(output_index=0,arguments=raw)),
            ('response.completed',dict(response=result))]
    stream = io.BytesIO(''.join('event: '+event+'\ndata: '+json.dumps(data)+'\n\n' for event,data in rows).encode())
    stream.headers = {'Content-Type':'text/event-stream'}
    return stream


class References(TestCase):
    setUp = fixtures.Dialogue.setUp
    ask = fixtures.Dialogue.ask
    thread = fixtures.Dialogue.thread
    reply = fixtures.Dialogue.reply

    def seed(self):
        shared.operate(self.project,'P0','publish_record',SPEC)
        view = dashboard('review_preview','trial','P0')
        approval = dict(approved=True,reviewer='Fixture',revision=view['revision'])
        self.assertEqual(dashboard('review_submit','trial','P0',json.dumps(approval))['status'],'passed')
        self.spec = (self.project/'spec.md').read_bytes()

    def allow(self,stage,action,choice):
        card, = self.thread(stage)['pending']
        self.assertEqual(card['action'],action)
        return self.reply(card,choice=choice,digest=card['digest'])

    def assert_draft(self):
        self.assertIn(DRAFT['value'],(self.project/'refs/refs.md').read_text('utf8'))
        self.assertEqual(self.spec,(self.project/'spec.md').read_bytes())
        self.assertFalse((self.project/'reviews/P1.json').exists())
        self.assertFalse(dashboard('view','trial')['deliverables'][1]['signed'])
        records = [r for r in shared.operate(self.project,'P1')['records'] if r['owner']=='P1']
        self.assertEqual([(r['key'],r['version']) for r in records],[('REFS',1)])

    def test_cs_stream_reads_searches_and_writes_once_after_separate_approval(self):
        self.seed()
        os.environ['REDA_STREAM_SCOPE'] = 'muted'
        self.profile.update(CS)
        self.http.side_effect = [event_call(1,'shared_status',{}),
            event_call(2,'lookup_record',dict(key='spec.md')),
            event_call(3,'engineering_search',dict(query='SYNTH-USB',kind='part',limit=3)),
            event_call(4,'publish_record',DRAFT)]
        self.assertTrue(self.ask('P1','你重新写一份嘛，在干什么')['resumable'])
        self.http.assert_not_called()
        self.assertTrue(self.allow('P1','cloud','task')['resumable'])
        self.assertFalse((self.project/'refs/refs.md').exists())
        reply = self.allow('P1','project','once')
        self.assertEqual(self.http.call_count,4)
        self.assertEqual(reply['usage']['run_tokens'],28)
        self.assertNotIn('reason',reply)
        self.assertIn('已保存对标草稿 refs/refs.md',reply['answer'])
        self.assert_draft()
        for i,c in enumerate(self.http.call_args_list):
            req = c.args[0]
            self.assertEqual(req.full_url,CS['base_url']+'/responses')
            data = json.loads(req.data)
            self.assertTrue(data['stream'])
            self.assertEqual(data['reasoning'],dict(effort='none'))
            self.assertNotIn('parallel_tool_calls',data)
            funcs = {f['name']:f for f in data['tools']}
            self.assertEqual('shared_status' in funcs,i==0)
            self.assertIn('publish_record',funcs)
            self.assertEqual(funcs['engineering_search']['parameters']['required'],['query'])
            self.assertIn('refs/refs.md',data['input'][0]['content'])
            calls = [m for m in data['input'] if m.get('type')=='function_call']
            outputs = [m for m in data['input'] if m.get('type')=='function_call_output']
            self.assertEqual(len(calls),i)
            self.assertEqual([x['call_id'] for x in calls],[x['call_id'] for x in outputs])
            self.assertEqual([x['call_id'] for x in calls],['call_'+str(n+1) for n in range(i)])
        self.assertEqual(json.loads(calls[-1]['arguments']),dict(query='SYNTH-USB',kind='part',limit=3))
        self.assertNotIn('error',json.loads(outputs[-1]['output']))

    def test_delegation_returns_actual_stage_gap_and_followup_requests_nothing(self):
        self.seed()
        self.http.side_effect = [fixtures.call('delegate',dict(stage='P2',task='完成 P2 参考与对标')),
            fixtures.call('shared_status',{}),fixtures.call('lookup_record',dict(key='spec.md')),
            fixtures.call('shared_status',{}),fixtures.call('shared_status',{})]
        reply = self.ask(text='做完P2 参考与对标')
        self.assertEqual(reply['reason'],'dispatch_failed')
        short = reply['answer'].split('执行回执')[0]
        self.assertIn('spec.md',short)
        self.assertIn('refs/refs.md',short)
        self.assertNotIn('请查看目标工序',short)
        self.assertEqual(len(self.thread('P1')['turns'][0]['steps']),2)
        self.assertFalse((self.project/'refs/refs.md').exists())
        self.assertIn('refs/refs.md',self.ask(text='P2为什么卡在没有回执')['answer'])
        self.assertEqual(self.http.call_count,5)

    def test_old_turn_48_reuse_explained_without_inference(self):
        from reda.model.thread_store import connection
        from contextlib import closing
        first = dict(tool='shared_status',status='completed',result=dict(records=[]))
        again = dict(first,reused=True,reused_from=1,attempts=0)
        read = dict(tool='lookup_record',status='completed',result=SPEC)
        miss = dict(tool='lookup_record',status='error',code='tool_failed',result=dict(error='未知记录'))
        steps = [first,again,again,read,again,miss,again,again]
        with closing(connection(self.project)) as db,db:
            db.execute("INSERT INTO turns VALUES(48,'P1','你重新写一份嘛，在干什么','未完成','cs','deepseek-flash','2026-12-26')")
            db.execute("INSERT INTO turn_tools VALUES(48,?)",(json.dumps(steps),))
            db.execute("INSERT INTO turn_outcomes VALUES(48,?)",(json.dumps(dict(reason='no_progress')),))
        self.profile.update(CS)
        for question in ('你复用第一步干什么','怎么重复调用了','为什么卡住了','在干什么','怎么没有回执'):
            answer = self.ask('P1',question)
            self.assertEqual(answer['model'],'本地诊断')
            self.assertNotIn('steps',answer)
            for token in ('48','第 1 步','5 次','spec.md','refs/refs.md'):
                self.assertIn(token,answer['answer'])
        self.http.assert_not_called()
        self.assertFalse(self.thread('P1')['pending'])
        self.assertIsNone(turn_guidance.explanation('为什么又卡住了，帮我重新写一份',[]))

    def test_inactive_status_rejected_even_if_native_model_ignores_menu(self):
        self.profile.update(CS)
        self.http.side_effect = [event_call(1,'shared_status',{}),event_call(2,'shared_status',{})]
        self.ask('P1','查看共享清单')
        result = self.allow('P1','cloud','task')
        self.assertEqual(result['reason'],'no_progress')
        self.assertEqual(len(result['steps']),1)
        self.assertIn('refs/refs.md',result['answer'])
        self.assertEqual(self.http.call_count,2)

    def test_duplicate_proposal_redirects_once_to_an_actual_write(self):
        self.seed()
        self.profile.update(CS)
        self.http.side_effect = [event_call(1,'shared_status',{}),event_call(2,'shared_status',{}),
            event_call(3,'lookup_record',dict(key='spec.md')),event_call(4,'publish_record',DRAFT)]
        self.ask('P1','重新写一份对标文档')
        self.allow('P1','cloud','task')
        reply = self.allow('P1','project','once')
        self.assert_draft()
        self.assertEqual([s['tool'] for s in reply['steps']],['shared_status','lookup_record','publish_record'])
        self.assertEqual(self.http.call_count,4)
        body = json.loads(self.http.call_args_list[2].args[0].data)
        self.assertNotIn('call_2',str(body))
        self.assertIn('重复调用没有执行',body['input'][0]['content'])

    def test_reviewed_file_without_a_record_and_a_bad_path_as_key(self):
        path = self.project/'spec.md'
        path.write_text('上游用户文件，必须原样保留',encoding='utf8')
        self.spec = path.read_bytes()
        self.http.side_effect = [fixtures.call('read_input',dict(file='spec.md')),
            fixtures.call('publish_record',dict(DRAFT,key='refs/refs.md')),
            fixtures.call('publish_record',DRAFT)]
        paused = self.ask('P1','请生成对标草稿')
        self.assertTrue(paused['resumable'])
        self.assertEqual(paused['steps'][0]['status'],'completed')
        self.assertEqual(paused['steps'][1]['code'],'invalid_arguments')
        self.assertFalse((self.project/'refs/refs.md').exists())
        self.allow('P1','project','once')
        self.assert_draft()

    def test_real_stage_from_master_can_deliver_unsigned_draft(self):
        self.seed()
        dashboard('security_policy','trial','project',json.dumps(dict(scope='project',mode='auto')))
        self.http.side_effect = [fixtures.call('delegate',dict(stage='P2',task='完成 P2 参考与对标')),
            fixtures.call('lookup_record',dict(key='spec.md')),fixtures.call('publish_record',DRAFT),
            message('已保存 refs/refs.md，待人工评审。')]
        reply = self.ask(text='做完P2 参考与对标')
        self.assertNotIn('reason',reply)
        delivery = reply['steps'][0]['result']['delivery']
        self.assertNotEqual(delivery['verification'],'PASS')
        self.assertNotIn('refs/refs.md',delivery['missing'])
        self.assertIn('reviews/P1.json',delivery['missing'])
        self.assert_draft()

    def test_explanation_and_false_claim_are_separated(self):
        for text in ('已核对清单，未保存 refs/refs.md。','暂时不能确认已保存。','如果保存成功，再人工评审。','并没有保存成功。'):
            result = dict(answer=text)
            assertions.verify(result,[])
            self.assertEqual(result['answer'],text)
            self.assertNotIn('reason',result)
        value = dict(answer='因为重复查了清单，未获得新依据。已保存 refs/refs.md。')
        assertions.verify(value,[])
        self.assertEqual(value['reason'],'missing_receipt')
        self.assertIn('重复查了清单',value['answer'])
        self.assertNotIn('已保存 refs',value['answer'])

    def test_protocol_scope_and_deliberate_legacy_choice(self):
        self.assertEqual(profiles.effective_mode(CS),'native')
        for override in (dict(data_scope='question'),dict(base_url='https://api.deepseek.com.example'),
                         dict(model='other'),dict(tool_mode_explicit=True)):
            self.assertEqual(profiles.effective_mode(dict(CS,**override)),'text')
        explicit = profiles._prepare(dict(CS,key_env='TEST'),{})
        self.assertEqual(profiles.effective_mode(explicit),'text')
        payload = dict(model=CS['model'],messages=[dict(role='user',content='Hi')])
        self.assertNotIn('reasoning',adapters.prepare(CS,payload,'fake')[2])
        payload['tools'] = [dict(type='function',function=dict(name='x'))]
        chat = adapters.prepare(dict(CS,protocol='chat'),payload,'fake')[2]
        self.assertEqual(chat['thinking'],dict(type='disabled'))

    def test_search_rejects_ambiguous_or_unsafe_arguments(self):
        flat = dict(query='fixture',kind='part',limit=2)
        expected = tool_registry.validate('engineering_search',flat)
        for body in (flat,json.dumps(flat)):
            self.assertEqual(tool_registry.validate('engineering_search',dict(params=body)),expected)
        for bad in (dict(flat,params=flat),dict(flat,limit=True),dict(flat,external='github'),
                    dict(flat,actor='project'),dict(flat,public_query='other'),dict(params='{"query":"a","query":"b"}')):
            with self.assertRaises(tool_registry.InvalidArguments):
                tool_registry.validate('engineering_search',bad)
