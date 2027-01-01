import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.integrations.ngspice import SimulationError
from reda.model import agent_tools
from reda.simulation import analyses, circuit, models, report, runner, whitelist as netlist


CIRCUIT = {
    'title': 'divider',
    'elements': [
        {'name': 'V1', 'type': 'V', 'nodes': ['in', '0'], 'value': 5},
        {'name': 'R1', 'type': 'R', 'nodes': ['in', 'out'], 'value': 1000},
        {'name': 'R2', 'type': 'R', 'nodes': ['out', '0'], 'value': 1000},
    ],
}

MODEL = '.subckt divider a b\nR1 a b 1k\n.ends divider\n'


class SimulationBackendTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = root
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(root/'projects'),
                                     REDA_CONFIG_HOME=str(root/'config')))
        dashboard('create', 'example')
        self.project = root/'projects'/'example'

    # S-01 / S-03: runner and analysis parsing
    def test_analysis_whitelist_and_controlled_control_block(self):
        spec = analyses.normalize({'kind': 'tran', 'step': 1e-4, 'stop': 1e-2,
                                   'probes': ['v(out)'], 'measures': [{'name': 'vmax', 'kind': 'max', 'probe': 'v(out)'}]})
        deck = analyses.apply('* t\nV1 in 0 5\nR1 in out 1k\nR2 out 0 1k\n.end\n', spec)
        self.assertIn('.tran 0.0001 0.01', deck)
        self.assertIn('.meas tran vmax max v(out)', deck)
        self.assertIn('.control\nrun\nwrdata wave.txt v(out)\nquit\n.endc', deck)
        with self.assertRaisesRegex(SimulationError, '仅支持'):
            analyses.normalize({'kind': 'shell'})
        with self.assertRaisesRegex(SimulationError, 'probe'):
            analyses.normalize({'kind': 'tran', 'step': 1, 'stop': 2, 'probes': ['v(out); shell']})
        parsed = analyses.parse_log('vmax = 2.5e+00\nvout = 1.0\nError: timestep too small\n')
        self.assertEqual(parsed['measures']['vmax'], 2.5)
        self.assertTrue(parsed['errors'])
        wave = analyses.parse_wave('0 0\n1 2.5\n2 5\n')
        self.assertEqual(wave['rows'], 3)
        self.assertEqual(wave['summary'][1]['max'], 5.0)

    def test_runner_without_ngspice_is_unverified(self):
        with patch.object(runner, 'locate', side_effect=SimulationError('未找到 ngspice')):
            result = runner.run('* t\nR1 a 0 1k\n.end\n')
        self.assertEqual(result['status'], 'UNVERIFIED')
        self.assertIn('ngspice', result['reason'])

    # S-02: netlist whitelist
    def test_netlist_rejects_control_include_and_external_paths(self):
        ok = netlist.validate('* title\nV1 in 0 5\nR1 in out 1k\n.model D1 D(Is=1e-12)\n.end\n')
        self.assertEqual(ok['elements'], 2)
        for bad in ('.control\nshell id\n.endc\n', '.include C:/secret.cir\n',
                    'R1 a b ..\\x\n', '.lib /etc/passwd\n', 'V1 a 0 5\n.control run\n.endc\n'):
            with self.assertRaises(SimulationError):
                netlist.validate('* t\n' + bad)
        with self.assertRaises(SimulationError):
            netlist.validate('* t\n' + 'R1 a 0 1k\n' * (netlist.MAX_ELEMENTS + 1))

    # S-04: generate from structured circuit
    def test_circuit_generation_and_validation(self):
        body = circuit.generate(CIRCUIT)
        self.assertIn('R1 in out 1000', body)
        with self.assertRaisesRegex(SimulationError, '前缀'):
            circuit.generate({'elements': [{'name': 'R9', 'type': 'C', 'nodes': ['a', '0'], 'value': 1}]})
        with self.assertRaisesRegex(SimulationError, '节点'):
            circuit.generate({'elements': [{'name': 'R1', 'type': 'R', 'nodes': ['a;x', '0'], 'value': 1}]})
        built = circuit.build(self.project, dict(CIRCUIT, analysis={'kind': 'op'}))
        self.assertIn('R1 in out 1000', built['netlist'])

    # S-05: result files, evidence binding and stale detection
    def test_execute_records_evidence_and_marks_stale(self):
        def fake(executable, work, *, deck='netlist.cir', timeout=120):
            (work/'wave.txt').write_text('0 0\n1 2.5\n2 5\n', encoding='utf8')
            return dict(status='MEASURED', reason=None, log='vmax = 2.5e+00\n', returncode=0,
                        elapsed_ms=12, output_files=['wave.txt'], warnings=[])
        request = dict(CIRCUIT, analysis={'kind': 'tran', 'step': 1e-4, 'stop': 1e-2,
                                          'probes': ['v(out)'], 'measures': [{'name': 'vmax', 'kind': 'max', 'probe': 'v(out)'}]})
        with patch.object(runner, 'run_in_dir', side_effect=fake):
            result = report.execute(self.project, 'project', request)
        self.assertEqual(result['status'], 'MEASURED')
        self.assertEqual(result['metrics']['measures']['vmax'], 2.5)
        self.assertEqual(result['metrics']['waveform']['rows'], 3)
        folder = self.project/result['dir']
        for name in ('request.json', 'netlist.cir', 'run.log', 'result.json'):
            self.assertTrue((folder/name).is_file(), name)
        self.assertFalse(report.check(self.project, 'project', result['run_id'])['stale'])
        (folder/'netlist.cir').write_text('tampered', encoding='utf8')
        checked = report.check(self.project, 'project', result['run_id'])
        self.assertTrue(checked['stale'])
        self.assertIn('netlist.cir', checked['stale_files'])
        listed = report.list_runs(self.project)
        self.assertEqual(listed[0]['status'], 'STALE')
        read = report.read(self.project, 'project', result['run_id'], 'result.json')
        self.assertTrue(read['checked']['stale'])
        with self.assertRaises(ValueError):
            report.read(self.project, 'project', result['run_id'], '../request.json')
        with self.assertRaises(ValueError):
            report.read(self.project, 'project', '../x')

    def test_failed_and_missing_engine_are_recorded(self):
        with patch.object(runner, 'run_in_dir', side_effect=SimulationError('未找到 ngspice')):
            result = report.execute(self.project, 'project', dict(CIRCUIT, analysis={'kind': 'op'}))
        self.assertEqual(result['status'], 'UNVERIFIED')

    def test_file_request_binds_input_digest(self):
        path = self.project/'sim.json'
        path.write_text(json.dumps(dict(CIRCUIT, analysis={'kind': 'op'})), encoding='utf8')
        planned = report.plan(self.project, 'project', {'file': 'sim.json'})
        self.assertIn('sim.json', planned['inputs'])
        with self.assertRaises(ValueError):
            report.plan(self.project, 'project', {'file': '../outside.json'})

    def test_request_digest_matches_the_parsed_bytes_even_if_replaced(self):
        path = self.project/'sim.json'
        raw = ('\ufeff'+json.dumps(CIRCUIT)+'\r\n').encode('utf8')
        path.write_bytes(raw)
        decode = json.loads

        def replace_after_read(*args, **kwargs):
            data = decode(*args, **kwargs)
            path.write_bytes(b'{}')
            return data

        with patch('reda.core.jsonio.json.loads', side_effect=replace_after_read):
            request, inputs = report._load_request(self.project, 'sim.json')
        self.assertEqual(request, CIRCUIT)
        self.assertEqual(inputs, {'sim.json': hashlib.sha256(raw).hexdigest()})
        self.assertEqual(path.read_bytes(), b'{}')

    # S-07: model library and project override
    def test_model_library_import_resolve_and_tamper(self):
        imported = models.import_model(name='divider', text=MODEL, pins=['a', 'b'], license='MIT')
        self.assertEqual(imported['name'], 'divider')
        self.assertEqual([m['name'] for m in models.list_models()], ['divider'])
        resolved = models.resolve(self.project, 'divider')
        self.assertEqual(resolved['pins'], ['a', 'b'])
        with self.assertRaisesRegex(SimulationError, '引脚'):
            models.import_model(name='divider', text=MODEL, pins=['a'])
        built = circuit.build(self.project, {'circuit': CIRCUIT, 'models': ['divider'],
                                              'analysis': {'kind': 'op'}})
        self.assertIn('divider', built['model_texts'])
        self.assertIn('sim-models/divider.lib', built['models'][0]['source'])
        (models.root()/'divider.lib').write_text(MODEL + '* tampered\n', encoding='utf8')
        with self.assertRaisesRegex(SimulationError, '摘要'):
            models.resolve(self.project, 'divider')
        models.remove_model('divider')
        self.assertEqual(models.list_models(), [])

    def test_project_models_override_library(self):
        folder = self.project/'models'
        folder.mkdir()
        (folder/'divider.lib').write_text(MODEL.replace('1k', '2k'), encoding='utf8')
        resolved = models.resolve(self.project, 'divider')
        self.assertEqual(resolved['source'], 'models/divider.lib')
        self.assertIn('2k', resolved['text'])

    # S-06: dashboard, security and agent tools
    def test_simulation_input_and_model_names(self):
        for payload in ('[]', '{"file":"a","file":"b"}'):
            with self.assertRaises(ValueError):
                dashboard('sim_plan', 'example', 'project', payload)
        with self.assertRaises(SimulationError):
            models.resolve(self.project, '../divider')
        with self.assertRaises(SimulationError):
            models.import_model(text=MODEL.replace('divider', '../divider'))

    def test_dashboard_security_and_agent_tools(self):
        self.assertEqual(security.classify('sim_plan'), 'analysis')
        self.assertEqual(security.classify('sim_run'), 'project')
        self.assertEqual(security.classify('sim_status'), 'read')
        planned = dashboard('sim_plan', 'example', 'project', json.dumps(dict(CIRCUIT, analysis={'kind': 'op'})))
        self.assertEqual(planned['status'], 'PLANNED')
        self.assertIn('R1 in out 1000', planned['netlist'])
        def fake(executable, work, *, deck='netlist.cir', timeout=120):
            return dict(status='MEASURED', reason=None, log='', returncode=0, elapsed_ms=1,
                        output_files=[], warnings=[])
        with patch.object(runner, 'run_in_dir', side_effect=fake):
            result = dashboard('sim_run', 'example', 'project', json.dumps(dict(CIRCUIT, analysis={'kind': 'op'})))
        self.assertEqual(result['status'], 'MEASURED')
        listed = dashboard('sim_status', 'example', 'project', '')
        self.assertEqual(listed[0]['run_id'], result['run_id'])
        read = dashboard('sim_read', 'example', 'project', json.dumps({'run_id': result['run_id']}))
        self.assertEqual(read['result']['status'], 'MEASURED')
        security.manage(self.project, 'project', 'security_policy', dict(scope='agent', mode='auto'))
        self.assertIn('sim_plan', agent_tools.TOOLS)
        self.assertIn('sim_run', agent_tools.TOOLS)
        with patch.object(runner, 'run_in_dir', side_effect=fake):
            out = agent_tools.execute(self.project, 'project', 'sim_run', {'params': json.dumps(dict(CIRCUIT, analysis={'kind': 'op'}))}, None, None)
        self.assertEqual(out['status'], 'MEASURED')


if __name__ == '__main__':
    unittest.main()
