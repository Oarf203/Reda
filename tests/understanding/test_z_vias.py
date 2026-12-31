"""Only physical candidates. Never infer connectivity from a drill hit."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tests.understanding.test_z_native import board, stream
from reda.understanding.native import read
from reda.understanding import service


class ViaAnchors(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.row=dict(centerX=100,centerY=-100,viaType='NORMAL',holeDiameter=12,viaDiameter=24,netName='N')

    def test_stream_replacement_and_bad_diameter(self):
        path=self.root/'example.epru'
        path.write_bytes(board()+stream(('VIA','v',self.row),('VIA','d',self.row),('VIA','d',None)))
        data=service.analyze([path])
        self.assertEqual(len(data['vias']),1,data['issues'])
        self.assertEqual(data['vias'][0]['drill'],0.3048)
        self.assertFalse(data['release'])
        path.write_bytes(board()+stream(('VIA','v',dict(self.row,holeDiameter=24))))
        self.assertEqual(read(path)['status'],'unknown')

    def test_kicad_and_legacy(self):
        k=self.root/'example.kicad_pcb'
        k.write_text('(kicad_pcb (net 1 "N") (via (at 1 2)(size 0.8)(drill 0.4)(layers "F.Cu" "B.Cu")(net 1)))')
        result=read(k)
        self.assertTrue(result['vias'],result['issues'])
        self.assertEqual(result['vias'][0]['y'],-2)
        legacy=self.root/'example.epcb'
        legacy.write_text('["DOCTYPE","PCB"]\n["VIA","a",0,"N","",30,10,12,24,0]\n')
        result=read(legacy)
        self.assertTrue(result['vias'],result['issues'])
        self.assertEqual(result['vias'][0]['diameter'],0.6096)

    def test_ocr_quota_does_not_discard_lines(self):
        try:
            from PIL import Image,ImageDraw
        except ImportError:
            self.skipTest('requires Pillow')
        from reda.understanding.raster_input import _Invalid
        image=Image.new('RGB',(120,50),'white')
        ImageDraw.Draw(image).line((10,25,110,25),fill='black')
        path=self.root/'dense.png'
        image.save(path)
        with patch('reda.understanding.raster_ocr.recognize',side_effect=_Invalid('字符过多')):
            result=service.analyze([path],ocr=True)
        self.assertTrue(result['segments'],result['issues'])
        self.assertFalse(result['release'])
