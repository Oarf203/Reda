"""共享制造夹具。只在测试的临时项目内合成双面板、飞针、孔位和物料表。"""
import json
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZipInfo


BOM = ('Quantity\tDesignator\tFootprint\tComment\tSupplier Part\tManufacturer Part\tValue\n'
       '2\tZ7,Z8\tZ-2\t备选型号\tSHOP-12\tM-2\t22R\n')
PNP = ('Layer\tMid X\tRef Y\tDesignator\tFootprint\tRotation\tMid Y\tRef X\tValue\n'
       'B\t55mm\t5.080mm\tZ7\tZ-2\t-90\t33mm\t2.540mm\t22R\n'
       'T\t55mm\t2.540mm\tZ8\tZ-2\t360\t33mm\t5.080mm\t22R\n')
HEAD = '%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.55*%\nG54D10*\n'
DRILL = (';孔位\nM48\nMETRIC,LZ,0000.00000\nT01C0.508\n%\nG05\nG90\n'
         'T01\nX5.080Y2.54\nM30\n')


def probe():
    return dict(lengthUnit='mil', components=dict(rows=[[1, 'Z7', 'B', 100, 200, 270],
                                                       [2, 'Z8', 'T', 200, 100, 0]]),
                pins=dict(fields=['PIN_NO', 'PIN_NAME', 'PIN_X', 'PIN_Y', 'LAYER', 'PIN_TYPE',
                                  'NET_NAME', 'PAD_SHAPE', 'HOLE_SIZE'],
                          rows=[[1, 'Z7_A', 110, 200, 'B', 'SMD', 'BUS', 'R', 0],
                                [2, 'Z7_A', 90, 200, 'B', 'SMD', 'BUS', 'R', 0],
                                [3, 'Z8_1', 200, 100, 'T', 'DIP', 'BUS', 'C', 20],
                                [4, 'Z8_1', 200, 100, 'T', 'DIP', 'BUS', 'C', 20],
                                [5, 'PAD90', 1, 1, 'T', 'SMD', 'BUS', 'C', 0]]))


def board():
    return {'copper.gtl': HEAD + 'X508000Y254000D03*M02*',
            'copper.gbl': HEAD + 'X279400Y508000D03*X228600D03*X508000Y254000D03*M02*',
            'board.gko': HEAD + 'X0Y0D02*X0Y900000D01*X900000Y0D01*X0Y0D01*M02*',
            'holes.drl': DRILL, 'FlyingProbeTesting.json': json.dumps(probe())}


def _archive(path, members):
    # 显式 ZipInfo 使时间戳固定，不受测试跨秒重建夹具影响。
    with ZipFile(path, 'w') as stream:
        for name, data in members.items():
            stream.writestr(ZipInfo(name), data)


def _spreadsheet(path, text):
    ns = 'http://schemas.openxmlformats.org'
    rel = ns + '/officeDocument/2006/relationships'
    main = ns + '/spreadsheetml/2006/main'
    mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml'
    rows = []
    for i, line in enumerate(text.splitlines(), 1):
        cells = ''.join(f'<c r="{chr(65+j)}{i}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
                        for j, value in enumerate(line.split('\t')))
        rows.append(f'<row r="{i}">{cells}</row>')

    def link(kind, target):
        return (f'<Relationships xmlns="{ns}/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{rel}/{kind}" Target="{target}"/></Relationships>')

    _archive(path, {
        '[Content_Types].xml': (
            f'<Types xmlns="{ns}/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{mime}.sheet.main+xml"/>'
            f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{mime}.worksheet+xml"/></Types>'),
        '_rels/.rels': link('officeDocument', 'xl/workbook.xml'),
        'xl/_rels/workbook.xml.rels': link('worksheet', 'worksheets/sheet1.xml'),
        'xl/workbook.xml': (f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
                            '<sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>'),
        'xl/worksheets/sheet1.xml': f'<worksheet xmlns="{main}"><sheetData>{"".join(rows)}</sheetData></worksheet>',
    })


def write_fabrication(project, *, gerber='fab.zip', bom='bom.csv', pnp='pnp.csv'):
    """生成或重建可复核的三份文件，返回可直接写入 checks/fabrication.json 的字典。"""
    project = Path(project)
    files = dict(gerber=gerber, bom=bom, pnp=pnp)
    if len(set(files.values())) != 3 or any(Path(v).name != v for v in files.values()):
        raise ValueError('测试夹具需要三个不同的文件名')
    _archive(project / gerber, board())
    for filename, content in ((bom, BOM), (pnp, PNP)):
        path = project / filename
        if path.suffix.lower() == '.xlsx':
            _spreadsheet(path, content)
        else:
            path.write_bytes(content.encode('utf-16'))
    return files
