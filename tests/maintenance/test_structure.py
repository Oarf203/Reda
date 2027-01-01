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


    def test_graph_paths_and_components(self):
        from reda.core.graph import Groups, Partition, reachable, predecessors, path_to

        edges = {'a':[('b',1),('c',2)],'b':[('d',3)],'c':[('d',4)],'d':[('b',5)],'e':[]}
        paths = predecessors(['a'],edges.__getitem__,target='d')
        self.assertEqual(path_to(paths,'d'),[('b',1),('d',3)])
        self.assertEqual(path_to(paths,'a'),[])
        self.assertIsNone(path_to(paths,'e'))
        self.assertEqual(path_to(predecessors(['c','b'],edges.__getitem__),'d'),[('d',4)])
        links = {n:{v for v,_ in items} for n,items in edges.items()}
        self.assertEqual(reachable(links,links['a']),{'b','c','d'})
        self.assertEqual(reachable(links,links['d']),{'b','d'})
        partition = Partition(reversed(list(links)))
        for group in ([],['c'],['b','c'],['d','b']):
            partition.join(group)
        self.assertEqual(partition.groups(),[['a'],['b','c','d'],['e']])
        units = Groups(5)
        for i in range(4):
            units.join(i+1,i)
        self.assertEqual([units.root(i) for i in range(5)],[4]*5)

    def test_finite_json_without_round_trip(self):
        import math
        from reda.core import jsonio
        with patch.object(jsonio.json, 'dumps', side_effect=AssertionError):
            row = jsonio.parse_json(b'{"a":[1,2.0,1.79e308,-0.0]}')
        self.assertEqual([type(v) for v in row['a']],[int,float,float,float])
        self.assertEqual(math.copysign(1,row['a'][-1]),-1)
        for token in ('1e309','-1e309','Infinity','-Infinity','NaN'):
            with self.assertRaisesRegex(ValueError,'Out of range'):
                jsonio.parse_json('{"a":['+token+']}')
            with self.assertRaisesRegex(ValueError,'duplicate JSON key: a'):
                jsonio.parse_json('{"a":'+token+',"a":1}')

    def test_formula_bindings_preserve_literal_limits_and_isolation(self):
        from reda.core.expression import Formula, calculate
        program = Formula('x+y')
        values = {'x': 1.0, 'y': 2.0}
        self.assertEqual(calculate(program, variables=values), dict(value=3.0))
        with self.assertRaises(ValueError):
            calculate(program, variables={'y': 4.0})
        with self.assertRaises(ValueError):
            calculate(program, variables={'x': True, 'y': 1.0})
        for x in (0.0, -0.0, -3.5, 1.0e-12):
            for code in ['+'.join(['x']*n) for n in range(78,86)] + ['x'+' '*n for n in range(2034,2044)]:
                try:
                    original = calculate(f'x={x!r}\ny=2.0\n{code}')
                except ValueError as exc:
                    with self.assertRaises(ValueError) as bound:
                        calculate(Formula(code),variables=dict(x=x,y=2.0))
                    self.assertEqual(str(bound.exception), str(exc))
                else:
                    self.assertEqual(calculate(Formula(code),variables=dict(x=x,y=2.0)),original)

    def test_assessment_preserves_unknown_and_failure_precedence(self):
        from reda.core.contracts import assessment, reasons_for
        missed = reasons_for((True,'范围'), (False,'已核实'), (None,'无此项'), (1,'范围'))
        self.assertEqual(missed, ['范围','范围'])
        self.assertEqual(assessment([],[])['status'], 'PASS')
        self.assertEqual(assessment([],missed)['status'], 'UNVERIFIED')
        self.assertEqual(assessment(['电压'],missed,authorized=False),
                         dict(status='FAIL',failures=['电压'],unknown=missed,authorized=False))

    def test_tool_schema_is_per_call_and_follows_signature(self):
        from reda.model import tool_registry as r
        for name, spec in r.TOOLS.items():
            schema = r.parameters(name)
            fields = spec.fields.split()
            self.assertEqual(schema['required'],[f for f in fields if not f.endswith('?')],name)
            self.assertEqual(set(schema['properties']),{f.rstrip('?') for f in fields},name)
            self.assertFalse(schema['additionalProperties'],name)
        r.parameters('draw_native')['properties']['mode']['enum'].clear()
        self.assertEqual(r.parameters('draw_native')['properties']['mode']['enum'],['source','canvas'])
        for inputs in (['old'], ['new']):
            self.assertEqual(r.parameters('read_input',inputs)['properties']['file']['enum'],inputs)
        self.assertNotIn('enum',r.parameters('read_input')['properties']['file'])

    def test_local_policy_precedence(self):
        from reda.core import security
        names = [name for group in security._LOCAL.values() for name in group]
        self.assertEqual(len(names),len(set(names)))
        for name in names:
            self.assertIsNone(security.action_for(name), name)
        self.assertEqual(security.classify('check_handoff'),'read')
        self.assertEqual(security.classify('find_lessons'),'read')
        self.assertEqual(security.classify('check_missing_example'),'check')
        self.assertEqual(security.classify('missing_example'),'unknown')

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
        root = Path(__file__).resolve().parents[2]/'reda'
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
                           cwd=Path(__file__).resolve().parents[2], check=True)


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
