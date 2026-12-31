"""Portable inverter workflow regression. No hardware or live supplier data."""
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from reda import acceptance, planning, requirements
from reda.core.jsonio import load_json, store

TEXT = ('采用全桥拓扑 + 单极性SPWM + 数字PI闭环控制，通过优化开关损耗、导通损耗和辅助电源效率，'
        '实现48W输出时效率≥88%、负载调整率≤0.2%的逆变器。')
ROOT = Path(__file__).resolve().parents[2]


class Inverter(unittest.TestCase):
    def test_original(self):
        req = requirements.parse(TEXT)
        fields = req['fields']
        self.assertEqual(fields['output_w']['value'],48)
        self.assertEqual(fields['efficiency_pct']['operator'],'min')
        self.assertEqual(fields['regulation_pct']['value'],0.2)
        self.assertTrue(all(fields[k]['value'] for k in ('inverter','full_bridge','unipolar_spwm','digital_pi')))
        self.assertIn('逆变器',req['reference_search']['query'])
        self.assertFalse(req['unparsed'])
        criteria = acceptance.build(req)
        self.assertTrue(planning.build(req,criteria)['tasks'])
        self.assertIn('load_range',{q['field'] for q in criteria['questions']})
        self.assertNotIn('output_v',fields)

    def test_constraints(self):
        fields = requirements.parse('逆变器，输入20-24V，交流输出有效值12V，输出频率50Hz，开关频率20kHz，THD≤3%')['fields']
        self.assertEqual([fields[k]['value'] for k in ('input_v','output_v','output_hz','switch_hz','thd_pct')],
                         [[20,24],12,50,20000,3])
        self.assertTrue(requirements.parse('逆变器，效率≥101%')['conflicts'])
        self.assertNotIn('efficiency_pct',requirements.parse('逆变器，辅助电源效率90%')['fields'])

    def demo(self):
        return load_json(ROOT/'examples/inverter48/demo.json')

    def test_spice_accuracy(self):
        from reda.inverter import spice
        result = spice.crosscheck(self.demo())
        if result.get('reason','').startswith('未安装'):
            self.skipTest('requires ngspice')
        self.assertEqual(result['status'],'PASS',result)
        self.assertLess(result['delta_pct'],0.05)

    def test_dead_ticks(self):
        from reda.inverter.control import tuning
        self.assertEqual(tuning(self.demo())['dead_ticks'],24)

    def test_mcu_feedback_and_fault_budget(self):
        from reda.inverter import study,firmware
        mcu = dict(target='host-80MHz',clock_hz=80000000,period_ticks=4000,dead_ticks=24,
                   adc_tick=10,adc_ticks=32,guard_ticks=4,break_ticks=40,max_trip_ns=500,latched=True)
        spec = dict(self.demo(),mcu=mcu,cycles=4)
        checks = study(spec)['checks']
        self.assertEqual(checks['mcu_host']['status'],'PASS')
        self.assertEqual(checks['mcu_host']['break_ns'],500)
        first = checks['sweep']['points'][0]['history'][0]
        self.assertNotEqual(first['feedback_v'],first['rms_v'])
        self.assertEqual(checks['firmware']['status'],'UNVERIFIED')
        self.assertEqual(checks['bench']['status'],'UNVERIFIED')
        for change in (dict(period_ticks=2000),dict(clock_hz=1),dict(adc_ticks=100),dict(dead_ticks=23),
                       dict(latched=False),dict(break_ticks=41)):
            self.assertEqual(firmware.timing(dict(spec,mcu=dict(mcu,**change)))['status'],'FAIL')
        self.assertEqual(study(dict(spec,mcu=dict(mcu,latched=False)))['checks']['sweep']['status'],'BLOCKED')
        with self.assertRaises(ValueError):
            firmware.timing(dict(spec,mcu=dict(mcu,adc_tick=True)))

    def test_legs(self):
        from reda.inverter.bridge import identify
        from reda.checks.topology import Circuit
        nets = [('V','A'),('A','0'),('V','B'),('B','0')]
        pins = {'Q'+str(i):{'1':a,'2':'gate'+str(i),'3':b} for i,(a,b) in enumerate(nets)}
        parts = {k:dict(pin_names={'1':'D','2':'G','3':'S'}) for k in pins}
        self.assertEqual(identify(parts,pins)['status'],'PASS')
        c = Circuit(parts,[(ref,p,n) for ref,v in pins.items() for p,n in v.items()])
        self.assertIn('full_bridge',[b['kind'] for b in c.branches])
        pins['Q2']['2']='gate1'
        self.assertFalse(identify(parts,pins)['bridges'])

    def test_converters(self):
        from reda.inverter.bridge import identify
        def stage(pinmap):
            parts = {r:dict(pin_names={pin:pin for pin in p}) for r,p in pinmap.items()}
            return [x['kind'] for x in identify(parts,pinmap)['converters']]
        switch = {'D':'VIN','G':'DRIVE','S':'X'}
        self.assertEqual(stage(dict(Q1=switch,D1=dict(A='GND',K='X'),L1=dict(a='X',b='OUT'))),['buck'])
        switch = {'D':'X','G':'DRIVE','S':'GND'}
        self.assertEqual(stage(dict(Q1=switch,D1=dict(A='X',K='OUT'),L1=dict(a='X',b='VIN'))),['boost'])
        t = {'P+':'VIN','P-':'X','S+':'RET','S-':'A'}
        self.assertEqual(stage(dict(Q1=switch,D1=dict(A='A',K='OUT'),T1=t)),['flyback'])

    def test_limits(self):
        from reda.inverter import loss,control
        s = self.demo()
        r = loss.compare(s)
        self.assertAlmostEqual(r['loss_limit_w'],6.545454545)
        self.assertEqual(r['selected'],'DEMO-A')
        self.assertIsNone(loss.compare(dict(s,drivers=[dict(s['drivers'][0],source_a=0.1)]))['selected'])
        self.assertIsNone(loss.compare(dict(s,inductors=[dict(s['inductors'][0],isat_a=2)]))['selected'])
        self.assertEqual(r['rows'][1]['status'],'FAIL')
        self.assertFalse(loss.compare(dict(s,aux_w=10))['selected'])
        self.assertFalse(control.tuning(dict(s,kp=2))['pi_model_stable'])
        pr = control.tuning(dict(s,pr=dict(kp=0.01,kr=2,bandwidth_hz=2)))['pr']
        self.assertTrue(pr['stable'])
        self.assertAlmostEqual(sum(pr['b'])/sum(pr['a']),0.01)
        with self.assertRaises(ValueError):
            control.parameters(dict(s,dead_ns=5000))
        with self.assertRaises(ValueError):
            control.parameters(dict(s,loads=[0.2,0.3]))
        with self.assertRaises(ValueError):
            control.parameters(dict(s,bus_v=[10]))
        with self.assertRaises(ValueError):
            control.parameters(dict(s,kp=float('nan')))
        self.assertEqual(control.update(s,200,0,0.8),(s['limit'],0))

    def test_wave(self):
        from reda.inverter import control
        s = self.demo()
        n,d = control.parameters(s)
        for j in range(n):
            q = control.intervals(s['ticks'],d,s['limit']*math.sin(2*math.pi*j/n))
            for on,off,lon,loff in q:
                self.assertEqual((on-loff,lon-off),(d,d))
            self.assertEqual(sum(t[1]-t[0] for t in control.segments(q,s['ticks'])),s['ticks'])
        r = control.spectrum([math.sin(i*math.pi/100)+0.03*math.sin(3*i*math.pi/100) for i in range(200)])
        self.assertAlmostEqual(r['thd_2_15_pct'],3)

    def test_record(self):
        from reda.inverter.measure import evaluate
        s = dict(self.demo(),example=False)
        record = dict(schema='reda.inverter.measurements.v1',revision='abc',kind='bench',instrument='synthetic',
                      sample='test',operator='fixture',date='2026-01-01',aux_included=True,steady_true_rms=True,
                      power_error_w=0.01,voltage_error_v=0.001,points=[
                          dict(load=k,bus_v=b,out_w=48*k,in_w=54*k,rms_v=12,thd_pct=1,hotspot_c=55)
                          for b in s['bus_v'] for k in s['loads']])
        def check():
            return evaluate(s,record,'abc')['status']
        self.assertEqual(check(),'PASS')
        self.assertEqual(evaluate(s,record,'stale')['status'],'BLOCKED')
        self.assertEqual(evaluate(self.demo(),record,'abc')['status'],'UNVERIFIED')
        record['points'][0]['rms_v']=12.024
        self.assertEqual(check(),'UNVERIFIED')
        record['points'][0]['rms_v']=12.025
        self.assertEqual(check(),'FAIL')
        record['points'][0]['rms_v']=12
        record['points'][-1]['in_w']=55
        self.assertEqual(check(),'FAIL')
        record['points'].pop()
        self.assertEqual(check(),'UNVERIFIED')

    @unittest.skipUnless(shutil.which('gcc'),'requires C compiler')
    def test_firmware(self):
        from reda.inverter.firmware import render
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        src = root/'test.c'
        src.write_text(render(self.demo())+"""
int main(void) {
    PI p={0};
    reda_rms(&p,12,24,0);
    for(int i=0;i<COUNT;i++) {
        Frame q=reda_pwm(&p,0);
        if (!q.enable || q.a.hi_on-q.a.lo_off!=DEAD || q.b.lo_on-q.b.hi_off!=DEAD) return 1;
        if(q.a.hi_off-q.a.hi_on+q.b.hi_off-q.b.hi_on+2*DEAD!=PERIOD) return 2;
    }
    if (reda_pwm(&p,1).enable || reda_pwm(&p,0).enable) return 3;
    return 0;
}
""",encoding='ascii')
        exe = root/'check.exe'
        subprocess.run(['gcc','-std=c99','-Wall','-Werror',str(src),'-lm','-o',str(exe)],check=True,timeout=30)
        subprocess.run([str(exe)],check=True,timeout=5)

    def test_dashboard(self):
        from reda.application import run
        from reda.pipeline import stages
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'cfg'),REDA_PROJECTS=str(root)))
        p = root/'demo'
        stages.init(p)
        self.assertAlmostEqual(run(p,'plan',dict(text=TEXT))['power_budget']['loss_limit_w'],48/0.88-48)
        r = run(p,'inverter',dict(file='@demo'))
        self.assertEqual(r['status'],'UNVERIFIED')
        self.assertEqual(r['checks']['sweep']['status'],'PASS')
        self.assertFalse(r['authorized'])
        self.assertEqual(len(r['checks']['sweep']['points']),6)
        self.assertEqual([p['status'] for p in r['checks']['sweep']['lc_corners']],['PASS']*4)
        with self.assertRaises(ValueError):
            run(p,'inverter',dict(file='../outside.json'))

    def test_layout_rules(self):
        from importlib.util import find_spec
        if not find_spec('shapely'):
            self.skipTest('requires PCB geometry')
        from tests.pcb.test_pcb import fixture
        from reda.inverter.bridge import layout
        from reda.hardware_ir import read
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (root/'board').mkdir()
        store(root/'board/test.eprj3',dict(format='folder'))
        nets = ['V','GND','A','B','GA','GA2','GB','GB2','VS']
        points = [('Q'+str(i),50+60*i,50,nets[i]) for i in range(4)]
        points += [('R'+str(i),30,100+i*10,nets[i]) for i in range(4,9)]
        lines = [('LINE',dict(startX=30,endX=130,startY=20+i*10,endY=20+i*10,width=6,
                             layerId=1,netName=net)) for i,net in enumerate(nets)]
        lines[-1][1].update(startY=49,endY=49)
        (root/'board/main.epcb2').write_text(fixture(points,lines),encoding='utf8')
        ir = read(root,'board/test.eprj3')
        b = dict(refs=['Q0','Q1','Q2','Q3'],rails=nets[:2],outputs=nets[2:4],gates=nets[4:8])
        result = layout(root,ir,b,dict(min_width_mil=10,max_gate_mil=60,max_pair_mil=35,
                                       sense_nets=['VS'],sense_gap_mil=10))
        self.assertEqual(result['status'],'FAIL')
        self.assertEqual({p['op'] for p in result['advice']},{'cluster','shorten','separate','widen'})
