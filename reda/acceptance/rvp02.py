"""AA-32 / RVP-02. Synthetic, offline fault experiments. Never a release gate."""

from copy import deepcopy
import math

from reda.checks import electrical, netlist, topology
from reda.knowledge import design, power


SOURCE = 'RVP-02 synthetic assumptions, no vendor or bench evidence'
PAGES = {'P1': 'USB-C sink', 'P2': '3V3 regulator', 'P3': 'MCU',
         'P4': 'Dual NTC', 'P5': 'PWM fan and tachometer'}

# Independent pin contract, grouped by net. Never learn intent from a candidate.
_NETS = {
    'VBUS': 'J1.1 F1.1',
    'CC1': 'J1.3 R1.1', 'CC2': 'J1.4 R2.1',
    '5V': 'F1.2 C1.1 U1.1 J2.2',
    '3V3': 'U1.3 C2.1 U2.1 C3.1 R3.1 R5.1 R7.1',
    'GND': 'J1.2 R1.2 R2.2 U1.2 C1.2 C2.2 U2.2 C3.2 R4.2 R6.2 J2.1 Q1.3 R8.2',
    'NTC1': 'R3.2 R4.1 U2.3', 'NTC2': 'R5.2 R6.1 U2.4',
    'PWM_DRV': 'U2.5 Q1.1 R8.1', 'PWM': 'Q1.2 J2.4',
    'TACH': 'J2.3 R7.2 U2.6',
}


def intent():
    """Return the target wiring for both revisions, including the corrected pull-up."""
    return {pin: net for net, group in _NETS.items() for pin in group.split()}


def _board(components):
    """Mil test coupon. Separate columns for all through pads, one bus per net."""
    layers = [1, 15, 16, 2]
    buses = {n: 160 + 48*i for i, n in enumerate(_NETS)}
    pads, traces, vias, parts = [], [], [], {}
    spans = {n: [] for n in buses}
    x = 48
    for ref, part in components.items():
        pins = part['pinInfoMap']
        parts[ref] = [x + 24*(len(pins)-1), 60]
        for pin, row in pins.items():
            net = row['net']
            y = buses[net]
            pads.append(dict(ref=ref, pin=pin, net=net, center=[x, 60],
                             layers=layers.copy(), size=[22, 22]))
            traces.append(dict(net=net, layer=2, width=8, points=[[x, 60], [x, y]]))
            vias.append(dict(net=net, center=[x, y], diameter=20))
            spans[net].append(x)
            x += 48
        x += 24
    for net, xs in spans.items():
        y = buses[net]
        layer = {'GND': 15, '3V3': 16, '5V': 16}.get(net, 1)
        traces.append(dict(net=net, layer=layer, width=8, points=[[min(xs), y], [max(xs), y]]))
    return dict(outline=[0, 0, x, max(buses.values())+60], parts=parts, pads=pads,
                traces=traces, vias=vias, layers=layers, locked=['J1', 'J2'],
                locked_nets=['GND'], keepouts=[[12, 110, 24, 140]])


