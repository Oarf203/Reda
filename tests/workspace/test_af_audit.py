"""Offline checks for turn decisions, reused receipts and legacy operation history."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.core.database import session
from reda.engine.operations import record, timeline
from reda.model.tool_progress import Progress


DECISIONS = dict(reuse='duplicate_read', redirect='no_gain', stop='repeated_state',
                 complete='goal_met', refresh='inputs_changed', suppress='duplicate_write')
METRICS = dict(new_evidence=0, evidence_count=3, unresolved=1, stagnant=4, cycle_length=2)


class TurnAuditTests(unittest.TestCase):
    def setUp(self):
        self.project = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.project / '.pipeline/operations.db'
        self.db.parent.mkdir()

    def decisions(self):
        for step, (action, reason) in enumerate(DECISIONS.items(), 2):
            counts = METRICS if action=='stop' else {}
            record(self.project, 'P6', 'turn_control', dict(
                action=action, reason=reason, tool='board_query', step=step, source=1,
                signature='123456789abc', kind='snapshot', **counts))

    def test_scoped_decisions_do_not_count_as_model_requests(self):
        record(self.project, 'P6', 'model', dict(provider='fixture', model='m',
               usage=dict(prompt=20, completion=3, cached=12, request_cost=0.25)))
        self.decisions()
        record(self.project, 'P4', 'turn_control', dict(action='stop', reason='budget_limit'))
        report = timeline(self.project, 'P6')
        events = report['events']
        self.assertEqual([e['kind'] for e in events], ['turn_control']*6 + ['model'])
        self.assertEqual([e['detail']['action'] for e in events[:-1]], list(reversed(DECISIONS)))
        stop = next(e['detail'] for e in events if e['detail'].get('action')=='stop')
        self.assertEqual({key:stop[key] for key in METRICS}, METRICS)
        self.assertEqual(events[-2]['detail'], dict(action='reuse', reason='duplicate_read',
                         tool='board_query', step=2, source=1, signature='123456789abc', kind='snapshot'))
        self.assertEqual(report['totals'], [dict(provider='fixture', model='m', requests=1,
                         prompt=20, completion=3, cached=12, reported=20, unknown=0, cost=0.25, priced=1)])
        self.assertEqual(timeline(self.project)['events'][0]['stage'], 'P4')
        self.assertEqual(timeline(self.project, 'P4')['totals'], [])

    def test_only_safe_metadata_is_written(self):
        extra = dict(args={'query':'private-input'}, result={'excerpt':'private-output'},
                     cursor='private-cursor', question='private-question', raw=object())
        record(self.project, 'P6', 'turn_control', dict(action='stop', tool='private_tool',
               reason='private text', source=True, step=-4, kind=['private'], signature='a'*64, **extra))
        record(self.project, 'P6', 'turn_control', dict(action=['private'], tool={}, reason={},
               signature='private-hash', source='private-source', step=3,
               new_evidence=True, evidence_count=-1, unresolved=1.5, stagnant='2', cycle_length=None, **extra))
        reused = dict(name='board_query', status='completed', attempts=0, reused=True,
                      reused_from=1, reuse_reason='duplicate_read', ms=0, position=1, batch=2)
        record(self.project, 'P6', 'tool', dict(reused, **extra))
        with session(self.db, readonly=True) as db:
            rows = [json.loads(body) for body, in db.execute('SELECT body FROM events ORDER BY id')]
        self.assertEqual(rows, [dict(action='stop', signature='a'*16), dict(step=3), reused])
        self.assertEqual([e['detail'] for e in timeline(self.project)['events']], rows[::-1])

    def test_legacy_rows_are_filtered_on_read_without_rewriting_history(self):
        old = dict(name='board_query', attempts=2, retry_reason='transient_read', status='no_match')
        record(self.project, 'P6', 'tool', old)
        with session(self.db) as db:
            db.executemany("INSERT INTO events(stage,kind,body) VALUES('P6',?,?)", [
                ('turn_control', json.dumps(dict(action='refresh', reason='new_code', args='private-input'))),
                ('turn_control', 'null'),
                ('tool', json.dumps(dict(name='read_input', reused=True, attempts=0,
                                         reuse_reason='private text', result='private-result')))])
        report = timeline(self.project)
        self.assertEqual([e['detail'] for e in report['events']], [
            dict(name='read_input', reused=True, attempts=0), {}, dict(action='refresh', reason='new_code'), old])
        with session(self.db, readonly=True) as db:
            self.assertIn('private-input', db.execute('SELECT body FROM events WHERE id=2').fetchone()[0])

    def test_reuse_progress_only_streams_metadata_and_valid_source(self):
        step = dict(tool='read_input', status='completed', ms=0, attempts=0, reused=True,
                    reused_from=1, reuse_reason='duplicate_read', file='private-file',
                    result=dict(excerpt='private-text', next={'excerpt':'private-cursor'}))
        with patch.dict('os.environ', REDA_TOOL_PROGRESS='1', REDA_STREAM_SCOPE='P6'), \
                redirect_stdout(io.StringIO()) as stream:
            progress = Progress('P6')
            progress.finish(2, step)
            progress.finish(3, dict(step, reused_from=3, reuse_reason='private reason'))
            Progress('P4').finish(2, step)
        first, second = [json.loads(line)['tool_progress'] for line in stream.getvalue().splitlines()]
        self.assertEqual(first, dict(number=2, phase='finished', status='completed', ms=0, attempts=0,
                                     more=True, reused=True, reused_from=1, reuse_reason='duplicate_read'))
        self.assertNotIn('reused_from', second)
        self.assertNotIn('reuse_reason', second)
        self.assertNotIn('private', stream.getvalue())

    def test_repeated_read_links_live_history_and_scoped_audit(self):
        from reda.model.orchestrator import respond
        from reda.pipeline import stages

        project = self.project/'projects/trial'
        stages.init(project)
        (project/'placement.json').write_text('private-content', encoding='utf8')
        call = json.dumps(dict(tool='read_input', args=dict(file='placement.json')))
        with patch.dict('os.environ', REDA_TOOL_PROGRESS='1', REDA_STREAM_SCOPE='P6',
                        REDA_PROJECTS=str(project.parent), REDA_CONFIG_HOME=str(self.project/'config')), \
                redirect_stdout(io.StringIO()) as stream:
            reply = respond(project, 'P6', {}, lambda *_:dict(answer=call), None)
        frames = [json.loads(line)['tool_progress'] for line in stream.getvalue().splitlines()]
        live = next(f for f in frames if f['number']==2 and f['phase']=='finished')
        events = timeline(project, 'P6')['events']
        tools = [e['detail'] for e in events if e['kind']=='tool']
        controls = [e['detail'] for e in events if e['kind']=='turn_control']
        for entry in (reply['steps'][1], live, next(t for t in tools if t.get('step')==2)):
            self.assertTrue(entry['reused'])
            self.assertEqual((entry['reused_from'], entry['reuse_reason'], entry['attempts']),
                             (1, 'duplicate_read', 0))
        reuse = next(c for c in controls if c['action']=='reuse' and c['step']==2)
        self.assertEqual((reuse['source'], reuse['kind']), (1, 'snapshot'))
        self.assertRegex(reuse['signature'], '^[a-f0-9]{16}$')
        self.assertEqual(controls[0]['action'], 'stop')
        self.assertEqual(controls[0]['new_evidence'], 0)
        self.assertNotIn('private-content', stream.getvalue()+str(events))
        self.assertNotIn('placement.json', str(events))

    @unittest.skipUnless(shutil.which('node'), 'requires Node.js')
    def test_control_labels_and_history_in_offline_ui(self):
        self.decisions()
        record(self.project, 'P6', 'tool', dict(name='board_query', status='completed', step=2,
               attempts=0, reused=True, reused_from=1, reuse_reason='duplicate_read'))
        ui = Path(__file__).resolve().parents[2]/'ui'
        source = '\n'.join((ui/file).read_text(encoding='utf8') for file in ('chat/tool-progress.js','workspace/timeline.js'))
        harness = r"""
