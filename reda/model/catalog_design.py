"""Expand concise sheet rows with devices from this turn's approved library reads."""
import re
from reda.core.arguments import InvalidArguments, invalid_if
from reda.core.jsonio import mapping
from reda.components import passives, verify_device
from .part_queries import device_index


def _nets(ref, tokens, pins):
    if all('=' in token for token in tokens):
        # Explicit numbers also cover gaps in physical numbering, e.g. a TRS socket.
        pairs = [token.split('=',1) for token in tokens]
    elif not any('=' in token for token in tokens):
        pairs = [(str(i),net) for i,net in enumerate(tokens,1)]
    else:
        raise InvalidArguments(ref+' 不能混用顺序和显式脚号')
    nets = {pin:'' if net=='-' else net for pin,net in pairs}
    if set(nets)!=set(pins) or len(nets)!=len(pairs) or any(not net for _,net in pairs):
        raise InvalidArguments(ref+' 需要每个真实脚号各一次，空脚写 -，可用 脚号=网络')
    return nets


def expand_rows(data, history):
    ids = data.get('query_ids')
    invalid_if(set(data)-{'query_ids','sheets','schematic','requirements','divider_revision'} or not isinstance(ids,list)
               or not 1<=len(ids)<=6 or any(not isinstance(key,str) or key not in history for key in ids)
               or len(set(ids))!=len(ids), 'query_ids 必须来自本轮完整的 find_devices 回执，不能混入其他设计输入')
    _,conflicts = device_index(history)
    known = {code:part for key in ids for code,part in history[key]['devices'].items()}
    modules, instances, offers, used = {}, {}, {}, set()
    for sheet,lines in mapping(data.get('sheets'),'sheets').items():
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9]{0,15}',sheet) or not isinstance(lines,list) or not lines:
            raise InvalidArguments('图页组名限字母开头的 1–16 位字母数字，内容为非空行数组')
        parts, ports = {}, set()
        for line in lines:
            invalid_if(not isinstance(line,str) or len(fields:=line.split())<3, '每行需要位号、C 号和各脚网络')
            ref,code,*tokens = fields
            if ref in used or len(used)>=200:
                raise InvalidArguments('重复或超限的位号 '+ref[:24])
            used.add(ref)
            if code not in known or code in conflicts:
                raise InvalidArguments('本轮没有无冲突的查库详情 '+code[:24])
            device = known[code]
            if device.get('code')!=code or not all(device.get(k) for k in ('pins','source','mpn','package')):
                raise InvalidArguments('查库资料不全 '+code)
            offer = {k:device[k] for k in ('code','pins','source','mpn','package')}
            verify_device(offer,device)
            if ratings:=passives.ratings(ref,device):
                offer['ratings'] = ratings
            offers[code] = offer
            nets = _nets(ref,tokens,mapping(device['pins'],code))
            ports.update(filter(None,nets.values()))
            parts[ref] = dict(pins=offer['pins'],nets=nets,candidates=[code])
        modules[sheet] = dict(source='project',license='owned',ports=sorted(ports),parts=parts)
        instances[sheet] = dict(module=sheet,ports={n:n for n in sorted(ports)})
    result = dict(offers=offers,modules=modules,instances=instances)
    for key in ('schematic','requirements','divider_revision'):
        if key in data:
            result[key] = data[key]
    return result
