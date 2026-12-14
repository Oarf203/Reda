"""Read local PDFs as evidence. Never treat a candidate as a verified rule."""
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata

from reda.core.jsonio import mapping, load_json


SECTIONS = {
    'absolute': r'absolute maximum|绝对最大|极限参数',
    'recommended': r'recommended (?:operating|working)|推荐工作|建议工作',
    'pin': r'pin (?:functions?|definitions?|descriptions?|assignments?)|引脚(?:功能|定义|描述|说明)',
    'thermal': r'thermal (?:information|metrics|characteristics)|热阻|热特性',
    'timing': r'timing requirements|switching characteristics|时序|开关特性',
    'electrical': r'electrical characteristics|电气特性|电性能',
    'esd': r'ESD ratings|静电放电',
    'layout': r'layout (?:guidelines?|example|recommendations?)|布局|布线',
    'application': r'typical application|application (?:and|information)|典型应用|应用电路',
    'curve': r'typical characteristics|典型特性|特性曲线',
}
HEADERS = {'MIN':'min','MAX':'max','TYP':'typ','TYPICAL':'typ','VALUE':'value',
           '最小':'min','最小值':'min','最大':'max','最大值':'max','典型':'typ','典型值':'typ',
           '单位':'unit','UNIT':'unit','UNITS':'unit','数值':'value'}
UNITS = {'V':('V',1),'mV':('V',1e-3),'μV':('V',1e-6),'uV':('V',1e-6),
         'A':('A',1),'mA':('A',1e-3),'μA':('A',1e-6),'uA':('A',1e-6),
         'nA':('A',1e-9),'pA':('A',1e-12),'W':('W',1),'mW':('W',.001),
         'Ω':('Ω',1),'kΩ':('Ω',1000),'MΩ':('Ω',1e6),'°C':('°C',1),'°C/W':('°C/W',1),
         'Hz':('Hz',1),'kHz':('Hz',1e3),'MHz':('Hz',1e6),'s':('s',1),'ms':('s',1e-3),
         'μs':('s',1e-6),'us':('s',1e-6),'ns':('s',1e-9),'pF':('F',1e-12),
         'nF':('F',1e-9),'μF':('F',1e-6),'uF':('F',1e-6),'F':('F',1),'%':('%',1)}
NUMBER = re.compile(r'[+-]?(?:\d{1,12}(?:\.\d{1,12})?|\.\d{1,12})')
SIGNAL = re.compile(r'\b(?:supply voltage|power supply voltage|supply-voltage|operating voltage|VCC|VDD)\b|电源电压|供电电压',re.I)
LINE = re.compile(r'\d\s*(?:[μumnpkM]?[VAWFsΩ]|°C|[kM]?Hz)\b|must\b|should\b|required\b|'
                  r'capacitor|resistor|decoupl|bypass|V[IOL][HL]|必须|应当|禁止|电容|电阻|时序|图\s*\d|figure\s+\d',re.I)


def _clean(text):
    return ' '.join(unicodedata.normalize('NFKC',text or '').replace('−','-').replace('–','-').split())


def _section(line):
    if len(line)>175 or '....' in line:
        return None
    return next((kind for kind, pattern in SECTIONS.items() if re.search(pattern,line,re.I)),None)


def _numbers(row, columns, unit):
    """Some PDF rules span multiple numeric columns. Do not guess missing slots."""
    indices = list(columns)
    tokens = [row[i].split() for i in indices]
    flattened = sum(tokens, [])
    if not flattened or unit not in UNITS or not all(NUMBER.fullmatch(t) for t in flattened):
        return {}
    if len(flattened)==len(indices):
        pairs = zip(columns.values(),flattened)
    else:
        return {}
    base, scale = UNITS[unit]
    return dict(unit=base, **{key:float(v)*scale for key,v in pairs})


def _table_rows(rows, section):
    if not rows or not rows[0]:
        return
    headers = [_clean(c).upper().rstrip('.') for c in rows[0]]
    if section == 'pin' or headers[0] in ('PIN','引脚','PIN NAME'):
        for i,raw in enumerate(rows[1:],1):
            cells = [_clean(v) for v in raw]
            if len(cells)<2 or not cells[0] or not any(re.search(r'\d',c) for c in cells[1:]):
                continue
            pin = cells[1] if re.fullmatch(r'[A-Z]?\d{1,4}',cells[1]) and len(cells)<=4 else ''
            if re.fullmatch(r'\d{1,4}',cells[0]) and len(cells)<=4:
                pin, name = cells[0], cells[1]
            else:
                name = cells[0].replace(' ','')
            yield i,dict(kind='pin',name=name,pin=pin,grade='B' if pin else 'C',raw=cells)
        return
    labels = [HEADERS.get(c) for c in headers]
    numbers = {i:key for i,key in enumerate(labels) if key and key!='unit'}
    if not numbers or 'unit' not in labels or len(set(numbers.values()))!=len(numbers):
        return
    first, unit_index = min(numbers), labels.index('unit')
    previous = ['']*len(headers)
    for i,raw in enumerate(rows[1:],1):
        if len(raw)!=len(headers):
            continue
        cells = [_clean(v) for v in raw]
        for j, value in enumerate(raw):
            if j not in numbers and value is None:
                cells[j] = previous[j]
        previous = cells
        name = ' | '.join(v for v in cells[:first] if v)
        unit = cells[unit_index]
        values = _numbers(cells,numbers,unit)
        grade = 'B' if values and name and section!='unknown' else 'C'
        if 'min' in values and values['min']>values.get('max',float('inf')):
            grade = 'C'
        yield i,dict(kind=section, name=name, grade=grade, raw=raw, cells=cells,
                     headers=headers, values=values)


