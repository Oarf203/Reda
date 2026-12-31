"""AM-12. A correction is bounded by one signed-in question or one live read."""
import json
import unittest
from unittest.mock import patch

from reda.core import security
from reda.model import orchestrator, questions, stage_tools, tool_registry
from reda.model.pages import Pages
from reda.pipeline import shared
from tests.agent import test_ah_dialogue as fixture


def choices(count=6):
    return dict(questions=[dict(question=f'第{i}项',options=['甲','乙']) for i in range(1,count+1)])


def reply(card):
    return {q['id']:dict(selected=[0]) for q in card['questions']}


def request(name,**args):
    return dict(answer=json.dumps(dict(tool=name,args=args)))


class Guidance(unittest.TestCase):
    def setUp(self):
        self.c = c = fixture.Dialogue()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.root = c.project

    def test_two_groups_use_one_call_pair_and_no_intermediate_inference(self):
        c = self.c
        c.profile['tool_mode'] = 'native'
        args = choices(8)
        c.http.side_effect = [fixture.message('',('only',questions.NAME,args)),fixture.message('收到')]
        self.assertTrue(c.ask('P0')['awaiting_input'])
        first, = c.thread('P0')['pending']
        self.assertEqual((len(first['questions']),first['group'],first['groups']),(4,1,2))
        with self.assertRaises(ValueError):
            c.reply(first,answers={**reply(first),'q5':dict(defer=True)})
        self.assertTrue(c.reply(first,answers=reply(first))['awaiting_input'])
        second, = c.thread('P0')['pending']
        self.assertEqual(c.http.call_count,1)
        self.assertNotEqual(first['id'],second['id'])
        self.assertEqual((second['expires'],second['group']),(first['expires'],2))
        with self.assertRaises(ValueError):
            c.reply(first,answers=reply(first))
        answers = reply(second)
        answers['q8'] = dict(defer=True)
        out = c.reply(second,answers=answers)
        self.assertEqual(c.http.call_count,2)
        self.assertEqual(len(out['steps']),1)
        wire = json.loads(c.http.call_args.args[0].data)['messages']
        self.assertEqual(wire[-1]['tool_call_id'],'only')
        rows = json.loads(wire[-1]['content'])['answers']
        self.assertEqual([q['question'] for q in rows],[q['question'] for q in args['questions']])
        self.assertEqual(rows[-1]['status'],'unknown')
        self.assertFalse(c.thread('P0')['pending'])

    def test_cancel_discards_partial_answers(self):
        c = self.c
        c.http.side_effect = [fixture.call(questions.NAME,choices(5)),fixture.call(questions.NAME,choices(5))]
        c.ask()
        first, = c.thread()['pending']
        c.reply(first,answers=reply(first))
        second, = c.thread()['pending']
        self.assertEqual([q['id'] for q in second['questions']],['q5'])
        c.reply(second,choice='dismiss')
        c.ask()
        again, = c.thread()['pending']
        self.assertEqual(again['questions'],first['questions'])
        self.assertEqual(c.http.call_count,2)

    def test_group_preserves_limits_and_rejects_invalid_tail(self):
        with self.assertRaises(ValueError):
            tool_registry.validate(questions.NAME,choices(5))
        self.assertEqual(len(questions.for_dialogue(choices())['questions']),6)
        duplicate,invalid = choices(),choices()
        duplicate['questions'][5]['question'] = '  第1项 '
        invalid['questions'][4]['approve'] = True
        for bad in [choices(9),dict(choices(),grant=True),duplicate,invalid]:
            with self.assertRaises(ValueError):
                questions.for_dialogue(bad)

    def test_second_group_rechecks_identity(self):
        c = self.c
        c.http.side_effect = [fixture.call(questions.NAME,choices(5))]
        c.ask()
        first, = c.thread()['pending']
        c.reply(first,answers=reply(first))
        second, = c.thread()['pending']
        c.profile['model'] = 'different'
        with self.assertRaises(ValueError):
            c.reply(second,answers=reply(second))
        self.assertEqual(c.http.call_count,1)

    def test_follow_record_with_missing_version_but_exact_offset(self):
        doc = dict(key='设计',value='一二三四'*900,evidence='输入')
        shared.operate(self.root,'P0','publish_record',doc)
        change = shared.operate(self.root,'P0','request_change',
                                dict(doc,version=1,value='新版本',reason='修订'))
        shared.operate(self.root,'project','decide_change',dict(id=change['id'],accept=True,reason='确认'))
        pages = []
        def infer(ctx,guide):
            if not pages and not ctx.get('receipts'):
                return request('lookup_record',key=doc['key'],version=1)
            page = ctx['receipts'][0]['result']
            self.assertEqual((page['version'],page['current_version']),(1,2))
            pages.append(page['excerpt'])
            if not page['truncated']:
                return dict(answer='收到')
            return request('lookup_record',key=doc['key'],offset=page['next_offset'])
        out = orchestrator.respond(self.root,'P3',{},infer,None,profile=dict(max_tools=12))
        self.assertEqual(len(pages),len(out['steps']))
        self.assertGreater(len(pages),1)
        self.assertEqual(json.loads(''.join(pages)),dict(value=doc['value'],evidence=doc['evidence']))

    def test_only_local_unambiguous_continuations_can_supply_missing_args(self):
        p = Pages()
        snap = object()
        source = (snap,'P7','board_query',dict(query='GND',board_file='test.epcb2'))
        cursor = p.issue(source,0)
        def bound(name,args,stage='P7',snapshot=snap):
            return p.complete(snapshot,stage,name,args)
        arg = dict(cursor=cursor)
        self.assertEqual(bound('board_query',arg),dict(arg,**source[3]))
        self.assertEqual(bound('board_query',arg,stage='P8'),arg)
        self.assertEqual(bound('board_query',arg,snapshot=object()),arg)
        self.assertEqual(bound('read_input',arg),arg)
        for bad in [dict(arg,query=''),dict(arg,query='GND',board_file='other.epcb2'),
                    dict(arg,unknown=True),dict(cursor=[]),dict(cursor='a'*16)]:
            self.assertEqual(bound('board_query',bad),bad)
        args = dict(key='器件',offset=21)
        for v in (1,2):
            p.note_record(snap,'P7',dict(args,version=v,truncated=True,next_offset=21))
            self.assertEqual(bound('lookup_record',args),dict(args,version=1) if v==1 else args)
            for bad in [dict(args,offset=22),dict(args,key='其他'),dict(args,version=3),
                        dict(args,offset=True),dict(args,extra=True)]:
                self.assertEqual(bound('lookup_record',bad),bad)
            self.assertEqual(bound('request_change',args),args)
            self.assertEqual(bound('lookup_record',args,stage='P6'),args)
            self.assertEqual(Pages().complete(snap,'P7','lookup_record',args),args)

    def test_available_inputs_and_cursor_do_not_depend_on_guessing_a_path(self):
        file = 'placement.json'
        content = '测量数据'*1300
        (self.root/file).write_text(content,encoding='utf8')
        parts = []
        def infer(ctx,guide):
            cap = ctx['capabilities']
            self.assertIn(file,cap['available_inputs'])
            if not ctx.get('receipts'):
                return request('read_input',file=file)
            page = ctx['receipts'][0]['result']
            parts.append(page['excerpt'])
            if not page.get('next'):
                return dict(answer='完成')
            return request('read_input',cursor=page['next']['excerpt'])
        orchestrator.respond(self.root,'P6',{},infer,None,profile=dict(max_tools=12))
        self.assertEqual(''.join(parts),content)

    def test_duplicate_missing_read_stops_but_a_new_file_can_be_read(self):
        for appears in (False,True):
            path = self.root/'placement.json'
            def infer(ctx,guide):
                prior = ctx.get('receipts',[])
                if len(prior)>=2:
                    return dict(answer='完成')
                if prior and appears:
                    path.write_text('{}')
                return request('read_input',file=path.name)
            with patch.object(stage_tools,'input_page',wraps=stage_tools.input_page) as read:
                out = orchestrator.respond(self.root,'P6',{},infer,None)
            if appears:
                self.assertEqual(out['steps'][-1]['result']['excerpt'],'{}')
                self.assertEqual(read.call_count,2)
            else:
                self.assertEqual(out['reason'],'duplicate_call')
                self.assertEqual(read.call_count,1)

    def test_no_signoff_visibility_from_input_probe(self):
        from reda.model import job_inputs
        with patch.object(job_inputs,'input_path',side_effect=AssertionError('hidden')):
            self.assertEqual(stage_tools.input_status(self.root,'P0',['reviews/P0.json']),
                             dict(available_inputs=[],missing_inputs=[]))

    def test_missing_is_not_an_output_or_an_approval(self):
        seen = []
        def infer(ctx,guide):
            seen.append(ctx['capabilities'])
            if len(seen)==1:
                return request('read_input',file='placement.json')
            self.assertIn('lookup_record',guide)
            return dict(answer='等布局')
        out = orchestrator.respond(self.root,'P6',{},infer,None)
        self.assertEqual(out['steps'][0]['code'],'missing_input')
        self.assertIn('placement.json',seen[0]['missing_inputs'])
        self.assertNotIn('placement.json',seen[0]['available_inputs'])
        (self.root/'placement.json').write_text('{}')
        with patch.object(security,'denied_actions',return_value={'read'}):
            self.assertFalse(stage_tools.input_status(self.root,'P6',['placement.json']))
        with patch('reda.model.job_inputs.input_path',side_effect=FileNotFoundError):
            self.assertNotIn('placement.json',stage_tools.input_status(self.root,'P6',['placement.json'])['available_inputs'])
