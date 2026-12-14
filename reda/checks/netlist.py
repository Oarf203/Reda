"""Compare exported ENET pin assignments with an independent wiring specification."""
from reda.core.jsonio import load_json, mapping


def check(actual_file, intent_file):
    return compare(load_json(actual_file), load_json(intent_file))


def compare(document, intent):
    expected = mapping(intent, 'intent')
    for pin, net in expected.items():
        if not all(pin.rpartition('.')[::2]) or not isinstance(net, str):
            raise ValueError(f'invalid intent for {pin!r}')
    document = mapping(document, 'enet')
    actual = {}
    designators = set()
    for component in mapping(document.get('components'), 'components').values():
        component = mapping(component, 'component')
        ref = mapping(component.get('props'), 'props').get('Designator')
        if not isinstance(ref, str) or not ref.strip() or ref in designators:
            raise ValueError(f'invalid or duplicate designator: {ref!r}')
        designators.add(ref)
        for number, info in mapping(component.get('pinInfoMap'), ref).items():
            pin = f'{ref}.{number}'
            net = mapping(info, pin).get('net')
            if not isinstance(net, str) or not number or pin in actual:
                raise ValueError(f'invalid pin record: {pin}')
            actual[pin] = net
    differences = []
    for pin in sorted(actual.keys() | expected.keys()):
        if pin not in actual or pin not in expected or actual[pin] != expected[pin]:
            differences.append({'pin': pin, 'expected': expected.get(pin), 'actual': actual.get(pin)})
    return {'check': 'P4-netlist', 'status': 'fail' if differences else 'pass',
            'expected_pins': len(expected), 'actual_pins': len(actual), 'differences': differences}
