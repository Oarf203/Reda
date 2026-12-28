"""Small read-only PCB record inventory. Counts never establish a connectivity or DRC pass."""
from collections import Counter
import json
import math


def _size(path):
    if not isinstance(path,list) or len(path)!=11 or path[2]!='L':
        return None
    numbers = path[:2]+path[3:]
    if not all(type(v) in (int,float) and math.isfinite(v) and abs(v)<1e8 for v in numbers):
        return None
    points = list(zip(numbers[::2],numbers[1::2]))
    if (points[0]!=points[-1] or len(set(points))!=4 or
            any(a!=x and b!=y for (a,b),(x,y) in zip(points,points[1:]))):
        return None
    axes = [set(axis) for axis in zip(*points)]
    if all(len(axis)==2 for axis in axes):
        return [round((max(axis)-min(axis))*.0254,3) for axis in axes]


class BoardFacts:
    def __init__(self):
        self.counts = Counter()
        self.copper = set()
        self.physical = {}
        self.invalid = False
        self.outline = None
        self.used = set()

    def add(self,head,body):
        tag = head['type']
        if tag in ('VIA','LINE','POUR'):
            self.counts[tag] += 1
            if tag!='VIA' and type(layer:=body.get('layerId')) is int and 0<layer<48:
                self.used.add(layer)
        if tag=='POLY' and body.get('layerId')==11:
            self.counts['outline'] += 1
            self.outline = _size(body.get('path'))
        if tag not in ('LAYER','LAYER_PHYS'):
            return
        try:
            lid = body['layerId'] if 'layerId' in body else json.loads(head['id'])[1]
            if type(lid) is not int or not 0<lid<10000:
                raise ValueError
            if tag=='LAYER_PHYS':
                z = body.get('zIndex')
                if lid in self.physical or type(z) is not int:
                    raise ValueError
                self.physical[lid] = z
            elif body.get('use') and body.get('layerType') in ('TOP','BOTTOM','INNER','SIGNAL','PLANE','POWER'):
                if lid in self.copper:
                    raise ValueError
                self.copper.add(lid)
        except (TypeError,ValueError,KeyError,IndexError):
            self.invalid = True

    def summary(self):
        enabled = self.copper
        order = sorted(enabled.intersection(self.physical),key=self.physical.get)
        known = (not self.invalid and 2<=len(enabled)<=32 and len(enabled)==len(order)
                 and order[0]==1 and order[-1]==2 and len({self.physical[x] for x in order})==len(order))
        result = dict(enabled_copper=len(enabled),physical_order=order if known else None,
                      outline_polys=self.counts['outline'],lines=self.counts['LINE'],vias=self.counts['VIA'],
                      pours=self.counts['POUR'],line_or_pour_layers=sorted(enabled & self.used)[:32])
        if self.counts['outline']==1 and self.outline:
            result['outline_mm']=self.outline
        return result
