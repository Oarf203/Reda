"""Cursor, authority and compatibility checks using real offline dashboard calls."""
from contextlib import closing
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.database import session
from reda.engine.dashboard import dashboard
from reda.model import conversations, thread_store, turn_history


class History(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(home/'projects'),
                                    REDA_CONFIG_HOME=str(home/'config'), REDA_REFERENCE_ROOTS=''))
        self.project = home/'projects'/'trial'
        self.path = self.project/'.pipeline'/'conversations.sqlite3'
        dashboard('create', 'trial')

    def call(self, action='turn_page', stage='P0', **args):
        return dashboard(action,'trial',stage,json.dumps(args))

    @staticmethod
    def insert(db, i, stage='P0'):
        tid = db.execute("""INSERT INTO turns(stage,question,answer,provider,model,created)
            VALUES(?,?,?,'local','test','2026-12-30T01:23:45Z')""", (stage, f'问题 {i}', '回答'*100)).lastrowid
        steps = [dict(tool='read_input',status='completed',result=dict(text='回执'*300))]
        db.execute('INSERT INTO turn_tools VALUES(?,?)', (tid, json.dumps(steps)))
        db.execute('INSERT INTO turn_usage VALUES(?,?)', (tid, '{"run_tokens":123}'))
        return tid

    @staticmethod
    def cursor(page):
        return {k:page[k] for k in ('history_id','number','through','before')}

    def test_thousand_real_turns_only_decode_page_and_survive_handoff(self):
        expected = []
        with closing(thread_store.connection(self.project)) as db, db:
            for i in range(1000):
                expected.append(self.insert(db,i))
                if i%11==0:
                    self.insert(db,i,'P1')
            db.execute("INSERT INTO notes VALUES('P0','工序记忆',2)")
        with patch.object(conversations, 'snapshot', side_effect=AssertionError('full snapshot')), \
                patch.object(turn_history, 'decode', wraps=turn_history.decode) as loads:
            page = self.call('thread',page=True)
            self.assertEqual(loads.call_count,40)  # 20 tool receipts + 20 usage records
        self.assertEqual((page['memory'],page['version']),('工序记忆',2))
        full = self.call('thread')
        self.assertEqual(len(full['turns']),1000)
        self.assertEqual(page['turns'],full['turns'][-20:])
        self.assertLess(len(json.dumps(page)), len(json.dumps(full))//40)
        with closing(thread_store.connection(self.project)) as db, db:
            self.insert(db,1001)
            db.execute("INSERT INTO segments(stage,number,start_id) VALUES('P0',1,0),('P0',2,?)",
                       (expected[-1]+1,))
            new = self.insert(db,1002)
        found = []
        count = 0
        while True:
            found[:0] = [t['id'] for t in page['turns']]
            self.assertEqual(page['through'],expected[-1])
            count += 1
            if not page['before']:
                break
            page = self.call(**self.cursor(page))
        self.assertEqual(count,50)
        self.assertEqual(found,expected)
        self.assertEqual([t['id'] for t in self.call('thread',page=True)['turns']],[new])
        self.assertEqual(self.call(number=1)['turns'][-1]['id'],expected[-1]+1)

    def test_cursor_validation_and_replaced_store(self):
        with closing(thread_store.connection(self.project)) as db, db:
            for i in range(25):
                self.insert(db,i)
            self.insert(db,26,'P1')
        args = self.cursor(self.call(number=1))
        for bad in (dict(number=True),dict(number=0),dict(number=2),dict(before=0),dict(before=False),
                    dict(through=26),dict(through=1),dict(through=2**63),dict(history_id='wrong')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.call(**{**args,**bad})
        with self.assertRaises(ValueError):
            self.call(stage='P1', **args)
        self.path.rename(self.path.with_suffix('.old'))
        with closing(thread_store.connection(self.project)) as db, db:
            for i in range(25):
                self.insert(db,i)
        with self.assertRaisesRegex(ValueError,'会话已变化'):
            self.call(**args)

    def test_directory_never_reads_tool_bodies_or_answers(self):
        with closing(thread_store.connection(self.project)) as db, db:
            for i in range(21):
                self.insert(db,i)
            db.execute("UPDATE turns SET question=? WHERE id=21",('问'*65,))
            db.execute("INSERT INTO notes VALUES('P0','私有记忆',1)")
        with patch.object(turn_history,'load',side_effect=AssertionError('full turn')), \
                patch.object(turn_history,'display',side_effect=AssertionError('engineering scan')):
            page = self.call(number=1,directory=True)
            last = self.call(**self.cursor(page),directory=True)
        self.assertEqual([t['id'] for t in page['items']+last['items']],list(range(21,0,-1)))
        first = page['items'][0]
        self.assertEqual(first['question'],'问'*64)
        self.assertTrue(first['clipped'] and first['has_steps'])
        self.assertNotIn('回答',str(page))
        self.assertNotIn('私有记忆',str(page))
        self.assertNotIn('回执',str(page))
        self.assertNotIn('turns',page)
        self.assertIsNone(last['before'])

    def test_empty_segments_search_and_historical_flags(self):
        with closing(thread_store.connection(self.project)) as db, db:
            db.execute("INSERT INTO segments(stage,number,start_id) VALUES('P0',1,0),('P0',2,0),('P0',3,0)")
            for i in range(21):
                self.insert(db,i)
            db.execute("UPDATE turns SET answer='待审批：cloud · demo' WHERE id=21")
        self.assertFalse(self.call(number=1)['turns'])
        self.assertFalse(self.call(number=2)['turns'])
        page = self.call(query='问题')
        self.assertEqual([t['id'] for t in page['turns']],list(range(21,1,-1)))
        self.assertEqual(page['turns'][0]['history_flag'],'unverified_approval')
        self.assertEqual(page['turns'][0]['segment'],3)
        last, = self.call(query='问题',before=page['before'],history_id=page['history_id'])['turns']
        self.assertEqual(last['id'],1)
        self.assertFalse(self.call(query='其他')['turns'])
        with self.assertRaises(ValueError):
            self.call(query=' ')

    def test_legacy_or_missing_database_is_never_migrated_by_page_reads(self):
        self.assertEqual(security.classify('turn_page'),'read')
        self.assertFalse(self.path.exists())
        self.assertFalse(self.call(number=1)['turns'])
        self.assertFalse(self.path.exists())
        with session(self.path) as db:
            db.execute('CREATE TABLE turns (id INTEGER PRIMARY KEY, stage, question, answer, provider, model, created)')
            db.execute("INSERT INTO turns VALUES(1,'P0','旧问题','旧回复','old','offline','then')")
        before = self.path.read_bytes()
        turn, = self.call(number=1)['turns']
        self.assertEqual(turn['question'],'旧问题')
        self.assertNotIn('steps',turn)
        self.assertEqual(self.path.read_bytes(),before)
        with self.assertRaises(ValueError):
            self.call(stage='unknown',number=1)

    def test_receipts_are_bounded_separately_and_filtered(self):
        with closing(thread_store.connection(self.project)) as db, db:
            for i in range(24):
                db.execute("INSERT INTO dispatches VALUES(?,'P0',1,'P1','调研','{}',2)", (str(i),))
            db.execute("INSERT INTO segments(stage,number,start_id) VALUES('P0',1,0),('P0',2,0)")
            db.execute("INSERT INTO dispatches VALUES('denied','P0',1,'P3','不可读','{}',2)")
            child = self.insert(db,1,'P1')
            db.execute("INSERT INTO resumed_receipts VALUES('23',2,?)",(child,))
        with security.database() as db:
            db.execute("INSERT OR REPLACE INTO policy VALUES(?, 'P3','custom',?)",
                       (security.key(self.project),'{"read":"deny"}'))
        recent = self.call('thread',page=True)
        self.assertEqual(len(recent['receipts']),20)
        self.assertTrue(recent['receipts'][-1]['resumed'])
        self.assertNotIn('不可读',str(recent))
        older = self.call(number=2,history_id=recent['history_id'],receipt_before=recent['receipt_before'])
        self.assertIsNone(older['receipt_before'])
        self.assertEqual([r['id'] for r in older['receipts']+recent['receipts']],
                         [str(i) for i in range(24)]+['23'])