const assert=require('node:assert/strict');
const toolNames={board_query:'工程查询'}, displayStage=(_,s)=>s;
function el(tag,text='',parent){
  const node={tag,text,children:[],dataset:{},setAttribute(){},replaceChildren(){this.children=[];},
              querySelectorAll(){return [];}};
  if(parent)parent.children.push(node);
  return node;
}
const shown=node=>[node.text,...node.children.map(shown)].join(' ');
"""
        checks = r"""
const content=el('section'), lines=[];
renderTimeline(report,{stage:'P6',content,states:{completed:'完成'},
  line:(title,info)=>lines.push([title,info]),details:()=>assert.fail('unexpected raw event')});
assert.match(lines[0][1],/复用 1 次/);
assert.match(lines[1][0],/工具 · 第 2 步 · 工程查询 · 复用第 1 步的回执/);
assert.equal(lines.length,8);
const text=JSON.stringify(lines);
for(const label of ['复用第 1 步','重定向','停止本轮','本轮收尾','刷新','抑制重复请求','重复读取',
                    '重复写入','状态重复','本轮目标已达成','输入已变化','新增证据 0','本轮证据 3',
                    '待解决项 1','连续无进展步数 4','循环长度 2',
                    '第 4 步','工程查询','没有新进展','分类 快照读取','参数指纹 123456789abc','未再次执行']){
  assert(text.includes(label),label);
}
assert.doesNotMatch(text,/turn_control|undefined/);
const failures=[];
renderTimeline({totals:[],events:[{kind:'request_error',detail:{provider:'demo',summary:'模型接口返回 HTTP 429'}},
                                  {kind:'request_error',detail:{provider:'old'}}]},
  {content,states:{},details:(title,_,status)=>failures.push([title,status])});
