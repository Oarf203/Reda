"""AN-06. First-segment labels observed on saved Source wires, in editor coordinates."""
import unittest
from copy import deepcopy

from reda.schematic import layout, review, semantics
from reda.model.catalog_design import expand_rows
from tests.eda.test_an_passives import circuit,devices


class Labels(unittest.TestCase):
    def test_long_cross_sheet_name_needs_actual_clearance(self):
        from tests.eda.test_t_schematic import fixture,component
        ir,geometry,boxes = fixture()
        net = 'VREF_ADC_SENSE'
        ir['components'] = {ref:component(net) for ref in (*geometry,'U4')}
        intent = {ref+'.1':net for ref in ir['components']}
        ir['nets'] = {net:list(intent)}
        ports = semantics.port_index(ir,[list(geometry),['U4']])
        self.assertEqual(ports[net]['scope'],'project')
        with self.assertRaisesRegex(ValueError,'标签遮挡'):
            layout.route(ir,geometry,boxes,native_labels=True)
        for factor in (1.5,2):
            placed = {ref:dict(row,pins=[dict(p,x=p['x']*factor,y=p['y']*factor) for p in row['pins']])
                      for ref,row in geometry.items()}
            space = {ref:[n*factor for n in box] for ref,box in boxes.items()}
            paths,nc = layout.route(ir,placed,space,native_labels=True)
            check = review.planned(ir,intent,placed,space,paths,nc,ports,native_labels=True)
            self.assertEqual((check['labels'],check['pins'],check['crossings']),(len(paths),3,0))
            self.assertTrue(any(explicit for _,_,explicit in paths))

    def test_midpoint_is_of_first_segment_only_and_only_for_source(self):
        for a,b,c,midpoint in [([8,0],[3,0],[3,45],(5.5,0)),([0,-7],[0,4],[1,4],(0,-1.5))]:
            self.assertEqual(layout.label_point([a,b,c],False,True),midpoint)
            self.assertEqual(layout.label_point([a,b,c],True,True),tuple(b))
            self.assertEqual(layout.label_point([a,b,c],True,False),tuple(b))
            self.assertIsNone(layout.label_point([a,b,c],False,False))

    def test_adc_local_repair_and_canvas_keep_intent_and_all_other_wires(self):
        data = expand_rows(circuit(),{'q':dict(devices=devices(),conflicts=[])})
        ir = semantics.compile_design(data,None)
        boxes = dict(J1=[540,935,580,985],C1=[530,761.5,570,778.5],C2=[770,761.5,810,778.5],
                     R1=[100,976,140,984],R2=[320,976,360,984],R3=[760,976,800,984],R4=[980,976,1020,984])
        geometry = {}
        intent = {}
        for ref,(x,y,u,v) in boxes.items():
            ir['components'][ref].update(locked=True,x=x,y=y)
            pins = []
            for n,net in ir['components'][ref]['pins'].items():
                intent[ref+'.'+n] = net
                left = ref=='J1' or n=='1'
                py = 985-10*int(n) if ref=='J1' else (y+v)/2
                pins.append(dict(pinNumber=n,pinName=n,x=x if left else u,y=py,side='left' if left else 'right'))
            geometry[ref] = dict(pins=pins)
        frozen = deepcopy((ir,geometry,boxes))
        ports = semantics.port_index(ir,[list(geometry)])
        canvas,nc = layout.route(ir,geometry,boxes)
        self.assertEqual(review.planned(ir,intent,geometry,boxes,canvas,nc,ports)['labels'],13)
        with self.assertRaisesRegex(ValueError,'标签遮挡 A'):
            review.planned(ir,intent,geometry,boxes,canvas,nc,ports,native_labels=True)
        source,marks = layout.route(ir,geometry,boxes,native_labels=True)
        check = review.planned(ir,intent,geometry,boxes,source,marks,ports,native_labels=True)
        self.assertEqual((check['pins'],check['crossings']),(16,0))
        self.assertEqual(check['labels'],len(source))
        self.assertEqual([r for r in canvas if r[0]!='A'],[r for r in source if r[0]!='A'])
        self.assertEqual(marks,nc)
        self.assertEqual(frozen,(ir,geometry,boxes))
