"""Profile the same synthetic fixture and entry points used for the architecture baseline."""
from collections import Counter
import json
import sqlite3
import statistics
import sys
import time

from reda import delivery, learning, verification
from reda.core.jsonio import load_json


def measure(fn):
    counts = Counter()
    def sample(frame,event,arg):
        if event=='c_call' and arg is sqlite3.connect:
            counts['connect'] += 1
        elif event=='call':
            module = frame.f_globals.get('__name__','')
            name = frame.f_code.co_name
            if name in ('read_pcb','read_pages','load_json') or (
                    name in ('read','_assemble') and module in ('reda.hardware_ir','reda.review.handoff')):
                counts[module+'.'+name] += 1
    sys.setprofile(sample)
    try:
        fn()
    finally:
        sys.setprofile(None)
    durations = []
    for _ in range(3):
        start = time.perf_counter()
        fn()
        durations.append(round((time.perf_counter()-start)*1000))
    return dict(counts=counts,ms=durations,median_ms=statistics.median(durations))


def main():
    from tests.workflow.test_delivery import Project
    case = Project()
    try:
        case.setUp()
        case.setup_delivery()
        receipt = load_json(case.project/'receipt.json')
        print('H6',json.dumps(measure(lambda:verification.verify(case.project,'proposal',receipt))))
        print('H7',json.dumps(measure(case.build)))
        delivery.export(case.project,'a1-test',case.report)
        learning.capture(case.project,'a1-test')
        print('H8',json.dumps(measure(lambda:learning.find(case.project))))
    finally:
        case.doCleanups()


if __name__=='__main__':
    main()
