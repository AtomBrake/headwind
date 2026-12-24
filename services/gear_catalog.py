"""The parts an enthusiast actually changes, with sensible starting intervals. These are only DEFAULTS: every number can be edited per part.

Distances are metres (like everything in Headwind); the miles below are what people think in. `check_*` is "look at / measure / lube this", `replace_*`
is "swap it". An item can use distance, days, or both (whichever comes first). `service_only` items are things you maintain rather than replace.
"""
MI = 1609.344


def _mi(x):
    return None if x is None else round(x * MI)


def _item(kind, label, group, check_mi=None, replace_mi=None, check_days=None, replace_days=None, note='', service_only=False):
    return {'kind': kind, 'label': label, 'group': group, 'check_m': _mi(check_mi), 'replace_m': _mi(replace_mi), 'check_days': check_days,
            'replace_days': replace_days, 'note': note, 'service_only': service_only}


CATALOG = [
    _item('chain', 'Chain', 'Drivetrain', 1000, 2500, note=('Measure the wear with a chain checker. Replace the chain at 0.5-0.75%, before it '
                                                            'wears the cassette.')),
    _item('chain_lube', 'Clean and lube chain', 'Drivetrain', 150, None, service_only=True, note='Do this more frequently in wet conditions.'),
    _item('cassette', 'Cassette', 'Drivetrain', 5000, 8000, note=('If you replace the chain on time, a cassette usually lasts for two or three '
                                                                  'chains.')),
    _item('chainrings', 'Chainrings', 'Drivetrain', 6000, 12000),
    _item('jockey_wheels', 'Jockey wheels', 'Drivetrain', 3000, 6000),
    _item('bottom_bracket', 'Bottom bracket', 'Drivetrain', 4000, 10000, note='Replace it if it makes a noise or does not turn smoothly.'),
    _item('cleats', 'Cleats', 'Drivetrain', 1500, 4000, note='A worn cleat releases too easily or does not release easily.'),
    _item('tyre_front', 'Front tyre', 'Wheels', 1000, 4000, note='Look for cuts, flat areas and a square profile.'),
    _item('tyre_rear', 'Rear tyre', 'Wheels', 1000, 2500),
    _item('sealant', 'Tubeless sealant', 'Wheels', check_days=45, replace_days=120, note=('Sealant becomes dry. Add more or replace it every few '
                                                                                          'months, and more frequently in hot weather.'), service_only=True),
    _item('wheel_bearings', 'Hub / wheel bearings', 'Wheels', 3000, 10000),
    _item('spokes_true', 'True wheels / check spoke tension', 'Wheels', 3000, None, check_days=365, service_only=True),
    _item('brake_pads', 'Brake pads', 'Brakes', 500, 2500, note='Wet roads and hills increase the wear.'),
    _item('brake_rotors', 'Brake rotors', 'Brakes', 2000, 8000),
    _item('brake_fluid', 'Brake fluid (hydraulic)', 'Brakes', check_days=365, replace_days=730, note='Bleed the brakes every one or two years.'),
    _item('cables', 'Gear / brake cables and housing', 'Cockpit', 3000, 6000, replace_days=730),
    _item('bar_tape', 'Bar tape / grips', 'Cockpit', 1500, 4000, replace_days=540),
    _item('headset', 'Headset bearings', 'Cockpit', 3000, 12000, note=('Disassemble, clean and grease it each year. Replace it if it does not '
                                                                       'turn smoothly.')),
    _item('suspension', 'Fork / shock service', 'Suspension', check_days=180, replace_days=365, service_only=True),
    _item('dropper_post', 'Dropper post service', 'Suspension', check_days=180, replace_days=365, service_only=True),
    _item('custom', 'Other part', 'Other', note='Use this for all other parts, with your own intervals.'),
]
BY_KIND = {c['kind']: c for c in CATALOG}
GROUPS = []
for _c in CATALOG:
    if _c['group'] not in GROUPS:
        GROUPS.append(_c['group'])
