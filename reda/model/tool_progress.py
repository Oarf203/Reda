"""Stage-scoped desktop updates, separate from model text and persisted receipts."""
import json
import os
import re
from threading import Lock


class Progress:
    def __init__(self,stage):
        self.enabled = os.environ.get('REDA_TOOL_PROGRESS')=='1' and os.environ.get('REDA_STREAM_SCOPE')==stage
        self.lock = Lock()

    def emit(self,number,phase,**fields):
        if not self.enabled:
            return
        event = dict(number=number,phase=phase,**fields)
        with self.lock:
            try:
                print(json.dumps({'tool_progress':event}),flush=True)
            except OSError:
                # A disconnected view must not turn a completed operation into a retry.
                self.enabled = False

    def start(self,number,call,parallel,inputs):
        if not self.enabled:
            return
        name,args = call
        target = ''
        if name=='board_query' and isinstance(args.get('query'),str):
            target = args['query'][:80]
        elif name=='read_input' and args.get('file') in inputs:
            target = args['file']
        elif name in ('delegate','delegate_background','send_message','followup_task') and isinstance(args.get('stage'),str):
            target = args['stage'][:12]
        self.emit(number,'running',tool=name,target=target,parallel=parallel,continuation='cursor' in args)

    def finish(self,number,step):
        if not self.enabled:
            return
        info = {k:step[k] for k in ('status','code','ms','attempts') if k in step}
        if step.get('reused') is True:
            info['reused'] = True
            source, reason = step.get('reused_from'), step.get('reuse_reason')
            if type(source) is int and 0 < source < number:
                info['reused_from'] = source
            if isinstance(reason,str) and re.fullmatch('[a-zA-Z][a-zA-Z0-9_]{0,47}',reason):
                info['reuse_reason'] = reason
        result = step['result']
        if step['tool']=='find_devices' and step['status']=='completed' and isinstance(result,dict):
            # Only counts and the known stop phase can go to the live view.
            counts = result.get('counts',{})
            lookup = {k:result[k] for k in ('unique','matched') if type(result.get(k)) is int}
            lookup['partial'] = result.get('partial') is True
            lookup['counts'] = {k:counts[k] for k in ('timeout','skipped','not_found') if type(counts.get(k)) is int}
            if result.get('stop_phase') in ('open','ready','lookup'):
                lookup['stop_phase'] = result['stop_phase']
            info['lookup'] = lookup
        if step['tool']=='engineering_search' and step['status']=='completed' and isinstance(result,dict):
            info['search'] = {k:result[k] for k in ('reason','external_status','external_source','attempts','skipped')
                              if k in result}
        if step['tool'] in ('board_query','read_input') and step['status']!='error':
            info['more'] = bool(result.get('next'))
            if step['tool']=='read_input':
                info.update({k:result[k] for k in ('end_byte','total_bytes') if k in result})
            elif result.get('page'):
                info['page'] = {k:result['page'][k] for k in ('field','end','total')}
        self.emit(number,'finished',**info)