assert.match(failures[0][0],/请求失败 demo.*HTTP 429/);
assert.equal(failures[0][1],'error');
assert.match(failures[1][0],/请求失败 old/);
assert.doesNotMatch(failures[1][0],/HTTP 429/);
assert.equal(timelineAuditLabel({kind:'check',detail:{reused:true}}),'');
assert.match(timelineAuditLabel({kind:'turn_control',detail:{action:'stop',reason:'duplicate_call'}}),/重复调用/);
assert.match(timelineAuditLabel({kind:'turn_control',detail:{action:'stop',reason:'new_code'}}),/new_code/);
assert.equal(reuseLabel(3,'private text',2),'已复用回执');
const original={tool:'board_query',status:'completed',attempts:2,ms:17,result:{note:'原始结果'}};
const reuse={...report.events[0].detail,tool:'board_query',status:'stale',
  query:'private-query',target:'private-target',result:{excerpt:'private-result'}};
const root=el('section');
renderToolTrace(root,[original,reuse]);
const trace=root.children[0], title=trace.children[0], repeated=trace.children[2];
assert.match(title.text,/工具调用 1 次，复用 1 次，1 项需查看/);
assert.match(shown(trace.children[1]),/第 1 步.*已重试 1 次.*17 ms.*原始结果/s);
assert.match(shown(repeated),/第 2 步.*复用第 1 步.*重复读取.*快照已失效/);
assert.equal(repeated.children[0].dataset.error,'true');
assert.doesNotMatch(shown(repeated),/private|重试| ms|undefined/);
const live=el('section');
showLiveTools(live,{steps:new Map([[1,{...original,number:1,phase:'finished'}],
                                 [2,{...reuse,number:2,phase:'finished'}]])});
assert.match(shown(live),/本轮工具 1 次，复用 1 次.*复用第 1 步/);
assert.doesNotMatch(shown(live),/private/);
const legacy=el('section');
renderToolTrace(legacy,[original]);
assert.equal(legacy.children[0].children[0].text,'工具调用 1 次');
"""
        program = harness + source + '\nconst report=' + json.dumps(timeline(self.project)) + ';\n' + checks
        result = subprocess.run(['node','-'], input=program, encoding='utf8', capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
