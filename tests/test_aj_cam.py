"""The supported native CAM subset rejects ambiguous tools, groups and layers."""
from importlib.util import find_spec
from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

CAM=bool(find_spec('shapely') and find_spec('numpy'))
if CAM:
    from reda.pcb.autoboard import cam
    from reda.pcb.autoboard.plot_reader import ROUND_RECT,drills,parse_plot


@unittest.skipUnless(CAM,'install requirements-pcb.txt')
class CamTests(unittest.TestCase):
    def test_footprint_dimensions_on_every_layer_and_machined_slot(self):
        from shapely.geometry import box
        mm=cam.MM
        pad=dict(num='1',centerX=0,centerY=0,plated=True,
                 defaultPad=dict(padType='RECT',width=2/mm,height=1.2/mm),
                 hole=dict(holeType='SLOT',width=1.2/mm,height=.6/mm))
        design=SimpleNamespace(path='source',model={'components':{'J1':{'footprint':'fp'}}},
                               pads={'J1.1':SimpleNamespace(through=True)})
        poses={'J1':(5,4,0)}
        plated=[((4.7,4),(5.3,4),.6)]
        layers={key:{'Pad':[box(4,3.4,6,4.6)]} for key in cam.COPPER}
        with patch.object(cam.dfm,'extras',return_value=({'fp':{'pad1':pad}},)):
            cam.compare_footprints(design,poses,layers,plated,[])
            for drill in [((4.7,4),(5.3,4),.55),((4.75,4),(5.25,4),.6),((5,3.7),(5,4.3),.6)]:
                with self.assertRaisesRegex(ValueError,'PTH J1.1'):
                    cam.compare_footprints(design,poses,layers,[drill],[])
            layers['G2']['Pad']=[box(4.05,3.4,5.95,4.6)]
            with self.assertRaisesRegex(ValueError,'G2 J1.1'):
                cam.compare_footprints(design,poses,layers,plated,[])

    def test_roundrect_requires_known_macro_and_rectangular_corners(self):
        raw=('\n'.join(['%FSLAX45Y45*%','%MOMM*%',ROUND_RECT,
                         '%ADD10RoundRect,0.1X-0.5X0.4X0.5X0.4*%','G75*',
                         'G04 Pad Start*','G54D10*','G01X500000Y500000D03*','G04 Pad End*','M02*']))
        pad,=parse_plot(raw)['Pad']
        self.assertAlmostEqual(pad.bounds[0],4.45)
        self.assertAlmostEqual(pad.bounds[3],5.45)
        broken=[raw.replace(ROUND_RECT,''),raw.replace('$1','$3',1),raw.replace('X0.5X','X0.3X'),
                raw.replace('G75*','M02*'),raw.replace('G75*','%ADD11R,1X-1*%'),
                raw.replace('G54D10*','G54D11*'),raw.replace('D03*','D01*'),
                raw.replace('Pad End','Via End'),raw.replace('G01X','G02X'),
                raw.replace('G75*','G04 ignore*M02*'),raw.replace('G75*','%MOMM*%')]
        for n,s in enumerate(broken):
            with self.subTest(n=n),self.assertRaises(ValueError):parse_plot(s)

    def test_drill_recognizes_slots_and_fails_on_ambiguous_tools(self):
        raw='M48\nMETRIC,LZ,0000.00000\nT01C0.300\n%\nG05\nG90\nT01\nX4.0Y5.0G85X4.0Y6.0\nM30'
        self.assertEqual(drills(raw),[((4,5),(4,6),.3)])
        for wrong in [raw.replace('T01C','T01C0.400\nT01C'),raw.replace('0.300','0.000'),
                      raw.replace('G05','M30'),raw.replace('G90','G91'),raw.replace('%','T01')]:
            with self.subTest(wrong=wrong),self.assertRaises(ValueError):drills(wrong)

    def test_unknown_layers_rejected_before_geometry(self):
        for name in ('inner.G3','inner.g3','BottomPaste.GBP','extra.DRL','nested/path.GTL'):
            raw=BytesIO()
            with ZipFile(raw,'w') as z:z.writestr(name,'')
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'extra plot layer|drill layer'):
                cam.read_data(raw)

    def test_ipc_must_match_input_and_be_complete(self):
        header='P  UNITS  CUST 0\n'
        row='327'+'SIG'.ljust(14)+'   '+'U1'.ljust(6)+'-'+'3'.ljust(4)+' X100Y100X0\n'
        pins={'U1.3':'SIG'}
        self.assertEqual(list(cam.ipc_points(header+row+'999',pins))[0][:2],('U1.3','SIG'))
        for content in ('',row+row,row.replace('SIG','BAD'),row.replace('U1','U2')):
            with self.subTest(row=content),self.assertRaises(ValueError):
                list(cam.ipc_points(header+content+'999',pins))