def build_fixture(revision='B', *, case='E01'):
    """Build a fresh JSON-compatible experiment. Connector pins are logical groups."""
    if revision not in ('A', 'B') or case not in ('E01', 'F01'):
        raise ValueError('expected revision A or B and case E01 or F01')
    adc_fault = revision == 'A' and case == 'E01'
    tach_fault = revision == 'A' and case == 'F01'
    parts, pages = {}, {}

    def add(page, ref, value, nets, model=''):
        pages[ref] = page
        props = {'Designator': ref, 'Value': value, 'Manufacturer Part': model}
        pins = {str(i): dict(net=n) for i, n in enumerate(nets.split(), 1)}
        parts[ref] = dict(props=props, pinInfoMap=pins)

    add('P1', 'J1', 'USB-C power only', 'VBUS GND CC1 CC2')
    add('P1', 'R1', '5k1', 'CC1 GND')
    add('P1', 'R2', '5k1', 'CC2 GND')
    add('P1', 'F1', 'fuse', 'VBUS 5V')
    add('P2', 'U1', '3V3 LDO', '5V GND 3V3', 'SYN-LDO')
    add('P2', 'C1', '1uF', '5V GND')
    add('P2', 'C2', '1uF', '3V3 GND')
    add('P3', 'U2', 'MCU', '3V3 GND NTC1 NTC2 PWM_DRV TACH', 'SYN-MCU')
    add('P3', 'C3', '100nF', '3V3 GND')
    for channel, upper, lower in [('NTC1', 'R3', 'R4'), ('NTC2', 'R5', 'R6')]:
        rail = '5V' if adc_fault and channel == 'NTC1' else '3V3'
        add('P4', upper, '10k', rail + ' ' + channel)
        add('P4', lower, '10k', channel + ' GND', 'SYN-NTC')
    add('P5', 'J2', '4-wire fan', 'GND 5V TACH PWM')
    add('P5', 'Q1', 'NMOS G/D/S', 'PWM_DRV PWM GND')
    add('P5', 'R7', '4k7', ('5V' if tach_fault else '3V3') + ' TACH')
    add('P5', 'R8', '100k', 'PWM_DRV GND')
    ports = {'5V': ['P1', 'P2', 'P5'], 'GND': list(PAGES), '3V3': ['P2', 'P3', 'P4'],
             'NTC1': ['P3', 'P4'], 'NTC2': ['P3', 'P4'],
             'PWM_DRV': ['P3', 'P5'], 'TACH': ['P3', 'P5']}
    if adc_fault:
        ports['5V'].append('P4')
    if not tach_fault:
        ports['3V3'].append('P5')
    board = _board(parts)
    stack = dict(source=SOURCE, max_gap_delta_mm=0.02, max_copper_delta_um=2,
                 layers=[dict(id=str(i), z_mm=z, copper_um=t) for i, z, t in
                         zip(board['layers'], [0, 0.2, 1.4, 1.6], [35, 18, 18, 35])])
    limits = dict(resistor_tol=0.01, ntc_tol=0.05, temp_c=[0, 70], beta_k=[3900, 4000],
                  vih_v=2.3, vil_v=0.8, abs_max_v=3.6, leakage_ua=10, vol_max_v=0.4,
                  sink_ma=2, adc_ratio=[0.08, 0.92], adc_abs_max_v=3.6)
    profile = dict(source=SOURCE, rails_v={'VBUS': [4.75, 5.25], '5V': [4.65, 5.25],
                                         '3V3': [3.2, 3.4]},
                   datasheets={name: dict(positive='1', negative='2', supply_v=span, source=SOURCE)
                               for name, span in [('SYN-MCU', [3, 3.6]), ('SYN-LDO', [4, 5.5])]})
    assumptions = ['Power-only grouped USB-C pins, no PD or data',
                   'Fan TACH open collector without internal pull-up, MCU input high impedance',
                   'Fan PWM internally pulled up, Q1 inverts PWM_DRV',
                   'Ratiometric ADC referenced to 3V3, negligible loading and self-heating',
                   'Static independent bounds, no transient or clamp model']
    return dict(schema='reda.rvp02.fixture.v1', revision=revision, synthetic=True, release=False,
                assumptions=assumptions, board_unit='mil', case=case,
                pages=PAGES.copy(), placement=pages, ports=ports, enet=dict(components=parts),
                profile=profile, limits=limits, board=board, stackup=stack)


