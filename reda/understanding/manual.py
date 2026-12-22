"""Z21–23: local manual retrieval. A hit is a locator, never an engineering rule."""
import hashlib
import math
from pathlib import Path
import re
import unicodedata

from reda.checks import datasheet
from reda.core.security import checkpoint


def tokens(text):
    return set(re.findall(r'[a-z0-9][a-z0-9.+_-]*|[\u4e00-\u9fff]',unicodedata.normalize('NFKC',text).casefold()))


def colqwen(directory):
    """Explicit local opt-in. Only the fixed architecture and local safetensors."""
    path = Path(directory).resolve(strict=True)
    if not path.is_dir() or not any(path.glob('*.safetensors')):
        raise ValueError('请选择完整本机 ColQwen2 safetensors 权重目录')
    try:
        from colpali_engine.models import ColQwen2, ColQwen2Processor
        import torch
    except ImportError as exc:
        raise ValueError('本地视觉检索插件不可用，请安装兼容的 colpali-engine 和 torch') from exc
    model = ColQwen2.from_pretrained(str(path),local_files_only=True,use_safetensors=True,
                                     trust_remote_code=False).eval()
    processor = ColQwen2Processor.from_pretrained(str(path),local_files_only=True,trust_remote_code=False)

    def rank(query, pages):
        with torch.inference_mode():
            q = model(**processor.process_queries([query]))
            scores = []
            for p in pages:
                checkpoint()
                im = p.to_image(resolution=max(1,min(144,int(1100*72/max(p.width,p.height))))).original
                v = model(**processor.process_images([im.convert('RGB')]))
                scores.append(float(processor.score_multi_vector(q,v)[0][0]))
            return scores
    return rank


def search(path, query, *, visual=None, limit=5):
    import pdfplumber
    terms = tokens(query)
    if not terms or len(query)>240 or type(limit)!=int or not 1<=limit<=10:
        raise ValueError('请指定手册检索词（1–240 字符）及 1–10 条结果')
    if path.stat().st_size > 100*1024**2:
        raise ValueError('手册过大，请分卷')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    hits, issues = [], []
    with pdfplumber.open(path) as pdf:
        if not 1<=len(pdf.pages)<=400:
            raise ValueError('手册页数超出 1–400 页，请分卷')
        for page in pdf.pages:
            checkpoint()
            text = page.extract_text() or ''
            lines = text.splitlines()
            overlap = terms & tokens(text)
            excerpts = [l[:240] for l in lines if terms & tokens(l)]
            captions = [l[:180] for l in lines if re.search(
                r'figure\s*\d|图\s*\d|pin (?:assign|config)|land pattern|mechanical|封装|引脚',l,re.I)]
            hits.append(dict(page=page.page_number, matched=sorted(overlap),text=excerpts[:3],
                captions=captions[:6],lexical=len(overlap)/len(terms),sha256=digest,status='unknown'))
            if hasattr(page,'close'):
                page.close()
        order = sorted(range(len(hits)),key=lambda i:-hits[i]['lexical'])
        for r,i in enumerate(order):
            hits[i]['score'] = 1/(60+r) if hits[i]['lexical'] else 0
        if visual is not None:
            # The adapter never supplies document contents, citations or verification status.
            pool = order[:min(24,len(order))]
            if len(pool)<len(order):
                issues.append('视觉复排只覆盖前 24 页候选，其余页未视觉核对')
            pages = [pdf.pages[i] for i in pool]
            if any(max(p.width,p.height)>8000 for p in pages):
                raise ValueError('图页超出视觉渲染范围')
            scores = visual(query,pages)
            if len(scores)!=len(pool) or any(type(s) not in (int,float) or not math.isfinite(s) for s in scores):
                raise ValueError('视觉检索结果无效')
            for r,(_,i) in enumerate(sorted(zip(scores,pool),key=lambda p:-p[0])):
                hits[i]['score']+=1/(60+r)
                hits[i]['visual_rank']=r+1
        hits=sorted((h for h in hits if h['score']),key=lambda h:-h['score'])[:limit]
    if not hits:
        issues.append('未命中，需核对完整料号或扫描页')
    else:
        rows = datasheet.extract(path,engine='off',pages=[h['page'] for h in hits])
        if rows['sha256']!=digest:
            raise ValueError('手册在读取期间变化')
        for hit in hits:
            hit['regions'] = [r for r in rows['records'] if r['page']==hit['page']
                              and ('bbox' in r or r['kind'] in ('pin','recommended','application'))][:80]
    return dict(hits=hits,sha256=digest,issues=issues,method='retrieval_only',authorized=False)


def compare(part, pins, expected, digest):
    """Compare one scoped, human-transcribed table. Never sign off its authenticity."""
    if (not isinstance(expected,dict) or expected.get('sha256')!=digest
            or type(expected.get('page'))!=int or expected['page']<1 or not expected.get('revision')
            or not expected.get('mpn') or part.get('mpn')!=expected['mpn']):
        raise ValueError('核对表需绑定同版手册摘要、页码、修订号和完整料号')
    tests=[]
    def check(name,a,b,equal):
        missing=a is None or a=='' or b is None or b==''
        status='unknown' if missing else ('supported' if equal(a,b) else 'refuted')
        tests.append(dict(field=name,actual=a,expected=b,status=status))
    check('footprint',part.get('footprint'),expected.get('footprint'),lambda a,b:a==b)
    index={}
    for p in pins:
        if p.get('ref')==part['ref'] and p.get('name'):
            index.setdefault(str(p['pin']),set()).add(p['name'])
    spec=expected.get('pins',{})
    if not isinstance(spec,dict) or not all(isinstance(v,str) and v for v in spec.values()):
        raise ValueError('引脚定义应为编号到功能的映射')
    for pin in sorted(set(index)|set(spec)):
        check('pin.'+pin,sorted(index[pin]) if pin in index else None,spec.get(pin),lambda a,b:a==[b])
    if not spec:
        check('pins',None,None,None)
    def within(a,b):
        if (not isinstance(a,list) or not isinstance(b,list) or len(a)!=2 or len(b)!=2
                or not all(type(v) in (float,int) and math.isfinite(v) for v in a+b)
                or b[0]>b[1] or a[0]>a[1]):
            raise ValueError('尺寸和工作条件要求有序有限区间')
        return b[0]<=a[0]<=a[1]<=b[1]
    for field in ('width_mm','length_mm','supply_v','temperature_c'):
        check(field,part.get(field),expected.get(field),within)
    return dict(tests=tests,scope='transcribed_table_only',sha256=digest,page=expected['page'],
                revision=expected['revision'],authorized=False)
