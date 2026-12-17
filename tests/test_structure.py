"""Regression tests for the architectural boundaries and v1 contracts."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


class Boundaries(unittest.TestCase):
    def test_shared_primitives(self):
        from reda.core import expression, pagination, paths, jsonio, config, text
        from reda.model import agent_workspace as old, providers, recall
        for name, module in [('calculate', expression), ('page', pagination),
                             ('relative', paths), ('linked', paths), ('parse_json', jsonio)]:
            self.assertIs(getattr(old, name), getattr(module, name))
        self.assertIs(recall.terms, text.terms)
        self.assertIs(providers.settings_path, config.settings_path)
        for raw in ('{"x":1,"x":2}', 'NaN', '[1e999]'):
            with self.assertRaises(ValueError):
                jsonio.parse_json(raw)
        with self.assertRaises(ValueError):
            expression.calculate('open("file")')
        for path in ('../a.txt', 'providers.json', 'x/.env'):
            with self.assertRaises(ValueError):
                paths.relative(path)
        with TemporaryDirectory() as root, patch.dict('os.environ', REDA_CONFIG_HOME=root):
            self.assertEqual(config.settings_path(), Path(root)/'providers.json')


    def test_tool_policy(self):
        from reda.core import security
        from reda.hardware_ir import service
        from reda.model import tool_registry as r
        for name, spec in r.TOOLS.items():
            self.assertEqual(spec.action, security.classify(name))
            if name != 'reda_probe':
                self.assertNotEqual(spec.action, 'unknown', name)
        for name, (action, _) in service.TOOLS.items():
            key = 'hardware_' + name
            if name in ('apply', 'restore'):
                self.assertNotIn(key, r.MASTER)
                self.assertEqual(security.classify(key), 'unknown')
            else:
                self.assertEqual(r.TOOLS[key].action, action)
        for name in ('skill_discover', 'skill_read', 'skill_run'):
            self.assertIn(name, r.MASTER)
            self.assertEqual(r.stage_names('P0', 'review').count(name), 1)
            self.assertFalse(r.in_scope(name, 'stage'))
            self.assertEqual(r.TOOLS[name].handler, 'skill')
        self.assertNotIn('draft_edit', r.stage_names('P6', 'review'))


    def test_skill_layer(self):
        import ast
        root = Path(__file__).resolve().parents[1]/'reda'
        for file in [*(root/'skill_engine').glob('*.py'), root/'core/security.py']:
            for node in ast.walk(ast.parse(file.read_text(encoding='utf8'))):
                if isinstance(node, ast.ImportFrom):
                    self.assertFalse((node.module or '').startswith('reda.model'), file)


    def test_incomplete_budget_stays_unknown(self):
        from reda.model.budget import RunBudget
        budget = RunBudget(dict(max_tokens_total=100))
        budget.account({})
        result = dict(usage=dict(total=2))
        budget.account(result)
        self.assertIsNone(result['usage']['run_tokens'])
        self.assertIn('未上报', budget.stop_reason())


    def test_cold_import(self):
        import subprocess
        import sys
        for module in ('agent_tools', 'tool_errors', 'receipts', 'tool_registry'):
            subprocess.run([sys.executable, '-B', '-c', 'from reda.model import '+module],
                           cwd=Path(__file__).resolve().parents[1], check=True)


    def test_ir_evidence_and_verification(self):
        from reda.hardware_ir.facts import evidence_for, baseline, verify
        model = dict(**evidence_for({'a': '1'}), baseline=baseline([], ['drc']),
                     constraints=[], branches=[])
        self.assertEqual(verify(model, 'older')['status'], 'BLOCKED')
        report = verify(model, model['snapshot'])
        self.assertEqual(report['status'], 'UNVERIFIED')
        self.assertFalse(report['authorized'])
        self.assertEqual(baseline(['pins'], ['drc'])['status'], 'FAIL')


    def test_edit_does_not_close_foreign_session(self):
        from reda.ops import driver
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest/'pcb').mkdir()
            source = dest/'pcb'/'board.epcb2'
            source.write_bytes(b'board')
            other = dict(path=str(dest/'other.eprj3'), sessionId='foreign')
            with patch.object(driver, 'call', return_value=other) as cli:
                with self.assertRaises(ValueError):
                    driver._edit(Path('ours.eprj3'), 'R1', 1, 2, dest, source,
                                 {'components': {}}, driver.sha(source), None, None)
                self.assertEqual(cli.call_count, 1)


    def test_db_isolation_and_rollback(self):
        from reda.core.database import session
        import sqlite3
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'会话 #1.db'
            with session(path) as db:
                db.execute('CREATE TABLE state(x)')
                db.execute('INSERT INTO state VALUES (1)')
            with self.assertRaises(ValueError), session(path) as db:
                db.execute('INSERT INTO state VALUES (2)')
                raise ValueError('abort')
            with session(path, readonly=True) as db:
                self.assertEqual(db.execute('SELECT * FROM state').fetchall(), [(1,)])
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute('DELETE FROM state')
            with self.assertRaises(sqlite3.ProgrammingError):
                db.execute('SELECT 1')
            missing = path.with_name('missing.db')
            with self.assertRaises(sqlite3.OperationalError), session(missing, readonly=True):
                self.fail()
            self.assertFalse(missing.exists())


    def test_dependencies(self):
        from scripts.check_architecture import violations
        self.assertEqual(list(violations()), [])

    def test_skill_cache_only_reuses_identical_metadata(self):
        from reda.skill_engine import runtime
        metadata = dict(name='a', title='b', tags=[], description='first')
        runtime.index_terms.cache_clear()
        self.assertEqual(runtime.score('power', metadata), 0)
        runtime.score('second query', metadata)
        self.assertEqual(runtime.index_terms.cache_info().hits, 1)
        metadata['tags'].append('power')
        self.assertGreater(runtime.score('power', metadata), 0)
        self.assertEqual(runtime.index_terms.cache_info().misses, 2)
