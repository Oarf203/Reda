"""Z series: one read-only analysis, host-owned source identities, no engineering writes."""
from pathlib import Path
from time import perf_counter

from reda.core.jsonio import load_json
from reda.core.security import checkpoint
from . import sources, semantics
from .governance import Review, Session

MEDIA = {'vector','raster','sina'}


def logical(pins):
    """Collapse repeated physical pads ONLY when the pin assignments agree."""
    out, seen = [], set()
    for p in pins:
        key = tuple(p.get(k) for k in ('ref','pin','net','nc'))
        if key not in seen:
            seen.add(key)
            out.append({k:p[k] for k in ('ref','pin','net','nc') if k in p})
    return out


def _graph(data, session):
    from .topology import reconstruct
    graph={k:data[k] for k in ('segments','junctions','labels','buses','ports') if k in data}
    pins=data.get('pins',[])
    graph['pins']=[p for p in pins if p.get('ref') and p.get('pin') and p.get('point') is not None]
    if len(pins)!=len(graph['pins']):
        data['issues'].append('存在未绑定引脚，拓扑仅覆盖绑定对象')
    result=session.compute('topology',graph,lambda:reconstruct(graph))
    data['topology']=result
    data['issues'].extend(result.get('issues',[]))
    data['pin_candidates']=pins
    data['pins']=result.get('pins',[])


def _read(kind, path, options):
    if kind=='native':
        from .native import read
        return read(path)
    if kind=='vector':
        from .vector import read
        return read(path)
    if kind=='raster':
        from .raster import read
        return read(path,**options)
    if kind=='enet':
        return sources.enet(path)
    if kind=='mechanical':
        return sources.mechanical(path)
    raise ValueError('没有对应解析器')


def _cross(first, second, review):
    from .topology import compare
    a,b = first['data'],second['data']
    ids = [first['id'],second['id']]
    result=dict(sources=ids)
    if a.get('parts') and b.get('parts'):
        diff = result['parts'] = sources.compare_parts(a['parts'],b['parts'])
        wrong = diff['differences'] or diff['missing'] or diff['extra']
        review.add('位号及已提供属性','reference_set',ids,
                   f"共同位号 {diff['matched']}；仅左 {len(diff['missing'])}，仅右 {len(diff['extra'])}，属性差异 {len(diff['differences'])}",
                   status='refuted' if wrong else ('supported' if diff['matched'] else 'unknown'),
                   action='compare_design_sources')
    if a.get('pins') and b.get('pins'):
        check=result['pin_map']=compare(logical(a['pins']),logical(b['pins']))
        errors=check['difference_count']
        mismatch=check['merges'] or check['splits'] or any(
            d['code']!='UNKNOWN_NET' for d in check['differences'])
        incomplete=any(s['kind'] in MEDIA or s['data'].get('status') in ('unknown','partial')
                       for s in (first,second))
        if incomplete:
            mismatch=check['merges'] or check['splits'] or any(
                d['code']=='NET_MISMATCH' for d in check['differences'])
        status='refuted' if mismatch else ('unknown' if errors or check['issues'] or incomplete else 'supported')
        review.add('引脚网络表示一致性','pin_map_diff',ids,
                   f"差异或未决 {errors}，合并 {len(check['merges'])}，拆分 {len(check['splits'])}",
                   status=status,action='verify_pin_mapping',impact=4)
    if a.get('segments') and b.get('segments'):
        fit=result['alignment']=sources.alignment(a['segments'],b['segments'])
        ok=fit and fit['unique'] and fit['matched']==fit['original']==fit['observed']
        note=(f"参考标定后匹配 {fit['matched']}/{fit['original']}，非盲测；不代表网络正确"
              if fit else '多页、退化或比例不兼容，不自动配准')
        review.add('线段几何','calibrated_bag_match',ids,note,
                   status='supported' if ok else 'unknown',action='resolve_junction')
        if ok and first['kind']=='native' and second['kind'] in MEDIA:
            overlay=result['overlay']=sources.witness(a,b,fit)
            crossed=[r for r in overlay['junctions'] if r['reference']=='do_not_join']
            if crossed:
                review.add('异网交叉','native_wire_names',ids,
                           f'原生网络声明反对合并 {len(crossed)} 处交叉，仅用于本次标定对照',
                           status='supported',action='resolve_junction')
    if len(result)==1:
        review.add('跨文件对齐','missing_join',ids,'没有可交叉定位的对象')
    return result


