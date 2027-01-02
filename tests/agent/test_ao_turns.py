"""AO-05/06. Exercise the same gates with text, native and restored frames."""
import json
import os
import unittest
from unittest.mock import patch

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import orchestrator, recall, receipts, turn_guidance
from reda.model.budget import RunBudget
from reda.model.pages import Pages
from reda.ops.workspace import EngineeringSnapshot
from reda.pipeline import shared
from tests.agent import test_ad_protocol, test_agent_runtime


def call(name, **args):
    return dict(answer=json.dumps(dict(tool=name,args=args)))


def batch(*calls):
    return dict(answer='', calls=[(name,args) for _,name,args in calls],
                assistant=dict(tool_calls=[dict(id=ident) for ident,_,_ in calls]))


class Turns(unittest.TestCase):
    setUp = test_agent_runtime.RuntimeTests.setUp

    def seed(self, stage='P1', key='REFS'):
        data = dict(key=key,value='开门常亮，关门即灭。\n'*205,evidence='门的位置')
        return shared.operate(self.project,stage,'publish_record',data)

    def native(self, replies, **profile):
        self.contexts = []
        def infer(context,prompt):
            self.contexts.append((context['_allowed'],context['_batch_limit'],prompt))
            return next(items)
        items = iter(replies)
        return orchestrator.respond(self.project,'P0',{},infer,None,profile=dict(tool_mode='native',**profile))

    def test_balance_follows_attempts_not_provider_narrative(self):
        for i in range(8):
            shared.operate(self.project,'P0','publish_record',dict(key=f'K{i}',value='明细',evidence='依据'))
        claims = '按正负号装电池。我本轮的工具调用次数已经用完，没能提交。你下次说一句“继续”。'
        result = self.native([batch((str(i),'lookup_record',dict(key=f'K{i}'))) for i in range(8)]
                             + [dict(answer=claims)],max_tools=12)
        self.assertEqual(result['tool_budget'],dict(limit=12,used=8,remaining=4))
        self.assertNotEqual(result.get('reason'),'budget_limit')
        text = result['answer'].split('执行回执')[0]
        self.assertIn('剩余 4 次',text)
        self.assertIn('按正负号',text)
        self.assertNotIn('用完',text)

    def test_negative_or_hypothetical_limits_do_not_trigger_another_inference(self):
        quota = RunBudget(dict(max_tools=12))
        for text in ('本轮工具额度还没用完。','工具次数未耗尽。','如果工具调用达到上限，整批都不执行。',
                     '工具使用次数没有用光。','工具额度用完了吗？','本轮工具次数剩余 04 次。'):
            self.assertFalse(quota.false_limit(text),text)
        report = dict(answer='# 建议\n保留金额。\n工具额度已耗尽，请下次说继续。\n请保留收据。')
        quota.report(report,[])
        self.assertIn('# 建议\n保留金额。',report['answer'])
        self.assertIn('剩余 12 次',report['answer'])
        self.assertNotIn('继续',report['answer'])

    def test_recovery_keeps_active_specialty_within_the_original_scope(self):
        menu = ['lookup_record','shared_status','sim_read','sim_status','ask_user_question','delegate_background']
        steps = [dict(tool='sim_read',status='completed',result={})]
        reduced = turn_guidance.correction_menu(menu,steps)
        self.assertTrue(set(reduced)<set(menu))
        self.assertIn('sim_status',reduced)
        self.assertIn('sim_read',reduced)
        self.assertNotIn('sim_run',reduced)
        opening = turn_guidance.correction_menu(menu,question='请先查仿真波形。')
        self.assertEqual(reduced,opening)
        self.assertIn('sim_status',turn_guidance.correction_menu(menu,question='使用 sim_status'))

    def test_batch_shortfall_is_distinct_from_a_false_zero_balance(self):
        budget = RunBudget(dict(max_tools=2))
        budget.consume()
        for text in ('要一起完成这两个查询，工具额度不足以执行整个批次。','工具提供的资料不足以推荐。',
                     '工具输出的证据不足。','工具额度不足两次。','工具次数如果耗尽，就结束本轮。'):
            self.assertFalse(budget.false_limit(text),text)
        self.assertTrue(budget.false_limit('工具额度已经用完。'))

    def test_width_and_focus_persist_until_turn_ends_with_real_receipts(self):
        self.seed('P0','SPEC')
        overflow = batch(('a','shared_status',{}),('b','lookup_record',dict(key='SPEC')))
        result = self.native([overflow,batch(('new','shared_status',{})),overflow],batch_reads=False)
        self.assertEqual(len(result['steps']),1)
        self.assertEqual(result['reason'],'protocol_mismatch')
        self.assertEqual(result['tool_budget']['remaining'],11)
        self.assertIn('剩余 11 次',result['answer'])
        self.assertIn('未执行',result['answer'])
        first,repair,follow = self.contexts
        self.assertTrue(set(follow[0]) <= set(repair[0]) < set(first[0]))
        self.assertEqual([n for _,n,_ in self.contexts],[1,1,1])
        self.assertIn('request_change',follow[0])
        self.assertNotIn('shared_status',follow[0])

    def test_batch_boundaries_ids_and_fresh_turn(self):
        self.seed('P0','SPEC')
        read = ('a','shared_status',{})
        detail = ('b','lookup_record',dict(key='SPEC'))
        write = ('w','publish_record',dict(key='EXTRA',value='新',evidence='试验'))
        for calls in [(read,write),(read,('a',*detail[1:]))]:
            result = self.native([batch(*calls)],batch_reads=True)
            self.assertEqual(result['reason'],'protocol_mismatch')
            self.assertNotIn('steps',result)
        result = self.native([batch(read,detail),dict(answer='核对完成')],batch_reads=True)
        self.assertEqual([s['status'] for s in result['steps']],['completed','completed'])
        self.assertEqual(result['tool_budget']['used'],2)
        self.assertEqual(len(shared.operate(self.project,'P0')['records']),1)

    def test_only_retry_explicit_revision_when_balance_and_no_write(self):
        self.seed('P0','SPEC')
        question = '把原需求换成成品，保存一份草稿，不另建。'
        ctx = dict(shared=recall.brief(shared.operate(self.project,'P0'),question))
        args = dict(key='SPEC',version=1,value='成品',evidence='不焊',reason='更容易安装')
        replies = iter([call('shared_status'),dict(answer='工具额度已耗尽，请说继续。'),
                        call('request_change',**args),dict(answer='工具额度已用完。')])
        result = orchestrator.respond(self.project,'P0',ctx,lambda *_:next(replies),None,
                                      question=question,profile=dict(tool_mode='text'))
        self.assertEqual([s['tool'] for s in result['steps']],['shared_status','request_change'])
        self.assertEqual(len(shared.operate(self.project,'P0')['changes']),1)
        self.assertIn('待审',result['answer'])

    def read_twice(self, *, partial=False, after=None, force=False):
        self.seed()
        calls = []
        def infer(ctx,prompt):
            calls.append(prompt)
            if len(calls)==1:
                return call('read_input',file='refs/refs.md')
            step = ctx['receipts'][0]
            data = step['result']
            if step['tool']=='lookup_record':
                if force and 'body_source_steps' in data:
                    return call('lookup_record',key='REFS',version=1,offset=0)
                return dict(answer='已读取')
            if data.get('next') and not partial:
                return call('read_input',file='refs/refs.md',cursor=data['next']['excerpt'])
            if after:
                after()
            return call('lookup_record',key='REFS')
        return orchestrator.respond(self.project,'P0',{},infer,None,profile=dict(tool_mode='text'))

    def test_read_input_covers_rendered_current_record_with_raw_escape_hatch(self):
        reply = self.read_twice(force=True)
        *pages, reused, raw = reply['steps']
        self.assertGreater(len(pages),1)
        self.assertEqual(reused['tool'],'lookup_record')
        self.assertEqual(reused['result']['body_source_steps'],list(range(1,len(pages)+1)))
        self.assertEqual(reused['result']['sha256'],pages[0]['result']['sha256'])
        self.assertNotIn('excerpt',reused['result'])
        self.assertNotIn('value',reused['result'])
        self.assertIn('开门常亮',str(raw['result']))
        self.assertNotIn('body_source_steps',raw['result'])

    def test_partial_file_is_not_reused(self):
        reply = self.read_twice(partial=True)
        self.assertIn('开门常亮',str(reply['steps'][-1]['result']))

    def test_text_window_keeps_linked_pages_or_explains_missing_original(self):
        reply = self.read_twice()
        steps = receipts.text_receipts(reply['steps'])
        data = recall._fit_receipts(steps,5000)
        path = self.project/'refs/refs.md'
        self.assertEqual(''.join(s['result']['excerpt'] for s in data[1:]),path.read_text(encoding='utf8'))
        self.assertIn('未包含完整原文',recall._fit_receipts(steps,900)[0]['result']['hint'])
        self.assertIn('offset=0',recall._fit_receipts(steps,900)[0]['result']['hint'])

    def test_page_ambiguity_and_location_are_not_repaired(self):
        pages = Pages()
        snap,other = EngineeringSnapshot(self.project), EngineeringSnapshot(self.project)
        page = dict(key='SPEC',version=1,next_offset=1884,truncated=True)
        args = dict(key='SPEC',offset=1884)
        pages.note_record(snap,'P0',page)
        self.assertEqual(pages.complete(snap,'P0','lookup_record',args)['version'],1)
        self.assertEqual(pages.complete(other,'P0','lookup_record',args),args)
        self.assertEqual(pages.complete(snap,'P1','lookup_record',args),args)
        pages.note_record(snap,'P0',dict(page,version=2))
        self.assertEqual(pages.complete(snap,'P0','lookup_record',args),args)
        explicit = dict(args,version=2)
        self.assertEqual(pages.complete(snap,'P0','lookup_record',explicit),explicit)

    def test_snapshot_restored_after_an_interruption_does_not_reuse_input(self):
        self.seed()
        pending = {}
        def before(ctx,prompt):
            if not ctx.get('receipts'):
                return call('read_input',file='refs/refs.md')
            page = ctx['receipts'][0]['result']
            if page.get('next'):
                return call('read_input',file='refs/refs.md',cursor=page['next']['excerpt'])
            raise OSError('interrupted')
        orchestrator.respond(self.project,'P0',{},before,None,pause=pending,profile=dict(tool_mode='text'))
        answers = iter([call('lookup_record',key='REFS'),dict(answer='已核对。')])
        reply = orchestrator.respond(self.project,'P0',{},lambda *_:next(answers),None,resume=pending['frame'],
                                     profile=dict(tool_mode='text'))
        self.assertNotIn('body_source_steps',reply['steps'][-1]['result'])
        self.assertIn('开门常亮',str(reply['steps'][-1]['result']))

    def test_changed_file_and_revocation_do_not_reuse(self):
        def deny():
            security.manage(self.project,'P0','security_policy',dict(mode='custom',rules={'read':'deny'}))
        reply = self.read_twice(after=deny)
        self.assertEqual(reply['steps'][-1]['code'],'access_denied')

    def test_edited_input_fails_the_snapshot(self):
        def edit():
            (self.project/'refs/refs.md').write_text('改了',encoding='utf8')
        self.assertEqual(self.read_twice(after=edit)['reason'],'snapshot_changed')

    def test_resume_gives_explicit_version_and_never_rebinds_old_page(self):
        self.seed('P0','SPEC')
        first = iter([call('lookup_record',key='SPEC'),OSError('interrupted')])
        def before(*_):
            response = next(first)
            if isinstance(response,OSError):
                raise response
            return response
        pending = {}
        orchestrator.respond(self.project,'P0',{},before,None,pause=pending)
        frame = pending['frame']
        page = frame['receipts'][0]['result']
        args = dict(key='SPEC',offset=page['next_offset'])
        snap = EngineeringSnapshot(self.project)
        self.assertEqual(Pages(frame['queries']).complete(snap,'P0','lookup_record',args),args)
        prompts = []
        def restored(ctx,prompt):
            prompts.append(prompt)
            if len(prompts)==1:
                return call('lookup_record',**args)
            if len(prompts)==2:
                return call('lookup_record',**args,version=1)
            return dict(answer='读完')
        result = orchestrator.respond(self.project,'P0',{},restored,None,resume=frame,snapshot=snap)
        self.assertIn('"version":1',prompts[0])
        self.assertIn('"offset":'+str(args['offset']),prompts[0])
        self.assertEqual(result['steps'][1]['code'],'invalid_arguments')
        self.assertEqual(result['steps'][2]['status'],'completed')