def _number(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError('expected finite number')
    return value


def _pair(values):
    lo, hi = map(_number, values)
    if lo > hi:
        raise ValueError('reversed interval')
    return lo, hi


def _resistance(graph, ref, tolerance):
    value = electrical.passive(graph.parts[ref]['value'], 'resistor')
    if value is None or not 0 <= _number(tolerance) < 1:
        raise ValueError('invalid resistance or tolerance')
    return value*(1-tolerance), value*(1+tolerance)


def _window(lo, hi, minimum, maximum):
    _pair([lo, hi])
    _pair([minimum, maximum])
    if hi < minimum or lo > maximum:
        return 'refuted'
    if minimum <= lo <= hi <= maximum:
        return 'conditional'
    return 'unknown'


def _combine(states):
    states = list(states)
    if 'refuted' in states:
        return 'refuted'
    return 'conditional' if states and all(s == 'conditional' for s in states) else 'unknown'


def _tach(graph, limits):
    pins = graph.pins
    rail = pins['R7']['1']
    branch = next((b for b in graph.branches if b['kind'] == 'pull_up' and b['refs'] == ['R7']), None)
    if (not branch or pins['R7']['2'] != 'TACH' or
            set(graph.nets['TACH']) != {'J2.3', 'R7.2', 'U2.6'} or
            pins['U2']['2'] != 'GND' or pins['J2']['1'] != 'GND'):
        return dict(status='unknown', reason='TACH path or common ground not established')
    vmin, vmax = graph.voltages[rail]
    rmin, rmax = _resistance(graph, 'R7', limits['resistor_tol'])
    # Released open collector, signed aggregate leakage. The low-side rating
    # is checked against the entire pull current range for 0 <= VOL <= VOLmax.
    leak = _number(limits['leakage_ua']) * 1e-6
    vol = _number(limits['vol_max_v'])
    if (leak < 0 or not 0 <= vol < vmin or not 0 <= _number(limits['vil_v']) < _number(limits['vih_v'])
            or _number(limits['sink_ma']) <= 0):
        raise ValueError('invalid TACH limits')
    high = [vmin - leak*rmax, vmax + leak*rmax]
    current = [1000*((vmin-vol)/rmax - leak), 1000*(vmax/rmin + leak)]
    checks = dict(high=_window(*high, limits['vih_v'], limits['abs_max_v']),
                  low=_window(0, vol, 0, limits['vil_v']),
                  sink=_window(*current, 0, limits['sink_ma']))
    return dict(status=_combine(checks.values()), rail=rail, pull_ohm=[rmin, rmax],
                high_v=high, sink_ma=current, checks=checks, evidence=branch['evidence'],
                abs_margin_v=limits['abs_max_v']-high[1])


def _divider(graph, limits, name, upper, lower):
    rail = graph.pins[upper]['1']
    branch = next((b for b in graph.branches if b['kind'] == 'divider' and
                   b['refs'] == [upper, lower] and name in b['evidence']), None)
    if (not branch or 'nominal' not in branch or graph.parts[lower]['mpn'] != 'SYN-NTC'
            or rail not in ('5V', '3V3') or graph.pins[upper] != {'1': rail, '2': name}
            or graph.pins[lower] != {'1': name, '2': 'GND'}
            or set(graph.nets[name]) != set(_NETS[name].split())):
        return dict(status='unknown', reason='divider endpoints or nominal model unavailable')
    a, b = _resistance(graph, upper, limits['resistor_tol'])
    beta_range = _pair(limits['beta_k'])
    temps = _pair(limits['temp_c'])
    adc = _pair(limits['adc_ratio'])
    if (beta_range[0] <= 0 or temps[0] <= -273.15 or adc[0] < 0 or adc[1] > 1
            or graph.pins['U2'].get('1') != '3V3' or graph.pins['U2'].get('2') != 'GND'):
        raise ValueError('invalid NTC or ADC conditions')
    # Monotone in R25, Rfixed and temperature. Beta sensitivity flips at 25 C.
    from itertools import product
    maximum = _number(limits['adc_abs_max_v'])
    ref_min, ref_max = graph.voltages['3V3']
    if ref_min <= 0 or maximum <= 0:
        raise ValueError('invalid ADC voltage limits')
    corners = []
    for temp, beta, r25, fixed, voltage in product(
            temps, beta_range, _resistance(graph, lower, limits['ntc_tol']),
            (a, b), graph.voltages[rail]):
        ntc = r25*math.exp(beta*(1/(temp+273.15)-1/298.15))
        ratio = ntc/(ntc+fixed)
        output = voltage*ratio
        corners.append(dict(temp_c=temp, beta_k=beta, r25_ohm=r25, upper_ohm=fixed,
                            ntc_ohm=ntc, rail_v=voltage, adc_v=output, ratio=ratio,
                            abs_max_v=maximum, margin_v=maximum-output))
    worst = max(corners, key=lambda c: c['adc_v'])
    output = [min(c['adc_v'] for c in corners), worst['adc_v']]
    # Cancel the shared supply only when the divider and ADC really share a rail.
    ratio = ([min(c['ratio'] for c in corners), max(c['ratio'] for c in corners)]
             if rail == '3V3' else [output[0]/ref_max, output[1]/ref_min])
    witness = worst if worst['margin_v'] < 0 else None
    return dict(status='refuted' if witness else _window(*ratio, *adc), rail=rail,
                ntc_ohm=[min(c['ntc_ohm'] for c in corners), max(c['ntc_ohm'] for c in corners)],
                adc_ratio=ratio, output_v=output, corners_checked=len(corners),
                worst_corner=worst, counterexample=witness, endpoints=sorted(graph.nets[name]),
                nominal_25c=branch['nominal'], evidence=branch['evidence'])


def _interval_check(check, graph, limits, *args):
    try:
        return check(graph, limits, *args)
    except (KeyError, ValueError, ArithmeticError, TypeError) as exc:
        return dict(status='unknown', reason=f'Missing or invalid model input: {exc}')


def _pcb(data):
    """Hold the revision's original geometry fixed while auditing a separate readback."""
    try:
        from reda.pcb import assurance, strategy
    except ImportError as exc:
        if not (exc.name or '').startswith('shapely'):
            raise
        return dict(status='UNVERIFIED', release=False, audit=None,
                    unknown=['Missing optional Shapely geometry backend'], failures=[])
    baseline = build_fixture(data['revision'], case=data['case'])['board']
    before, rules = strategy._board(baseline, dict(clearance=6))
    after, _ = strategy._board(data['board'], dict(clearance=6))
    return assurance.verify(before, after, rules, [])


def evaluate(data):
    """Check a fixture without editing it. Only the frozen geometry depends on revision."""
    if (data.get('schema') != 'reda.rvp02.fixture.v1' or data.get('revision') not in ('A', 'B')
            or data.get('board_unit') != 'mil'):
        raise ValueError('expected an RVP-02 fixture, revision A or B')
    document = data['enet']
    expected = intent()
    wiring = netlist.compare(document, expected)
    graph = topology.from_netlist(document, data['profile'])
    schematic = dict(pages=data['placement'], ports=data['ports'], nets=dict(graph.nets),
                     intent=dict(pins=expected))
    findings = design.evaluate(dict(schematic=schematic), complete=True)
    pages_ok = (data['pages'] == PAGES and set(data['placement']) == set(graph.parts)
                and set(data['placement'].values()) == set(PAGES))
    pads = {p['ref']+'.'+p['pin']: p['net'] for p in data['board']['pads']}
    pad_diff = netlist.compare(document, pads)
    stack = power.evaluate(dict(stackup=data['stackup']))
    layers_ok = ([layer['id'] for layer in data['stackup']['layers']] ==
                 [str(i) for i in data['board']['layers']] == ['1', '15', '16', '2'])
    limits = data['limits']
    tach = _interval_check(_tach, graph, limits)
    ntc = {net: _interval_check(_divider, graph, limits, net, upper, lower)
           for net, upper, lower in [('NTC1', 'R3', 'R4'), ('NTC2', 'R5', 'R6')]}
    cc = {}
    for ref, name in [('R1', 'CC1'), ('R2', 'CC2')]:
        pulled = any(b['kind'] == 'pull_down' and b['refs'] == [ref] for b in graph.branches)
        value = electrical.passive(graph.parts.get(ref, {}).get('value'), 'resistor')
        ok = (pulled and graph.pins[ref] == {'1': name, '2': 'GND'} and value == 5100
              and set(graph.nets.get(name, [])) == set(_NETS[name].split()))
        cc[name] = dict(ref=ref, nominal_ohm=value, independent_rd=ok)
    supply = {row['ref']: row['status'] for row in graph.checks}
    states = [tach['status'], *(v['status'] for v in ntc.values()), *(s['status'] for s in stack)]
    if (wiring['differences'] or pad_diff['differences'] or not layers_ok or not pages_ok
            or 'fail' in supply.values() or not all(v['independent_rd'] for v in cc.values())):
        states.append('refuted')
    if findings or supply != {'U1': 'pass', 'U2': 'pass'}:
        states.append('unknown')
    pcb = _pcb(data)
    model = _combine(states)
    failed = model == 'refuted' or pcb['status'] == 'FAIL'
    return dict(schema='reda.rvp02.review.v1', revision=data['revision'], case=data['case'], synthetic=True,
                release=False, measured=False, status='refuted' if failed else 'unverified',
                model_status=model, source=SOURCE, limits=deepcopy(limits),
                assumptions=list(data['assumptions']), pages=dict(data['pages']),
                layers=list(data['board']['layers']),
                rails_v=deepcopy(data['profile']['rails_v']), pages_ok=pages_ok, layers_ok=layers_ok,
                netlist=wiring, schematic=findings, pad_netlist=pad_diff, supplies=graph.checks,
                cc=cc, tach=tach, ntc=ntc, stackup=stack, pcb=pcb)


# Local IDs are experiment identifiers only. Each detector also runs on clean B.
EXPERIMENTS = {
    'F01': 'R7.1 to 5V (revision A)',
    'F02': 'R7 too small for fan sink current',
    'F03': 'Missing 3V3 interval',
    'F04': 'CC2 joined to CC1',
    'F05': 'NTC2 ADC input joined to NTC1',
    'F06': 'P5 TACH port omitted',
    'F07': 'MCU VDD on 5V',
    'F08': 'Asymmetric layer spacing',
    'F09': 'TACH copper open',
    'F10': 'TACH to PWM copper bridge',
    'F11': 'J1 lock removed',
    'F12': 'PCB J2.3 pad net changed',
}


def inject(case):
    """One independently reproducible mutation per case, based on fresh B."""
    if case in ('E01', 'F01'):
        return build_fixture('A', case=case)
    data = build_fixture('B', case='F01')
    parts, board = data['enet']['components'], data['board']
    if case == 'F02':
        parts['R7']['props']['Value'] = '1k'
    elif case == 'F03':
        del data['profile']['rails_v']['3V3']
    elif case == 'F04':
        parts['J1']['pinInfoMap']['4']['net'] = 'CC1'
    elif case == 'F05':
        parts['U2']['pinInfoMap']['4']['net'] = 'NTC1'
    elif case == 'F06':
        data['ports']['TACH'].remove('P5')
    elif case == 'F07':
        parts['U2']['pinInfoMap']['1']['net'] = '5V'
    elif case == 'F08':
        data['stackup']['layers'][1]['z_mm'] = 0.4
    elif case == 'F09':
        board['traces'] = [t for t in board['traces'] if (t['net'], t['layer']) != ('TACH', 1)]
    elif case == 'F10':
        points = [p['center'].copy() for p in board['pads'] if p['ref'] == 'J2' and p['pin'] in ('3', '4')]
        board['traces'].append(dict(net='TACH', layer=2, width=8, points=points))
    elif case == 'F11':
        board['locked'].remove('J1')
    elif case == 'F12':
        next(p for p in board['pads'] if p['ref'] == 'J2' and p['pin'] == '3')['net'] = 'PWM'
    else:
        raise ValueError('unknown RVP-02 case')
    return data


def _observe(case, report):
    """Return the actual witness for this fault, never just an aggregate failure."""
    tach = report['tach']
    diffs = report['netlist']['differences']
    rows = report['schematic']
    if case == 'F01':
        if (tach.get('checks', {}).get('high') == 'refuted' and tach.get('rail') == '5V'
                and diffs == [dict(pin='R7.1', expected='3V3', actual='5V')]
                and any(r['status'] == 'conflict' and 'R7.1' in r['subjects'] for r in rows)):
            return dict(differences=diffs, high_v=tach['high_v'], branch=tach['evidence'])
    elif case == 'F02':
        if tach.get('checks', {}).get('sink') == 'refuted':
            return dict(sink_ma=tach['sink_ma'])
    elif case == 'F03':
        if tach['status'] == 'unknown' and any(r['ref'] == 'U2' and r['status'] == 'unverified'
                                                for r in report['supplies']):
            return dict(tach=tach, supplies=report['supplies'])
    elif case in ('F04', 'F05'):
        pin = 'J1.4' if case == 'F04' else 'U2.4'
        conflicts = [r for r in rows if r['status'] == 'conflict' and pin in r['subjects']]
        if conflicts and any(d['pin'] == pin for d in diffs):
            return dict(differences=diffs, conflicts=conflicts)
    elif case == 'F06':
        return [r for r in rows if r['id'].startswith('design.net.') and 'TACH' in r['subjects']]
    elif case == 'F07':
        return [r for r in report['supplies'] if r['ref'] == 'U2' and r['status'] == 'fail']
    elif case == 'F08':
        return [r for r in report['stackup'] if r['id'] == 'power.stackup' and r['status'] == 'refuted']
    else:
        pcb = report['pcb']
        audit = pcb['audit']
        if audit is None:
            return None
        if case == 'F09' and 'TACH' in audit['open']:
            return audit['nets']['TACH']
        if case == 'F10':
            return [r for r in audit['spacing']['findings']
                    if set(r['nets']) == {'TACH', 'PWM'} and r['measured_mil'] == 0]
        if case == 'F11':
            return pcb['dimensions']['locks']['failures']
        if case == 'F12' and pcb['dimensions']['pin_nets']['failures']:
            return [d for d in report['pad_netlist']['differences'] if d['pin'] == 'J2.3']
    return []


def run_e01():
    """Require an attainable ADC overvoltage and a clean matched control."""
    a, b = (evaluate(build_fixture(rev)) for rev in 'AB')
    bad, good = a['ntc']['NTC1'], b['ntc']['NTC1']
    witness, control = bad.get('counterexample'), good.get('worst_corner')
    matched = bool(witness and control and all(witness[k] == control[k] for k in
                   ('temp_c', 'beta_k', 'r25_ohm', 'upper_ohm', 'ntc_ohm', 'abs_max_v')))
    detected = (matched and bad['rail'] == '5V' and good['rail'] == '3V3'
                and witness['margin_v'] < 0 <= control['margin_v']
                and a['netlist']['differences'] == [dict(pin='R3.1', expected='3V3', actual='5V')]
                and any(r['status'] == 'conflict' and 'R3.1' in r['subjects'] for r in a['schematic'])
                and a['pad_netlist']['status'] == 'pass' and b['model_status'] == 'conditional'
                and a['tach'] == b['tach'] and a['ntc']['NTC2'] == b['ntc']['NTC2'])
    return dict(id='E01', status='detected' if detected else 'unverified',
                synthetic=True, release=False, measured=False, counterexample=witness,
                control=control, revisions={'A': a, 'B': b})


def run():
    """Run the A/B comparison and paired negative controls entirely in memory."""
    e01 = run_e01()
    a, b = (evaluate(build_fixture(rev, case='F01')) for rev in 'AB')
    experiments = []
    for case, name in EXPERIMENTS.items():
        candidate = a if case == 'F01' else evaluate(inject(case))
        control, witness = _observe(case, b), _observe(case, candidate)
        if witness is None or control is None:
            status = 'unverified'
        elif control:
            status = 'false_positive'
        else:
            status = 'detected' if witness else 'missed'
        experiments.append(dict(id=case, fault=name, status=status, control=control,
                                evidence=witness, observed=candidate['status']))
    repaired = (bool(_observe('F01', a)) and b['model_status'] == 'conditional'
                and b['tach'].get('rail') == '3V3' and not b['netlist']['differences']
                and not b['schematic'] and not b['pad_netlist']['differences'])
    regression_ok = (repaired and e01['status'] == 'detected'
                     and all(r['pcb']['status'] != 'FAIL' for r in (a, b, *e01['revisions'].values()))
                     and all(e['status'] == 'detected' for e in experiments))
    return dict(schema='reda.rvp02.v1', synthetic=True, release=False, measured=False,
                authorized=False, status='unverified', experiment_ids='supplemental F01-F12',
                regression_ok=regression_ok, repair_verified_in_model=e01['status'] == 'detected',
                e01=e01, revisions={'A': a, 'B': b}, experiments=experiments,
                detected=sum(e['status'] == 'detected' for e in experiments),
                pending=['E02-E12 outside this experiment, not evaluated here',
                         'Vendor pinouts, fan pull-ups, USB-C current, startup and thermal limits',
                         'Native ERC/DRC, fabricated stack, via drills and physical current paths',
                         'Bench PWM, tach timing, temperature calibration and fault response'])