def _ocr(page, engine):
    if engine=='off':
        return ''
    tool = shutil.which('tesseract')
    if engine=='tesseract' or (engine=='auto' and tool):
        if not tool:
            raise ValueError('未找到 Tesseract')
        args = [tool,'stdin','stdout','--psm','6']
    elif shutil.which('powershell.exe'):
        args = ['powershell.exe','-NoProfile','-NonInteractive','-File',
                str(Path(__file__).with_name('ocr.ps1'))]
    else:
        raise ValueError('未找到本机 OCR 引擎')
    image = page.to_image(resolution=min(210,round(3000*72/max(page.width,page.height)))).original
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/'scan.png'
        image.save(path)
        if args[1]=='stdin':
            data = path.read_bytes()
        else:
            args.append(str(path))
            data = None
        proc = subprocess.run(args,input=data,capture_output=True,timeout=45,check=True)
        return proc.stdout.decode('utf-8',errors='replace')


def _page_rows(page, engine):
    text = page.extract_text() or ''
    if engine in ('windows','tesseract') or len(re.sub(r'\s','',text))<32 or (page.images and len(text)<110):
        scan = _ocr(page,engine)
        if scan:
            return scan,True,[]
    return text,False,page.find_tables()


def _extract_page(page, engine):
    text, scanned, tables = _page_rows(page,engine)
    rows, sections = [], set()
    lines = [_clean(line) for line in text.splitlines()]
    if not scanned:
        for n,t in enumerate(tables,1):
            if len(t.columns)<2 or len(t.rows)<2 or t.bbox[1]<=page.bbox[1]:
                continue
            above = page.crop((page.bbox[0],page.bbox[1],page.bbox[2],t.bbox[1])).extract_text()
            before = [_clean(v) for v in above.splitlines()]
            index = next((i for i in reversed(range(max(0,len(before)-6),len(before))) if _section(before[i])),None)
            title = before[index] if index is not None else ''
            section = _section(title) or 'unknown'
            context = before[index:][-6:] if index is not None else before[-3:]
            for j,record in _table_rows(t.extract(),section):
                rows.append(dict(record,id=f'p{page.page_number}t{n}r{j}',title=title,
                                 context=context,bbox=[round(x,2) for x in t.rows[j].bbox]))
    section, title = 'unknown',''
    for i,line in enumerate(lines):
        key = _section(line)
        if key:
            section, title = key,line
            sections.add(key)
        if not line or '....' in line:
            continue
        if LINE.search(line) or key or re.match(r'^\(\d+\)',line) or scanned:
            rows.append(dict(id=f'p{page.page_number}l{i+1}',kind=section,grade='C',title=title,
                             text=line,context=lines[max(i-1,0):i+2]))
    for row in rows:
        row.update(page=page.page_number,method='ocr' if scanned else 'pdf')
    return rows,dict(page=page.page_number,method='ocr' if scanned else 'pdf',characters=len(text),
                     sections=sorted(sections),images=len(page.images),records=len(rows),
                     notes=[v for v in lines if re.match(r'^\(\d+\)',v)])


def extract(path, engine='auto', pages=None):
    try:
        import pdfplumber
    except ImportError as exc:
        raise ValueError('请安装 requirements-datasheet.txt 中的依赖') from exc
    path = Path(path)
    if path.stat().st_size > 100*1024**2:
        raise ValueError('PDF 超过 100 MiB，请拆分后检查')
    data = path.read_bytes()
    if not data.startswith(b'%PDF-'):
        raise ValueError('文件没有 PDF 标识')
    result = dict(file=path.name,sha256=hashlib.sha256(data).hexdigest(),pages=[],records=[],warnings=[])
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as exc:
        raise ValueError('无法打开 PDF，请检查文件或加密状态') from exc
    with pdf:
        try:
            count = len(pdf.pages)
        except Exception as exc:
            raise ValueError('无法读取 PDF 页目录') from exc
        if not 0<count<=2000 or (pages and any(p<1 or p>count for p in pages)):
            raise ValueError('PDF 页码无效或超过 2000 页')
        result['page_count'] = count
        for page in pdf.pages:
            if pages and page.page_number not in pages:
                continue
            try:
                rows, summary = _extract_page(page,engine)
                result['pages'].append(summary)
                result['records'].extend(rows)
                if not summary['characters'] or not rows:
                    result['warnings'].append(f'第 {page.page_number} 页未提取到约束')
            except Exception as exc:
                result['warnings'].append(f'第 {page.page_number} 页解析失败：{type(exc).__name__} {str(exc)[:120]}')
            finally:
                page.close()
    result['counts'] = dict(Counter(r['kind'] for r in result['records']))
    result['coverage'] = {key:result['counts'].get(key,0) for key in SECTIONS}
    result['missing_sections'] = [key for key,count in result['coverage'].items() if not count]
    return result