class NativeRevision(unittest.TestCase):
    setUp,sent = test_ad_protocol.ProtocolTests.setUp,test_ad_protocol.ProtocolTests.sent

    def test_streamed_responses_repair_wrong_key_and_only_report_the_actual_edit(self):
        from tests.agent.test_af_guidance import stream
        from tests.agent.test_e2_streaming import stream as events
        def request(i,name,**args):
            item = dict(type='function_call',id='fc'+i,call_id=i,name=name,arguments='')
            raw = json.dumps(args,ensure_ascii=False)
            frames = events(dict(type='response.output_item.added',output_index=0,item=item),
                *(dict(type='response.function_call_arguments.delta',output_index=0,delta=piece)
                  for piece in (raw[:8],raw[8:])),
                dict(type='response.completed',response=dict(status='completed',usage=dict(input_tokens=10,output_tokens=5))))
            frames.headers = {'Content-Type':'text/event-stream'}
            return frames
        self.enterContext(patch.dict(os.environ,REDA_STREAM_SCOPE='silent'))
        self.profile.update(protocol='responses',stream=True,tool_mode='native',batch_reads=False)
        shared.operate(self.project,'P0','publish_record',dict(key='SPEC',value='开门测试。',evidence='旧依据'))
        self.http.side_effect = [request('1','lookup_record',key='SPEC'),
            request('2','publish_record',key='SPEC_EXTRA',value='不应发回',evidence='假设'),
            request('3','request_change',key='SPEC',version=1,value='开门测试。',evidence='新依据',reason='勘误'),
            stream('正文已加入录像，已经签认。建议先量尺寸。')]
        result = dashboard('ask','trial','P0',json.dumps(dict(question='修改原需求，只改依据，保持正文不变。')))
        self.assertEqual([s['tool'] for s in result['steps']],['lookup_record','request_change'])
        self.assertEqual(result['tool_budget'],dict(used=2,limit=12,remaining=10))
        self.assertIn('正文未改，仅依据变化',result['answer'])
        self.assertNotIn('录像',result['answer'])
        self.assertIn('建议先量尺寸',result['answer'])
        sent = self.sent()
        self.assertEqual(len(sent),4)
        self.assertTrue(all(s['stream'] and not s['parallel_tool_calls'] for s in sent))
        self.assertNotIn('SPEC_EXTRA',str(sent))
        self.assertEqual([r['call_id'] for r in sent[-1]['input'] if 'call_id' in r],['1','1','3','3'])
        self.assertEqual(len(shared.operate(self.project,'P0')['changes']),1)
        self.assertNotIn('新依据',(self.project/'spec.md').read_text(encoding='utf8'))

    def test_guided_handoff_after_an_earlier_turn_uses_the_displayed_questions(self):
        self.profile.update(tool_mode='native')
        dashboard('set_assistance','trial','project',json.dumps(dict(style='guided',previous='standard')))
        shared.operate(self.project,'P1','publish_record',
                       dict(key='REFS',value='衣柜开门灯。可考虑平开门，建议学习接线。',evidence='模拟资料'))
        message = test_ad_protocol.message
        technical = dict(questions=[dict(question='先选触点吗？',options=['常开','常闭'])])
        self.http.side_effect = [message('可以继续。'),message('',('pick','ask_user_question',technical)),message('先量柜内宽度。')]
        dashboard('ask','trial','P0',json.dumps(dict(question='先解释这里的调研是什么。')))
        request = '请汇总调研结果，讲清可行性、方案取舍和风险，把需要我决定的问题一起问我。收到答复后整理并保存需求规格。'
        dashboard('ask','trial','P0',json.dumps(dict(question=request)))
        item, = dashboard('thread','trial','P0')['pending']
        self.assertEqual(len(item['questions']),3)
        answers = dict(q1=dict(selected=[2]),q2=dict(selected=[1]),q3=dict(selected=[0]))
        dashboard('chat_respond','trial','P0',json.dumps(dict(id=item['id'],answers=answers)))
        call,reply = self.sent()[-1]['messages'][-2:]
        shown = json.loads(call['tool_calls'][0]['function']['arguments'])['questions']
        self.assertEqual(shown,[{k:v for k,v in q.items() if k!='id'} for q in item['questions']])
        self.assertNotIn('常开',str(shown))
        rows = json.loads(reply['content'])['answers']
        self.assertEqual([r['text'] for r in rows],['不懂，帮我选','推拉门','要一直亮'])
        self.assertEqual(rows[0]['status'],'unknown')
        self.assertFalse((self.project/'spec.md').exists())

    def test_cached_question_transcript_reuses_normalized_choices(self):
        self.profile.update(tool_mode='native')
        message = test_ad_protocol.message
        args = dict(questions=[dict(question='选哪一种？',options=['贴装','螺丝'],recommended='和选项不匹配',reason='原始错误推荐')])
        self.http.side_effect = [message('',('ask1','ask_user_question',args)),message('收到。'),
                                 message('',('ask2','ask_user_question',args)),message('已知贴装。')]
        request = json.dumps(dict(question='讨论安装方法。'))
        dashboard('ask','trial','P0',request)
        item, = dashboard('thread','trial','P0')['pending']
        dashboard('chat_respond','trial','P0',json.dumps(dict(id=item['id'],answers=dict(q1=dict(selected=[0])))))
        result = dashboard('ask','trial','P0',request)
        self.assertEqual(result['steps'][0]['result']['source'],'previous_answer')
        offered = self.sent()[-1]['messages'][-2]['tool_calls'][0]['function']
        self.assertNotIn('recommended',json.loads(offered['arguments'])['questions'][0])
        self.assertNotIn('_offered',str(result))

    def test_rejected_parallel_draft_has_bounded_native_correction(self):
        self.profile.update(tool_mode='native')
        shared.operate(self.project,'P0','publish_record',dict(key='SPEC',value='原稿',evidence='初稿'))
        original = (self.project/'spec.md').read_bytes()
        wrong = dict(key='SPEC_EXTRA',value='不应回传这份候选',evidence='新记录')
        right = dict(key='SPEC',version=1,value='改成成品',reason='免焊',evidence='使用条件')
        message = test_ad_protocol.message
        self.http.side_effect = [message('',('bad','publish_record',wrong)),
                                 message('',('fix','request_change',right)),message('正文已直接写入。')]
        result = dashboard('ask','trial','P0',json.dumps(dict(question='帮我把原来的需求换成成品，不要另建文件。')))
        self.assertEqual([s['tool'] for s in result['steps']],['request_change'])
        self.assertEqual(len(shared.operate(self.project,'P0')['changes']),1)
        self.assertIn('待审',result['answer'])
        self.assertEqual((self.project/'spec.md').read_bytes(),original)
        first,retry,last = self.sent()
        self.assertNotIn('publish_record',[t['function']['name'] for t in first['tools']])
        self.assertNotIn('不应回传',str([retry,last]))
        self.assertEqual(result['tool_budget']['used'],1)
