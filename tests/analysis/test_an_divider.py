"""AN-01. Reference endpoints were solved separately with node current balance."""
import json
import math
import unittest
from copy import deepcopy

from reda.checks import study
from reda.model import stage_tools, tool_registry
from reda.pipeline import evidence, shared
from tests.agent import test_agent_runtime


def dual():
    def channel(target, upper, lower, cap):
        return dict(target=target, upper=[*upper,1], lower=[*lower,1], cap=[cap,'100 nF',10],
                    effective_nf=[80,120], load_ohm=[100000,None])
    return dict(model='divider', source='ADC spec v1', rail='VDD', ground='GND', supply_v=[3.135,3.465],
                limits=dict(error_pct=2.5, settling_us=1000, current_ma=3),
                channels=dict(A=channel('1/3',('R1','2 kΩ'),('R2','1k'),'C1'),
                              B=channel('2/3',('R3','1k'),('R4','2k'),'C2')))


class Divider(unittest.TestCase):
    def test_exact_endpoints_and_extrema(self):
        data = dual()
        original = deepcopy(data)
        result = study.sweep(data)
        self.assertEqual(original,data)
        self.assertEqual((result['status'],result['cases'],result['failed']),('PASS',512,0))
        self.assertFalse(result['authorized'])
        self.assertIn('未实测',result['scope'])
        self.assertEqual(result['channels']['A']['target'],'1/3')
        for net,expected in [('A',(-1.980133,1.337793)),('B',(-1.328838,0.664452))]:
            point = result['channels'][net]
            for actual,target in zip(point['error_pct'],expected,strict=True):
                self.assertAlmostEqual(actual,target,places=5)
        self.assertAlmostEqual(result['settling_us'],372.097751,places=5)
        self.assertAlmostEqual(result['current_ma'],2.352457,places=5)
        self.assertEqual(result['worst']['current_ma']['supply_v'],3.465)
        self.assertEqual(result['worst']['A.min']['R1'],2020)
        self.assertEqual(result['worst']['A.min']['A.load_ohm'],100000)
        self.assertEqual(result['worst_error'],dict(channel='A',upper=['R1',2020],lower=['R2',990],
                         load_ohm=100000,error_pct=result['channels']['A']['error_pct'][0]))
        self.assertIsNone(result['worst']['A.max']['A.load_ohm'])
        slow = result['worst']['settling_us']
        self.assertEqual(slow[data['channels'][slow['channel']]['cap'][0]],120)

    def test_counterexamples_and_revision(self):
        base = study.sweep(dual())
        for factor,reason in [(10,'settling_us'),(0.5,'current_ma')]:
            data = dual()
            for c in data['channels'].values():
                for k in ('upper','lower'):
                    c[k][1] = str(factor*(2000 if '2' in c[k][1] else 1000))+'Ω'
            result = study.sweep(data)
            self.assertEqual(result['status'],'FAIL')
            self.assertIn(reason,result['violations'])
            self.assertNotEqual(result['revision'],base['revision'])
        data = dual()
        a = data['channels']['A']
        a['upper'],a['lower'] = a['lower'],a['upper']
        self.assertEqual(study.sweep(data)['failed'],512)
        for key,value in [('effective_nf',[80,120000]),('load_ohm',[1000,None])]:
            data = dual()
            data['channels']['A'][key] = value
            result = study.sweep(data)
            self.assertGreater(result['failed'],0)
            self.assertNotEqual(result['revision'],base['revision'])

    def test_incomplete_ambiguous_and_unbounded_inputs(self):
        for key,val in [('target',0.33),('target','0.33'),('target','1/0'),('upper',['R2','2k',1]),
                        ('upper',['R1','2nF',1]),('cap',['C1','100nF',True]),('load_ohm',[None,100]),
                        ('load_ohm',[0,None]),('effective_nf',[80,float('inf')]),('branch',{})]:
            data = dual()
            data['channels']['A'][key] = val
            with self.subTest(key=key,val=val), self.assertRaises(ValueError):
                study.sweep(data)
        data = dual()
        del data['channels']['A']['effective_nf']
        with self.assertRaisesRegex(ValueError,'effective_nf'):
            study.sweep(data)

    def test_single_fixed_channel_and_strict_time_limit(self):
        data = dual()
        del data['channels']['B']
        c = data['channels']['A']
        c.update(load_ohm=[None,None],effective_nf=[100,100])
        c['upper'][2] = c['lower'][2] = 0
        data['supply_v'] = [3.3,3.3]
        result = study.sweep(data)
        self.assertEqual(result['cases'],1)
        self.assertAlmostEqual(result['channels']['A']['output_v'][0],1.1)
        data['limits']['settling_us'] = result['settling_us']
        self.assertEqual(study.sweep(data)['status'],'FAIL')

    def test_inclusive_error_limit_at_exact_equality_and_one_step_below(self):
        data = dual()
        del data['channels']['B']
        c = data['channels']['A']
        c.update(target='1/2',load_ohm=[None,None],effective_nf=[100,100])
        # Identical arms at opposite tolerance endpoints have exactly ±tol % error.
        for tol in (0.01,0.1,0.2,0.5,1,2,5,10):
            with self.subTest(tol=tol):
                c.update(upper=['R1','1.001kΩ',tol],lower=['R2','1001Ω',tol])
                data['limits']['error_pct'] = tol
                result = study.sweep(data)
                self.assertEqual(result['channels']['A']['error_pct'],[-tol,tol])
                self.assertEqual((result['status'],result['cases'],result['failed']),('PASS',8,0))
                data['limits']['error_pct'] = math.nextafter(tol,0)
                result = study.sweep(data)
                self.assertEqual((result['failed'],result['violations']),(4,['A.error_pct']))

    def test_inclusive_total_current_limit_and_strict_settling_boundary(self):
        data = dual()
        data['supply_v'] = [3.3,3.3]
        for c in data['channels'].values():
            c.update(target='1/2',load_ohm=[None,None],effective_nf=[100,100])
            for key in ('upper','lower'):
                c[key][1:] = ['125Ω',0]
        # Each 250-ohm branch draws exactly 13.2 mA.
        data['limits']['current_ma'] = 26.4
        result = study.sweep(data)
        self.assertEqual((result['status'],result['current_ma']),('PASS',26.4))
        json.dumps(result,allow_nan=False)
        data['limits']['current_ma'] = math.nextafter(26.4,0)
        self.assertEqual(study.sweep(data)['violations'],['current_ma'])
        data['limits'].update(current_ma=26.4,settling_us=result['settling_us'])
        self.assertEqual(study.sweep(data)['violations'],['settling_us'])
        data['limits']['settling_us'] = math.nextafter(result['settling_us'],math.inf)
        self.assertEqual(study.sweep(data)['status'],'PASS')

    def test_loaded_current_repeating_decimal_cannot_round_down_to_pass(self):
        data = dual()
        del data['channels']['B']
        data['supply_v'] = [1,1]
        # 2k in parallel with 2k plus the upper 2k draws exactly 1/3 mA.
        data['channels']['A'].update(upper=['R1','2k',0],lower=['R2','2k',0],
                                     load_ohm=[2000,2000],effective_nf=[100,100])
        data['limits']['current_ma'] = 0.3333333333333333
        result = study.sweep(data)
        self.assertEqual(result['channels']['A']['error_pct'],[0,0])
        self.assertEqual((result['failed'],result['violations']),(1,['current_ma']))
        data['limits']['current_ma'] = math.nextafter(1/3,math.inf)
        self.assertEqual(study.sweep(data)['status'],'PASS')

    def test_three_channels_and_shared_reference_at_the_endpoint_limit(self):
        from itertools import product
        from reda.model.receipts import _compact
        data = dual()
        data['channels']['SENSE'] = dict(target='1/2',upper=['R5','1k',1],lower=['R6','1k',1],
                                         cap=['C3','10nF',5],effective_nf=[7,12],load_ohm=[100000,None])
        result = study.sweep(data)
        # Independently combine the lower resistor and the load, then sum rail currents.
        def peak(upper,lower):
            return max(3465/(u+(d*load/(d+load) if load else d)) for u,d,load in product(
                (upper*.99,upper*1.01),(lower*.99,lower*1.01),(100000,None)))
        self.assertAlmostEqual(result['current_ma'],peak(2000,1000)+peak(1000,2000)+peak(1000,1000))
        self.assertEqual(result['cases'],8192)
        self.assertEqual(result['violations'],['current_ma'])
        receipt = _compact(result,'engineering_sweep')
        self.assertEqual(set(receipt['channels']),set(data['channels']))
        self.assertEqual(receipt['status'],'FAIL')
        data['channels']['EXTRA'] = data['channels']['SENSE']
        with self.assertRaisesRegex(ValueError,'1–3'):
            study.sweep(data)


