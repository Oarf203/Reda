"""Reopen routed candidate, get the native DRC and a screenshot, close it."""
import sys,json,base64
from collections import Counter
from reda.ops import driver
from reda.integrations import lceda
from .copper import HERE,BASE,study,check,store,load_json
from .route import name

def verify(out):
    manifest=out/name/(name+'.eprj3')
    before=study(out)
    check(before==load_json(out/'geometry.json'),'changed routing')
    board=next(iter(load_json(manifest)['profile']['pcbs']))
    args=dict(board=board,action='read',place=load_json(BASE/'readback.json')['placements_mil'])
    with lceda.headless(driver.call,manifest) as sid:
        result=driver.call('invoke','--session',sid,'--code-file',HERE/'route.js',
                           '--args',json.dumps(args,separators=(',',':')),'--timeout',85000,timeout=100)
    check(study(out)==before,'file changed on reload')
    result['pcb_sha256']=before['sha256']
    (out/'preview.png').write_bytes(base64.b64decode(result.pop('png')))
    store(out/'native.json',result)
    d=result['drc']
    print(d['state'],d['totalCount'],Counter(x['errorType'] for x in d['violations']))
if __name__=='__main__':
    verify(HERE/('route-%02d'%int(sys.argv[1])))
