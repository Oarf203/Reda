"""Offline AF replay. Synthetic projects only, with real SQLite and tool gates."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.core import security
from reda.engine import operations
from reda.engine.dashboard import dashboard
from reda.model import orchestrator, providers, recall, stage_tools
from reda.pipeline import shared, stages


STATE = ('shared_status',{})
READ = ('lookup_record',dict(key='spec'))
V1 = ('lookup_record',dict(key='spec',version=1))
PUBLISH = ('publish_record',dict(key='spec',value='双路采集',evidence='需求'))


def proposal(text='四路采集',key='spec',version=1):
    return 'request_change',dict(key=key,value=text,version=version,evidence='对照',reason='调整')


def call(name,args):
    return json.dumps(dict(tool=name,args=args),ensure_ascii=False)


class ConvergenceTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'config'),
            REDA_PROJECTS=str(root/'projects'),REDA_STREAM_SCOPE='',REDA_REFERENCE_ROOTS=''))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline')))
        self.project = root/'projects'/'test'
        stages.init(self.project)
        self.contexts = []
        self.guides = []

    def run_turn(self,*sequence,question='',stage='P0',profile=None):
        queue = iter(sequence)
        def infer(ctx,guide):
            self.guides.append(guide)
            self.contexts.append(json.loads(recall.encode_context(ctx)))
            current = next(queue,None)
            if callable(current):
                current = current()
            return dict(answer=call(*current) if current else '请核对回执。')
        return orchestrator.respond(self.project,stage,{},infer,None,question=question,
                                    profile=dict(tool_mode='text',**(profile or {})))

    def controls(self):
        return [e['detail'] for e in reversed(operations.timeline(self.project)['events'])
                if e['kind']=='turn_control']

    def seed(self):
        return shared.operate(self.project,'P0',*PUBLISH)

    def test_daq4_status_refresh_and_equivalent_version(self):
        result = self.run_turn(STATE,PUBLISH,V1,READ,STATE)
        self.assertNotIn('reason',result)
        a,_,b,again,c = result['steps']
        self.assertEqual(a['result']['records'],[])
        self.assertEqual(c['result']['records'][0]['key'],'spec')
        self.assertEqual(b['result'],again['result'])
        self.assertEqual((again['attempts'],again['reused_from']),(0,3))
        self.assertEqual(self.contexts[-1]['operation_index'][3]['reused_from'],3)
        self.assertIn('没有增加证据',self.guides[4])
        self.assertEqual([e['action'] for e in self.controls()],['reuse','redirect','refresh'])

    def test_daq4_proposal_does_not_replace_head_or_hide_id(self):
        self.seed()
        reply = self.run_turn(READ,proposal('更改'*1100),STATE,READ,
                              question='提交提案后再核对基版，解释变化')
        self.assertNotIn('reason',reply)
        _,written,view,again = reply['steps']
        self.assertEqual(again['reused_from'],1)
        self.assertEqual(again['result']['version'],1)
        self.assertEqual(view['result']['changes'][0]['id'],written['result']['id'])
        index = self.contexts[-1]['operation_index']
        self.assertEqual((index[1]['id'],index[1]['version']),(written['result']['id'],1))
        self.assertNotIn('更改',str(index))

    def test_daq4_single_goal_skips_all_later_rewrites(self):
        self.seed()
        question = '请基于 spec v1，提出一份 v2 变更提案，完成后只返回提案编号，不签认。'
        result = self.run_turn(READ,*(proposal('稿'+str(i)) for i in range(7)),question=question)
        self.assertEqual(len(self.guides),2)
        change, = shared.operate(self.project,'P0')['changes']
        self.assertIn(change['id'],result['answer'].split('\n')[0])
        self.assertEqual(change['status'],'proposed')
        self.assertEqual(self.controls()[-1]['action'],'complete')

    def test_write_slot_blocks_rewording_not_new_keys_or_new_turns(self):
        self.seed()
        shared.operate(self.project,'P0','publish_record',dict(PUBLISH[1],key='sensors'))
        reply = self.run_turn(proposal(),proposal(key='sensors'),proposal('换个说法'))
        self.assertEqual(reply['reason'],'duplicate_call')
        self.assertEqual(len(reply['steps']),2)
        self.assertIn(reply['steps'][0]['result']['id'],reply['answer'].split('\n')[0])
        self.assertEqual(self.controls()[-1]['action'],'suppress')
        self.assertNotIn('reason',self.run_turn(proposal('新任务')))
        self.assertEqual(len(shared.operate(self.project,'P0')['changes']),3)

    def test_transaction_fence_outlives_a_missing_receipt(self):
        self.seed()
        first = shared.operate(self.project,'P0',*proposal(),turn_id='local')
        with self.assertRaisesRegex(ValueError,first['id']):
            shared.operate(self.project,'P0',*proposal('另一版'),turn_id='local')
        self.assertEqual(shared.status_revision(self.project)[0],2)
        self.assertEqual(len(shared.operate(self.project,'P0')['changes']),1)
        result = self.run_turn(('request_change',dict(proposal()[1],turn_id='forged')))
        self.assertEqual(result['steps'][0]['code'],'invalid_arguments')

    def test_historical_lookup_and_current_are_not_interchangeable(self):
        self.seed()
        candidate = shared.operate(self.project,'P0',*proposal())
        shared.operate(self.project,'project','decide_change',dict(id=candidate['id'],accept=True,reason='测试'))
        reply = self.run_turn(V1,READ,('lookup_record',dict(key='spec',version=2)),V1)
        steps = reply['steps']
        self.assertEqual([s['result']['version'] for s in steps],[1,2,2,1])
        self.assertEqual([s.get('reused_from') for s in steps],[None,None,2,1])

    def test_pinned_head_stops_on_external_change(self):
        self.seed()
        change = shared.operate(self.project,'P0',*proposal())
        def edit():
            shared.operate(self.project,'project','decide_change',dict(id=change['id'],accept=True,reason='测试'))
            return READ
        reply = self.run_turn(READ,edit)
        self.assertEqual(reply['reason'],'snapshot_changed')
        self.assertEqual(reply['steps'][0]['status'],'stale')

    def test_cached_reads_still_check_permissions_and_consume_budget(self):
        self.seed()
        def deny():
            security.manage(self.project,'P0','security_policy',dict(mode='custom',rules={'read':'deny'}))
            return READ
        result = self.run_turn(READ,deny)
        self.assertEqual(result['steps'][1]['code'],'access_denied')
        self.assertNotIn('reused',result['steps'][1])
        security.manage(self.project,'P0','security_policy',dict(mode='standard'))
        reply = self.run_turn(READ,READ,READ,profile=dict(max_tools=2))
        self.assertEqual(reply['reason'],'budget_limit')
        self.assertEqual([s['attempts'] for s in reply['steps']],[1,0])

    def test_rvp02_draft_failed_arguments_do_not_lock_success(self):
        invalid = ('publish_record',dict(key='spec',value='草稿'))
        result = self.run_turn(('read_input',dict(file='spec.md')),invalid,PUBLISH,READ,V1)
        self.assertNotIn('reason',result)
        steps = result['steps']
        self.assertEqual([s.get('code') for s in steps[:2]],['missing_input','invalid_arguments'])
        self.assertEqual(steps[4]['reused_from'],4)
        self.assertTrue((self.project/'spec.md').is_file())
        self.assertEqual(shared.status_revision(self.project)[0],1)

    def test_corrected_draft_stops_without_hiding_missing_input(self):
        invalid = ('publish_record',dict(key='spec',value='草稿'))
        reply = self.run_turn(('read_input',dict(file='spec.md')),invalid,PUBLISH,READ,
                              question='再试一次，先保存一份需求草稿，未决项后续再确认。')
        answer = reply['answer'].split('\n')[0]
        self.assertNotIn('reason',reply)
        self.assertEqual(len(self.guides),3)
        self.assertIn('spec.md',answer)
        self.assertIn('未找到',answer)
        self.assertIn('未签认',answer)
        self.assertEqual(self.controls()[-1]['action'],'complete')

    def test_changed_stage_skips_invalidate_plan(self):
        plan = ('workflow_plan',dict(text='温控风扇'))
        def skip():
            path = self.project/'.pipeline/P2.json'
            row = json.loads(path.read_text(encoding='utf-8'))
            path.write_text(json.dumps(dict(row,status='skipped')),encoding='utf-8')
            return plan
        result = self.run_turn(plan,skip,plan,stage='project')
        self.assertEqual([s.get('reused_from') for s in result['steps']],[None,None,2])
        self.assertEqual(self.controls()[0]['action'],'refresh')

    def test_preapproval_does_not_open_database_for_cache_validation(self):
        security.manage(self.project,'P0','security_policy',dict(mode='custom',rules={'read':'ask'}))
        with patch.object(shared,'status_revision') as revision:
            result = self.run_turn(STATE)
        revision.assert_not_called()
        self.assertEqual(result['reason'],'approval_required')

    def test_rvp02_input_files_use_digest_not_only_locator(self):
        file = self.project/'parts.csv'
        file.write_text('Ref,Qty\nC1,1',encoding='utf-8')
        read = ('read_input',dict(file='parts.csv'))
        reply = self.run_turn(read,('read_input',dict(file='parts.csv',offset=5)),read,stage='P5')
        self.assertEqual(reply['steps'][-1]['reused_from'],1)
        def edit():
            file.write_text('Ref,Qty\nC1,2',encoding='utf-8')
            return read
        self.assertEqual(self.run_turn(read,edit,stage='P5')['reason'],'snapshot_changed')

    def test_progress_redirect_and_stop_survive_alternation(self):
        self.seed()
        result = self.run_turn(*([STATE,READ]*4))
        self.assertEqual(result['reason'],'no_progress')
        self.assertEqual(len(result['steps']),6)
        self.assertEqual(sum(s['attempts'] for s in result['steps']),2)
        last = self.controls()[-1]
        self.assertEqual((last['action'],last['cycle_length'],last['stagnant']),('stop',2,4))
        self.assertIn('没有增加证据',self.guides[-1])

    def test_live_search_is_refreshed_and_pure_planning_is_reused(self):
        search = ('file_search',dict(query='sensor'))
        def add_file():
            (self.project/'data.md').write_text('sensor')
            return search
        plan = ('workflow_plan',dict(text='温控风扇'))
        result = self.run_turn(search,add_file,plan,plan,stage='project')
        first,second,_,last = result['steps']
        self.assertEqual(first['result']['matches'],[])
        self.assertTrue(second['result']['matches'])
        self.assertEqual(last['reused_from'],3)

    def test_native_reuse_preserves_ids_and_pairing(self):
        self.seed()
        wire = []
        def infer(ctx,guide):
            wire.append(ctx['_wire'])
            if len(wire)>2:
                return dict(answer='核对结束')
            calls = [READ,STATE]
            entries = [dict(id=f'{len(wire)}-{i}',type='function',
                      function=dict(name=name,arguments=json.dumps(args))) for i,(name,args) in enumerate(calls)]
            return dict(answer='',assistant=dict(role='assistant',tool_calls=entries),calls=calls)
        with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            result = orchestrator.respond(self.project,'P0',{},infer,None,profile=dict(tool_mode='native',batch_reads=True))
        self.assertEqual(execute.call_count,2)
        self.assertEqual([s.get('reused_from') for s in result['steps']],[None,None,1,2])
        self.assertEqual([m['tool_call_id'] for m in wire[-1] if m['role']=='tool'],['1-0','1-1','2-0','2-1'])

    def test_real_approval_resume_keeps_read_index_and_write_fence(self):
        self.seed()
        config = dict(active='fixture',profiles={'fixture':dict(tool_mode='text',data_scope='full')})
        sequence = iter([READ,proposal(),('publish_record',dict(PUBLISH[1],key='other')),READ,proposal('改写')])
        def fake(*args):
            return dict(answer=call(*next(sequence)),provider='fixture',model='fixture')
        with patch.object(providers,'settings',return_value=config),patch.object(providers,'ask',side_effect=fake):
            reply = dashboard('ask','test','P0','{"question":"处理需求"}')
            self.assertTrue(reply['resumable'])
            pending, = [a for a in dashboard('security_view','test','P0')['approvals'] if a.get('resumable')]
            self.assertEqual(pending['action'],'project')
            dashboard('security_decide','test','P0',json.dumps(dict(id=pending['id'],choice='once')))
            result = dashboard('continue_run','test','P0',pending['id'])
        self.assertEqual(result['reason'],'duplicate_call')
        self.assertEqual(result['steps'][-1]['reused_from'],1)
        self.assertEqual(len(shared.operate(self.project,'P0')['changes']),1)