def _describe(review, item):
    sid, kind, data = item['id'],item['kind'],item['data']
    count={key:len(data.get(key,[])) for key in ('parts','pins','segments','tracks','vias')}
    note='位号 {parts} · 引脚/焊盘 {pins} · 图线 {segments} · 走线 {tracks} · 过孔 {vias}'.format(**count)
    observed = any(count.values())
    review.add(item['name'],'object_count',[sid],note,status='supported' if observed else 'unknown',
               action='inspect_source_format')
    if data.get('issues'):
        review.add(item['name'],'parser_scope',[sid],'；'.join(map(str,data['issues'][:3]))[:500],
                   action='zoom_and_reocr' if kind=='raster' else 'compare_design_sources',impact=2)
    if kind in MEDIA:
        method='vlm_proposal_unverified' if kind=='sina' else 'graph_reconstruction_heuristic'
        review.add(item['name'],method,[sid],'图元、连接点和标签为候选，需核对独立网表',
                   action='resolve_junction' if count['segments'] else 'detect_symbol',impact=3)


def analyze(paths, *, manual=None, query='', region=None, mode='schematic', ocr=False, budget=6,
            session=None, visual=None, sina=None, checks=None):
    """Explicit source selection. All design inputs compared to ONE primary, never silently merged."""
    started = perf_counter()
    if type(budget)!=int or not 0<=budget<=100 or type(ocr)!=bool or mode not in ('schematic','pcb'):
        raise ValueError('实验预算 0–100，仅支持原理图或 PCB 照片')
    session = session if session is not None else Session()
    before=(session.computed,session.reused)
    entries=[(Path(p),sources.identify(Path(p))) for p in paths]
    images=[p for p,k in entries if k=='raster']
    if (region is not None or sina) and len(images)!=1:
        raise ValueError('局部识图或离线候选包需指定唯一图像')
    if manual:
        if not query or Path(manual).suffix.lower()!='.pdf':
            raise ValueError('手册须为 PDF 并指定检索词')
        entries.append((Path(manual),'manual'))
    elif checks or visual or query:
        raise ValueError('请指定手册')
    for path,kind in ((sina,'sina'),(checks,'checks')):
        if path:
            if Path(path).suffix.lower()!='.json':
                raise ValueError('请提供 JSON 证据文件')
            entries.append((Path(path),kind))
    meta=sources.inventory(entries)
    if len({s['sha256'] for s in meta})!=len(meta):
        raise ValueError('请勿重复选择同一份资料')
    review=Review(meta)
    items, fab, issues, outcomes = [], [], [], []
    opt=dict(mode=mode,ocr=ocr,region=region)
    manual_result=None
    for (path,kind),src in zip(entries,meta):
        checkpoint()
        if kind=='fabrication':
            fab.append((path,src['id']))
            continue
        if kind=='checks':
            continue
        if kind=='manual':
            from . import manual as handbook
            manual_result=handbook.search(path,query,visual=visual)
            review.add(query,'retrieval_only',[src['id']],f"检索命中 {len(manual_result['hits'])} 页，复核料号、版次及适用范围",
                       action='retrieve_datasheet_figure')
            issues.extend(manual_result['issues'])
            continue
        if kind=='sina':
            from .raster import adapt_sina
            data=adapt_sina(images[0],load_json(path),enabled=True,region=region)
        else:
            params=opt if kind=='raster' else {}
            data=session.compute('read',[src,params],lambda:_read(kind,path,params))
        data.setdefault('issues',[])
        if kind in MEDIA and data.get('segments') and not (kind=='raster' and mode=='pcb'):
            _graph(data,session)
        elif kind=='native' and data.get('segments'):
            from .topology import reconstruct
            page={k:data.get(k,[]) for k in ('segments','labels','junctions')}
            page['pins']=[p for p in data.get('pins',[]) if p.get('point') is not None]
            data['topology']=session.compute('native_topology',page,lambda:reconstruct(page))
            if page['pins'] and not any(p.get('net') for p in data['pins']):
                data['pins']=data['topology']['pins']
        item=dict(**src,data=data)
        items.append(item)
        _describe(review,item)
        issues.extend(f"{src['name']}：{r}" for r in data['issues'])
    designs=[r for r in items if r['kind']!='mechanical']
    # Explicit PCB > netlist > reconstructed figure. Don't leak answers into blind parsing.
    designs.sort(key=lambda s:(s['kind'] in MEDIA,not bool(s['data'].get('tracks')),
                               not bool(s['data'].get('pins')),not bool(s['data'].get('parts'))))
    primary=designs[0] if designs else None
    if primary:
        outcomes=[_cross(primary,other,review) for other in designs[1:]]
    base=primary['data'] if primary else {}
    refs=[primary['id']] if primary else []
    manufacturing=None
    if fab:
        from .fabrication import audit
        trusted=primary and primary['kind']=='native'
        manufacturing=audit([p for p,_ in fab],base.get('parts',[]) if trusted else [],
                            base.get('pins',[]) if trusted else [])
        fab_ids=[sid for _,sid in fab]
        issues.extend(manufacturing['issues'])
        review.add('制造资料','physical_witnesses',fab_ids+(refs if trusted else []),
                   '；'.join(map(str,manufacturing['issues'][:3]))[:500] or '仅在已覆盖的制造文件范围内进行比对，需复核原生 DRC',
                   status={'fail':'refuted','pass':'supported'}.get(manufacturing['status'],'unknown'),
                   action='verify_physical_connectivity',impact=4)
        if not primary:
            base=manufacturing
            refs=fab_ids
    parts,pins,tracks=(base.get(k,[]) for k in ('parts','pins','tracks'))
    if checks:
        expected=load_json(checks)
        if not isinstance(expected,dict) or not isinstance(expected.get('ref'),str):
            raise ValueError('手册核对表缺少目标位号')
        matches=[p for p in parts if p['ref']==expected['ref']]
        if len(matches)!=1 or expected.get('page') not in {h['page'] for h in manual_result['hits']}:
            raise ValueError('需指定唯一位号与命中页')
        table=handbook.compare(matches[0],pins,expected,manual_result['sha256'])
        manual_result['comparison']=table
        for test in table['tests']:
            review.add(expected['ref']+' · '+test['field'],'transcribed_table_only',
                       refs+[s['id'] for s in meta if s['kind'] in ('checks','manual')],
                       '仅比对人工转录表，非原厂签核',status=test['status'],action='verify_pin_mapping')
    semantic=semantics.analyze(parts,pins,tracks,compute=session.compute)
    issues.extend(semantic['issues'])
    for block in semantic['blocks'][:128]:
        review.add(block['kind'],'semantic_inference',refs,'、'.join(block['refs'])[:180]+'：按引脚、应用图及实际信号路径复核',
                   hard=False,action='retrieve_datasheet_figure',cost=2)
    if len(semantic['blocks'])>128:
        review.add('功能候选','budget',refs,'只展开前 128 条模块建议；其余候选未审核')
    review.add('验收边界','scope',[s['id'] for s in meta],
               '只读分析不替代网表意图、ERC/DRC、制造检查和实测，不得改板或放行')
    checkpoint()
    if sources.inventory(entries)!=meta:
        raise ValueError('分析期间资料变化，已作废本轮结果')
    result=review.finish(budget)
    stats=dict(computed=session.computed-before[0],reused=session.reused-before[1],
               external_calls=0,visual_rerank_requested=visual is not None,
               elapsed_ms=round((perf_counter()-started)*1000,2))
    return dict(**result,sources=meta,primary=refs,parts=parts,pins=pins,tracks=tracks,vias=base.get('vias',[]),
                segments=base.get('segments',[]),blocks=semantic['blocks'],semantic=semantic,
                comparisons=outcomes,manufacturing=manufacturing,manual=manual_result,
                observations={s['id']:s['data'] for s in items},issues=issues,stats=stats)