class Research(unittest.TestCase):
    setUp, run_calls, call = (getattr(test_agent_runtime.RuntimeTests,k) for k in ('setUp','run_calls','call'))

    def test_tool_scope_is_read_only_and_stage_specific(self):
        args = dict(params=json.dumps(dual()))
        self.assertIn('engineering_sweep',stage_tools.catalog('P1')['tools'])
        self.assertNotIn('engineering_sweep',stage_tools.catalog('P5')['tools'])
        self.assertEqual(tool_registry.TOOLS['engineering_sweep'].action,'analysis')
        result = stage_tools.execute(self.project,'P1','engineering_sweep',args)
        self.assertEqual(result['cases'],512)
        self.assertEqual(result['revision'],self.call('engineering_sweep',**args)['revision'])

    def test_handoff_rechecks_machine_generated_numbers_and_stale_inputs(self):
        value = '复核独立分压支路。\n@divider '+json.dumps(dual(),ensure_ascii=False)
        shared.operate(self.project,'P1','publish_record',dict(key='REFS',value=value,evidence='spec v1'))
        path = self.project/evidence.REPORT
        original = path.read_text(encoding='utf8')
        self.assertIn('372.097751',original)
        self.assertIn('R1 为 2020 Ω，R2 为 990 Ω',original)
        self.assertIn('1/3',original)
        self.assertIn('未实测',original)
        self.assertEqual(evidence.research_state(self.project,'template')['status'],'passed')
        for old,new in [('372.097751','0.372098'),('100000','20000'),('1/3','1/9')]:
            path.write_text(original.replace(old,new,1),encoding='utf8')
            self.assertEqual(evidence.research_state(self.project,'template')['status'],'blocked')
        for body in (original+original,original+'@divider {}\n',original.split('### 独立分压')[0],
                     original.replace('reda-divider','reda-divider-v2'),original.rstrip()+'修改摘要'):
            path.write_text(body,encoding='utf8')
            self.assertEqual(evidence.research_state(self.project,'template')['status'],'blocked')

    def test_policy_checked_before_reading_report_for_design(self):
        from unittest.mock import patch
        from reda.core import security
        from reda.pipeline.prerequisites import current_divider
        shared.operate(self.project,'P1','publish_record',
                       dict(key='REFS',value='@divider '+json.dumps(dual()),evidence='spec'))
        with security.session(self.project,'P4'),patch.object(security,'denied_actions',return_value={'read'}), \
                patch.object(evidence,'read_review_body') as read,self.assertRaises(security.AccessDenied):
            current_divider(self.project)
        read.assert_not_called()

    def test_failed_candidate_does_not_handoff(self):
        data = dual()
        data['limits']['current_ma'] = 1
        shared.operate(self.project,'P1','publish_record',
                       dict(key='REFS',value='@divider '+json.dumps(data),evidence='test'))
        self.assertEqual(evidence.research_state(self.project,'template')['status'],'blocked')
        self.assertIn('未通过',(self.project/evidence.REPORT).read_text(encoding='utf8'))