def approve(report, review):
    """Verify the user's explicit selection against a fresh PDF extraction."""
    review = mapping(review,'review')
    if review.get('sha256') != report['sha256'] or review.get('confirmed') is not True:
        raise ValueError('缺少人工确认或 PDF 已变更')
    model, reviewer = review.get('model'),review.get('reviewer')
    if not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9./+_-]{1,79}',model):
        raise ValueError('请填写完整器件型号')
    if not isinstance(reviewer,str) or not reviewer.strip():
        raise ValueError('缺少复核人')
    by_id = {r['id']:r for r in report['records'] if r['grade']=='B' and r['method']=='pdf'}
    try:
        voltage, pos, neg = (by_id[review[k]] for k in ('range','positive','negative'))
    except (KeyError,TypeError) as exc:
        raise ValueError('请选择有明确表格证据的电压行及供电脚') from exc
    v = voltage.get('values',{})
    if (voltage['kind']!='recommended' or v.get('unit')!='V' or 'min' not in v or 'max' not in v
            or not 0<v['min']<v['max'] or not SIGNAL.search(voltage.get('name',''))
            or re.search(r'input (?:high|low)|output voltage|ripple|threshold|logic level|纹波|阈值',
                         voltage['name'],re.I)):
        raise ValueError('仅允许推荐工作条件中的明确供电范围')
    if (pos['kind']!='pin' or neg['kind']!='pin' or pos['pin']==neg['pin']
            or pos['id'].split('r')[0]!=neg['id'].split('r')[0]
            or pos['name'].upper() not in ('VDD','VCC','V+','VIN','VS+','AVDD','VBAT')
            or neg['name'].upper() not in ('GND','VSS','V-','VS-','AGND','PGND')):
        raise ValueError('供电脚极性或封装表不一致')
    for field in (voltage['name'],pos['title']):
        variants = re.findall(r'\b[A-Z]{2,}\d{3,}[A-Z0-9]*\b', field.upper())
        if variants and not any(model.upper().startswith(key) for key in variants):
            raise ValueError('选取的表格与复核料号不匹配')
    ids = ','.join(r['id'] for r in (voltage,pos,neg))
    source = f"{report['file']} {report['sha256']} {ids} 复核 {reviewer}"
    return {model.upper():dict(positive=pos['pin'],negative=neg['pin'],supply_v=[v['min'],v['max']],source=source)}


def manual_file(folder, review):
    filename = mapping(review,'manual').get('file')
    if not isinstance(filename,str) or not re.fullmatch(r'[^/\\:\x00]+\.pdf',filename,re.I):
        raise ValueError('手册必须是同目录 PDF 文件名')
    path = folder/filename
    if path.resolve()!=path.absolute() or not path.is_file():
        raise ValueError('手册不存在或路径含链接')
    if path.stat().st_size>100*1024**2:
        raise ValueError('PDF 超过 100 MiB，请拆分后检查')
    return path


def resolve_profile(profile, folder, register=None):
    """Resolve only explicit sibling manuals. The project index pins their hashes."""
    profile = dict(mapping(profile,'profile'))
    manuals = profile.pop('manuals',[])
    if not isinstance(manuals,list) or len(manuals)>64:
        raise ValueError('manuals 必须为不超过 64 条的列表')
    if not manuals:
        return profile
    from reda.checks.electrical import _builtin
    specs = profile.setdefault('datasheets',{})
    if not isinstance(specs,dict):
        raise ValueError('datasheets 必须为对象')
    specs = profile['datasheets'] = dict(specs)
    for review in manuals:
        path = manual_file(folder, review)
        pages = set()
        for key in ('range','positive','negative'):
            record = review.get(key)
            match = re.fullmatch(r'p(\d{1,4})t\d+r\d+',record) if isinstance(record,str) else None
            if not match:
                raise ValueError(f'{key} 必须指定原文表格行')
            pages.add(int(match[1]))
        report = extract(path,engine='off',pages=pages)
        verified = approve(report,review)
        model,rule = next(iter(verified.items()))
        builtin = _builtin(model)
        if builtin and any(builtin[k]!=rule[k] for k in ('positive','negative','supply_v')):
            raise ValueError(f'{model} 手册与内置规则不一致')
        if model in specs:
            raise ValueError(f'{model} 重复的手册规则')
        if register:
            register(path,report['sha256'])
        if not builtin:
            specs.update(verified)
    return profile


def check(path, query='', engine='auto', pages=None, review=None):
    result = extract(path,engine,pages)
    if review:
        result['datasheets'] = approve(result, load_json(review))
        result['grade'] = 'A'
    if query:
        result['records'] = [row for row in result['records']
                             if query.casefold() in json.dumps(row,ensure_ascii=False).casefold()]
    result.update(check='datasheet',status='pass' if result['records'] else 'unverified')
    return result
