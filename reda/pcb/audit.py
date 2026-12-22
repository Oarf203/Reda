"""P6–P8. Reconstruct connectivity and measure copper independently of the search."""
from collections import defaultdict
import math
from shapely import STRtree,LineString,Point
from shapely.ops import unary_union

from reda.core import security
from reda.hardware_ir.edit import require
from .router import hpwl,single_path
from .rules import fabrication_issues, hints, reference_planes, width_issue
from . import electrical
from .spacing import resolve


def audit(board,r):
    copper=board.copper
    tree=STRtree([c.shape for c in copper])
    parents=list(range(len(copper)))
    def root(i):
        while i!=parents[i]:
            parents[i]=parents[parents[i]]
            i=parents[i]
        return i
    faults=set(fabrication_issues(r))
    notes=set(board.unknown)
    widths=r.get('net_widths',{})
    limits=r.get('fab_limits',{})
    required=set(r.get('reference_nets',()))
    for ref,origin in r.get('_fixed_origins',{}).items():
        if board.parts.get(ref)!=origin:faults.add(ref+' 固定件位置改变')
    pads=defaultdict(list)
    traces=defaultdict(list)
    vias=defaultdict(list)
    edges=board.outline.buffer(-r['clearance']+1e-7) if board.outline is not None else None
    checks=0
    spacing=board.rules.get('spacing')
    min_gap=limits.get('min_gap_mil',0)
    radius=max(r['clearance'],r.get('trace_gap',0),min_gap,
               spacing['max_mil'] if spacing and spacing['resolved'] else 0)
    explicit=r.get('_explicit_clearance',False)
    details=[]
    total=0
    def copper_type(c):
        return 'pth' if c.kind=='pad' and len(c.layers)>1 else c.kind
    for i,c in enumerate(copper):
        if i%256==0:security.checkpoint()
        label=c.net or c.ref or str(i)
        if c.kind=='pad' and c.net:pads[c.net].append(i)
        if c.kind=='trace':
            traces[c.net].append(c)
            issue=width_issue(board,r,c.width)
            if issue:faults.add(label+' '+issue)
            if c.net in widths and c.width!=widths[c.net]:
                faults.add(f'{label} 线宽 {c.width} mil 不符合逐网线宽 {widths[c.net]} mil')
        if c.kind=='via':
            vias[c.net].append(c)
            if limits and limits.keys() & {'min_drill_mil','min_ring_mil','max_aspect'}:
                # The geometry reader retains the via diameter, not the finished hole.
                minimum=max(limits.get('min_drill_mil',0),r['thickness_mm']/.0254/limits.get('max_aspect',math.inf))
                if c.width+1e-7<minimum+2*limits.get('min_ring_mil',0):
                    faults.add(label+' 过孔外径无法满足工艺孔径与环宽')
                notes.add(label+' 过孔实际孔径、环宽与厚径比需原生复核')
        if edges is not None and not edges.covers(c.shape):faults.add(label+' 板边净距')
        if any(c.shape.distance(k)<r['clearance']-1e-7 for k in board.keepouts):faults.add(label+' 禁布区')
        neighbors=tree.query(c.shape,predicate='dwithin',distance=radius)
        checks+=len(neighbors)
        require(checks<=2000000,'图元过密，超出碰撞检查预算')
        for idx in neighbors:
            j=int(idx)
            if i>=j:continue
            d=copper[j]
            common=set(c.layers).intersection(d.layers)
            if not common:continue
            dist=c.shape.distance(d.shape)
            same=c.net and c.net==d.net
            if same:
                if dist<1e-7:parents[root(j)]=root(i)
                if c.kind!='via' or d.kind!='via':continue
            default=r.get('trace_gap',r['clearance']) if c.kind==d.kind=='trace' else r['clearance']
            kinds=[copper_type(c),copper_type(d)]
            hit=resolve(spacing,(kinds[0],c.net),(kinds[1],d.net),common,default,
                        'options' if explicit else 'default',explicit)
            if min_gap>hit['limit_mil']:
                hit=dict(limit_mil=min_gap,source='fab_limits',layer=hit['layer'],
                         resolved=hit['resolved'],design=hit)
            if not hit['resolved']:
                notes.add('安全间距未解析，按回退阈值预检')
            if dist>=hit['limit_mil']-1e-7:continue
            messages=[]
            if c.kind==d.kind=='via':
                messages.append(label+' 过孔过近')
            if not same:
                other=d.net or d.ref or str(j)
                messages.append(' / '.join(sorted((label,other)))+(' 铜箔相交' if dist<1e-7 else ' 净距不足'))
            faults.update(messages)
            total+=1
            if len(details)<400:
                details.append(dict(objects=[i,j],kinds=kinds,nets=[c.net,d.net],failures=messages,
                                    measured_mil=round(dist,8),**hit))
    opens=[]
    metrics={}
    planes=reference_planes(r)
    grounds=[v.center for net,group in vias.items() if r['classes'].get(net)=='ground' for v in group]
    for n,kind in r['classes'].items():
        lines=traces[n]
        length=sum(math.dist(*line.path) for line in lines)
        islands=len({root(i) for i in pads[n]})
        if islands>1:
            opens.append(n)
            if board.pours or board.unknown:notes.add(n+' 解析铜箔未连通，需原生核对')
            else:faults.add(n+' 未连通')
        if not pads[n]:notes.add(n+' 未找到几何焊盘')
        row=dict(kind=kind,length_mil=round(length,5),vias=len(vias[n]),pins=len(pads[n]),islands=islands)
        if n in widths:
            row.update(target_width_mil=widths[n],actual_widths_mil=sorted({t.width for t in lines}))
            issue=width_issue(board,r,widths[n])
            if issue:faults.add(n+' 目标'+issue)
        if n in required or kind in ('fast','clock','memory') or any(n in p for p in r['pairs']):
            if not lines:notes.add(n+' 缺少可测走线')
            for t in lines:
                ref=planes.get(t.layers[0])
                if ref is None:
                    notes.add(n+' 无参考平面证据')
                    if n in required:faults.add(n+' 缺少强制参考平面')
                elif not ref.covers(t.shape):faults.add(n+' 跨参考平面缺口')
            for v in vias[n]:
                if not any(math.dist(v.center,g)<=r['return_radius'] for g in grounds):
                    notes.add(n+' 换层附近未找到地过孔')
        if kind=='power' or n in r['current_ma'] or any(n in g for g in r['pairs']+r['groups']):
            row['single_path']=islands==1 and single_path([copper[i] for i in pads[n]],lines,vias[n])
        if kind=='power' or n in r['current_ma']:
            current=r['current_ma'].get(n)
            if current and row['single_path']:
                # Copper at 20 C. Treat trace sections as series; no spreading or plane model.
                resistance=1.724e-8*sum(math.dist(*t.path)/t.width for t in lines)/(r['copper']*25.4e-6)
                row['estimated_drop_mv']=round(resistance*current,5)
                if resistance*current>r['max_drop_mv']:faults.add(n+' 估算直流压降超限')
            else:notes.add(n+' 缺少单路径电源或电流依据')
        metrics[n]=row
    groups=[]
    for pair,group in [(True,g) for g in r['pairs']]+[(False,g) for g in r['groups']]:
        values=[metrics[n]['length_mil'] for n in group]
        label='/'.join(group)
        diff=max(values)-min(values)
        valid=all(metrics[n]['single_path'] for n in group)
        result=dict(nets=group,kind='pair' if pair else 'length',skew_mil=round(diff,5),
                    estimated_skew_ps=round(diff*.0847253*math.sqrt((r['er']+1)/2),4))
        if not valid:
            result.update(skew_mil=None,estimated_skew_ps=None)
            notes.add(label+' 等长检查需要单层、无分支的双端路径')
        elif diff>r['tolerance']+1e-5:faults.add(label+' 长度差超限')
        if any(vias[n] for n in group):notes.add(label+' 长度未含过孔延迟')
        if pair and valid:
            a,b=group
            # Measure min and max nearest-edge distances along both traces on each layer.
            gap=[]
            for u,v in ((a,b),(b,a)):
                for layer in board.layers:
                    edges=[t for t in traces[u] if t.layers==(layer,)]
                    if not edges:continue
                    opposite=unary_union([t.shape for t in traces[v] if t.layers==(layer,)])
                    if opposite.is_empty:
                        faults.add(label+' 差分层不一致')
                        continue
                    for t in edges:
                        path=LineString(t.path)
                        count=min(256,max(2,math.ceil(path.length/r['gap'])))
                        gap.extend(path.interpolate(i/count,normalized=True).distance(opposite)-t.width/2
                                   for i in range(count+1))
            if gap:
                result['gap_mil']=[round(min(gap),4),round(max(gap),4)]
                if max(abs(x-r['gap']) for x in gap)>max(.1,.1*r['gap']):faults.add(label+' 差分间距偏离')
            if len(vias[a])!=len(vias[b]):faults.add(label+' 差分过孔数量不匹配')
        groups.append(result)
    for pair in hints(r['classes']):
        if not any(set(pair)==set(g) for g in r['pairs']):notes.add('/'.join(pair)+' 疑似差分，需声明')
    length=round(sum(v['length_mil'] for v in metrics.values()),4)
    holes=sum(len(v) for v in vias.values())
    constraints=electrical.inspect(board,r,metrics,faults)
    score=max(0,100-12*len(faults)-3*len(notes)-min(10,holes*.25))
    return dict(status='FAIL' if faults else 'UNVERIFIED' if notes else 'PASS',
                scope='解析铜箔的连通与几何规则、已声明的电气近似检查',
                failures=sorted(faults),unknown=sorted(notes),open=opens,nets=metrics,groups=groups,
                spacing=dict(findings=details,count=total,truncated=total>len(details)),
                fill_evidence=board.fill_evidence,
                electrical=constraints,
                length_mil=length,vias=holes,hpwl=hpwl(board,r['classes']),score=score,authorized=False)
