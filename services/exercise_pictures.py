"""A moving line figure for each exercise (services/exercises.py), drawn here from joints. They are Headwind's own drawings: the free collections
of pictures do not have all these exercises, and most of them do not permit a copy in a public repository.

POSES has one or more poses for each exercise, in centimetres of a person of 175 cm: x to the right from 0 to WIDTH, y up from the floor. From the
side, the person faces right. A person on their front then has the head on the right, and on their back on the left. Angles are in degrees: 0 is
right, 90 is up. A pose has only what is different from the pose before it, and the first one from STAND:
  hip (x, y); t: the angle from the hip to the shoulders; ts: a shorter back, for a body that points at you; c: how much the back is round
  n: the angle of the head, if it is not that of the back
  hand (x, y) or arm (angle of the upper arm, of the forearm, and optionally the length of each, 1 = full)
  foot (x, y) or leg (thigh, lower leg, the lengths); toe: the angle of the foot
  hand2, arm2, foot2, leg2, toe2: the arm and leg on the far side, if they are different. In a view from the front, those on the left of the picture,
  which are a mirror of the others if you leave them out
  eb, eb2, kb, kb2: -1 bends that elbow or knee the other way
A place that is not a pair of numbers is a joint: 'foot2' for a hand that holds that foot.

data(id) is what the page and the apps draw. tests/test_exercise_pictures.py makes sure that each exercise has a picture that is possible."""
from collections import namedtuple
from functools import lru_cache
from math import acos, atan2, ceil, cos, degrees, hypot, pi, radians, sin

from services import exercises

WIDTH, HEIGHT, FLOOR = 240, 220, 208
BACK, NECK, UPPER, FORE, THIGH, SHIN, FOOT = 50, 20, 28, 27, 42, 41, 12
SHOULDERS, HIPS = 14, 8                                    # half of the width, from the front
WIDTHS = {'arm': 8, 'leg': 10, 'back': 16, 'front': 15, 'head': 22}
FRAME_MS = 120
EDGE = 5
STAND = {'hip': (120, 87), 't': 90, 'ts': 1, 'c': 0, 'n': None, 'arm': (-92, -84), 'leg': None, 'foot': (120, 5), 'toe': 0, 'eb': 1, 'kb': 1}
PAIRS = ('arm', 'hand', 'leg', 'foot', 'toe', 'eb', 'kb')

# poses; still: lines that do not move; gear(joints): lines that move with the body; secs: from each pose to the next; hold: at each pose;
# loop: True goes from the last pose to the first, and not back through them. None starts again after the last pose; view: 'side', 'front' or 'above'; even: no slower start and end
Picture = namedtuple('Picture', 'poses still gear secs hold loop view even')
POSES = {}


def _p(id, *poses, still=(), gear=(), secs=1.1, hold=0.25, loop=False, view='side', even=False):
    POSES[id] = Picture(poses, tuple(still), tuple(gear), secs, hold, loop, view, even)


# ── Things ──────────────────────────────────────────────────────────────────
# A line is (part, width, points)

def circle(x, y, r, n=14):
    return [(x + r * cos(2 * pi * i / n), y + r * sin(2 * pi * i / n)) for i in range(n + 1)]


def wall(x):
    return [('place', 4, [(x, 0), (x, 200)])]


def box(x1, x2, height):
    return [('place', 4, [(x1, 0), (x1, height), (x2, height), (x2, 0)])]


def chair(x1, x2, height=45, back=None):
    return box(x1, x2, height) + ([('place', 4, [(back, height), (back, height + 45)])] if back else [])


def bar(x, y=186):
    return [('gear', 10, [(x, y)]), ('place', 3, [(x, y + 9), (x, 208)])]


def ring(x, y):
    return [('gear', 2, [(x, y + 7), (x, 208)]), ('gear', 3, circle(x, y, 7))]


def rail(x, height):
    return [('place', 4, [(x, 0), (x, height)]), ('gear', 10, [(x, height)])]


MAT = [('place', 3, [(60, 2), (180, 2), (180, 200), (60, 200), (60, 2)])]


def dumbbell(at='hand', angle=0):
    def draw(j):
        x, y = j[at]
        a, b = 8 * cos(radians(angle)), 8 * sin(radians(angle))
        return [('gear', 4, [(x - a, y - b), (x + a, y + b)]), ('gear', 11, [(x - a, y - b)]), ('gear', 11, [(x + a, y + b)])]
    return draw


def kettlebell(at='hand', down=-90):
    def draw(j):
        x, y = j[at]
        a, b = cos(radians(down)), sin(radians(down))
        return [('gear', 4, [(x, y), (x + 9 * a, y + 9 * b)]), ('gear', 18, [(x + 14 * a, y + 14 * b)])]
    return draw


def barbell(at='hand', r=19):
    return lambda j: [('gear', 4, circle(*j[at], r)), ('gear', 7, [j[at]])]


def band(*through):
    """An elastic band, a cable or a towel through joints and fixed points."""
    return lambda j: [('gear', 3, [j[p] if isinstance(p, str) else p for p in through])]


def plate(at, angle, half=20):
    def draw(j):
        x, y = j[at]
        a, b = half * cos(radians(angle)), half * sin(radians(angle))
        return [('gear', 6, [(x - a, y - b), (x + a, y + b)])]
    return draw


# ── Positions that many exercises share ─────────────────────────────────────

def at(x, y, angle, length):
    return x + length * cos(radians(angle)), y + length * sin(radians(angle))


def straight(foot, angle, hand=None, **kw):
    """A body in one line from the ankles to the shoulders."""
    return {'foot': foot, 'hip': at(*foot, angle, THIGH + SHIN - 0.3), 't': angle, **({'hand': hand} if hand else {}), **kw}


def _with(base, kw):
    """A base position with changes. A limb with angles has no place to go to, and the other way round."""
    gone = {b for a, b in (('arm', 'hand'), ('hand', 'arm'), ('leg', 'foot'), ('foot', 'leg')) if kw.get(a) is not None}
    return {**{k: v for k, v in base.items() if k not in gone}, **kw}


def on_back(**kw):
    return _with({'hip': (112, 9), 't': 180, 'arm': (-4, 0), 'foot': (150, 5)}, kw)


def bridge(lift, **kw):
    """On the back, with the hips up and the shoulders on the floor."""
    return _with({'hip': at(62, 9, lift, BACK), 't': 180 + lift, 'n': 180, 'arm': (-6, 0), 'foot': (150, 5)}, kw)


def on_front(**kw):
    return {'hip': (100, 9), 't': 0, 'n': 8, 'leg': (180, 180), 'toe': 180, **kw}


def on_knees(**kw):
    return _with({'hip': (94, 48), 't': 8, 'n': 0, 'leg': (-90, 180), 'toe': 180, 'hand': (144, 4)}, kw)


def hang(x=118, y=131, **kw):
    """Below the bar at (124, 186), with the shoulders at (x, y)."""
    return _with({'hip': (x, y - BACK), 't': 90, 'hand': (124, 186), 'leg': (-85, -140), 'toe': -120}, kw)


UP = hang(108, 172, t=88)
WRISTS_AT_SHOULDERS = (-70, 82)
PRESSED = (88, 88)
TOES = {'toe': -70}

# ── Push ────────────────────────────────────────────────────────────────────
_p('wall_press_up', straight((104, 5), 78, (186, 132)), straight((104, 5), 65), still=wall(192))
_p('incline_press_up', straight((55, 12), 50, (181, 76), **TOES), straight((55, 12), 39.5), still=box(170, 228, 70))
_knee = {'leg': (213, 160), 'toe': 165}
_p('knee_press_up', {**_knee, 'hip': at(72, 6, 33, 42), 't': 33, 'hand': (151, 4), 'n': 25}, {'hip': at(72, 6, 10, 42), 't': 10, 'leg': (190, 160), 'n': 5})
_low = straight((28, 14), 3.5)
_p('press_up', straight((28, 14), 19.3, (156, 4), **TOES), _low)
_p('diamond_press_up', straight((28, 14), 19.3, (143, 4), **TOES), _low)
_p('decline_press_up', straight((30, 57), 0.5, (164, 4), **TOES), straight((30, 57), -14.5), still=chair(6, 44))
_p('ring_press_up', straight((28, 14), 24.9, (153, 16), **TOES), straight((28, 14), 10), still=ring(153, 16))
_p('archer_press_up', {'hip': (120, 40), 'ts': 0.3, 'n': 90, 'hand': (166, 4), 'hand2': (74, 4), 'leg': (-84, -84, .45, .4)},
   {'hip': (98, 18), 'leg': (-60, -50, .2, .2), 'leg2': (-70, -60, .2, .2)}, view='front')
_p('one_arm_press_up', straight((28, 14), 19.3, (156, 4), arm2=(163, 238), **TOES), straight((28, 14), 4, arm2=(148, 223)))
_p('band_press', {'hip': (108, 87), 'foot': (108, 5), 'foot2': (92, 5), 'hand': (128, 126)}, {'hand': (160, 136)}, gear=[band('behind', 'hand')])
_p('floor_press', on_back(hand=(62, 63)), {'hand': (84, 35)}, gear=[dumbbell()])
_p('dumbbell_bench_press', on_back(hip=(118, 50), foot=(152, 5), hand=(70, 104)), {'hand': (88, 72)}, still=box(44, 128, 38), gear=[dumbbell()])
_p('bench_press', on_back(hip=(118, 50), foot=(152, 5), hand=(74, 104)), {'hand': (84, 70)}, still=box(44, 128, 38), gear=[barbell()])
_p('machine_chest_press', {'hip': (100, 50), 't': 95, 'foot': (142, 5), 'hand': (122, 90)}, {'hand': (149, 95)},
   still=[*box(80, 118, 40), ('place', 4, [(84, 42), (80, 128)]), ('place', 4, [(180, 0), (180, 160)])], gear=[band('hand', (180, 150))])

# ── Press ───────────────────────────────────────────────────────────────────
_p('wall_slide', {'arm': (-20, 88)}, {'arm': (62, 95)}, view='front', still=[('place', 3, [(40, 0), (40, 205), (200, 205), (200, 0)])])
_p('elevated_pike', {'foot': (74, 12), 'hip': (95, 90), 't': -20, 'hand': (187, 49), 'n': -30, **TOES}, {'hip': (110, 80), 't': -20, 'n': -20}, still=box(174, 228, 44))
_p('chair_dip', {'hip': (120, 55), 't': 105, 'hand': (98, 49), 'foot': (176, 5), 'toe': 40}, {'hip': (122, 30), 't': 100}, still=chair(56, 102, back=58))
_p('pike_press_up', {'foot': (60, 14), 'hip': (102, 84), 't': -48, 'hand': (168, 4), 'n': -60, **TOES}, {'hip': (114, 76), 't': -58, 'n': -58})
_p('feet_up_pike', {'foot': (48, 57), 'hip': (114, 104), 't': -80, 'hand': (136, 4), **TOES}, {'hip': (124, 86), 't': -88, 'n': -78}, still=chair(20, 60))
_p('bar_dip', {'hip': (124, 90), 't': 94, 'hand': (121, 84), 'leg': (-80, -160), 'toe': -140}, {'hip': (126, 64), 't': 72, 'leg': (-88, -170)}, still=rail(121, 84))
_hs = {'hip': (172, 109), 't': -91, 'foot': (184, 191), 'toe': 95, 'hand': (170, 4)}
_hs_low = {'hip': (174, 86), 't': -93, 'foot': (184, 168), 'n': -84}
_p('wall_handstand_lower', _hs, _hs_low, still=[*wall(196), ('gear', 8, [(160, 4), (186, 4)])], secs=2.6)
_p('wall_handstand_press_up', _hs, _hs_low, still=wall(196))
_p('band_overhead_press', {'arm': WRISTS_AT_SHOULDERS}, {'arm': PRESSED}, gear=[band('toes', 'hand')])
_p('dumbbell_press', {'arm': WRISTS_AT_SHOULDERS}, {'arm': PRESSED}, gear=[dumbbell()])
_p('kettlebell_press', {'arm': WRISTS_AT_SHOULDERS, 'arm2': (-100, -92)}, {'arm': PRESSED}, gear=[kettlebell(down=200)])
_p('barbell_press', {'arm': WRISTS_AT_SHOULDERS}, {'arm': PRESSED}, gear=[barbell(r=16)])

# ── Row ─────────────────────────────────────────────────────────────────────
_p('band_row', {'hip': (85, 9), 't': 88, 'foot': (167, 7), 'toe': 80, 'hand': (136, 42)}, {'t': 94, 'hand': (98, 32)}, gear=[band('toes', 'hand')])
_lean = {'toe': 25, 'n': None}
_p('high_inverted_row', straight((140, 6), 117, (132, 140), **_lean), straight((140, 6), 101), still=ring(132, 140))
_p('inverted_row', straight((192, 9), 166, (68, 95), toe=75), straight((192, 9), 150), still=ring(68, 95))
_p('raised_inverted_row', straight((192, 57), 187, (66, 95), toe=75), straight((192, 57), 172), still=[*ring(66, 95), *chair(176, 222)])
_p('archer_row', straight((192, 9), 166, (72, 95), hand2=(34, 90), toe=75), straight((192, 9), 150), still=[*ring(72, 95), *ring(34, 90)])
_tuck = {'t': 180, 'hand': (92, 192), 'leg': (112, -5), 'n': 170}
_p('tuck_front_lever_row', {**_tuck, 'hip': (142, 139)}, {'hip': (138, 164)}, still=bar(92, 192))
_hinge = {'hip': (92, 82), 'foot': (104, 5), 't': 14, 'n': 20}
_p('dumbbell_row', {**_hinge, 'hand': (143, 40), 'hand2': (164, 50)}, {'hand': (112, 72)}, still=chair(150, 196), gear=[dumbbell()])
_p('kettlebell_row', {**_hinge, 'hand': (143, 40), 'hand2': (164, 50)}, {'hand': (112, 72)}, still=chair(150, 196), gear=[kettlebell()])
_p('barbell_row', {**_hinge, 't': 28, 'hand': (138, 51)}, {'hand': (116, 76)}, gear=[barbell()])
_p('cable_row', {'hip': (72, 32), 't': 84, 'foot': (146, 32), 'toe': 75, 'hand': (130, 66)}, {'t': 94, 'hand': (88, 58)},
   still=[*box(46, 108, 20), ('place', 4, [(160, 12), (152, 56)]), ('place', 4, [(206, 0), (206, 120)])], gear=[band('hand', (206, 62))])

# ── Pull ────────────────────────────────────────────────────────────────────
_p('scapular_pull', hang(y=131, arm=(83, 83, 1, 1)), {'hip': (118, 89), 'arm': (81, 81, .86, .86), 'n': 96}, still=bar(124))
_p('slow_pull_up_lower', UP, hang(), still=bar(124), secs=2.6)
_p('band_pull_up', hang(leg=(-88, -115), toe=-20), {**UP, 'leg': (-80, -110)}, still=bar(124), gear=[band((124, 186), 'foot')])
_p('chin_up', hang(), UP, still=bar(124))
_front_bar = [('gear', 6, [(20, 186), (220, 186)]), ('place', 4, [(20, 0), (20, 186)]), ('place', 4, [(220, 0), (220, 186)])]
_hang_front = {'hip': (120, 88), 'hand': (163, 186), 'leg': (-88, -92, 1, .7), 'toe': -80}
_p('pull_up', _hang_front, {'hip': (120, 126)}, view='front', still=_front_bar)
_l = {'leg': (2, 2), 'toe': 60}
_p('l_pull_up', hang(**_l), {**UP, **_l}, still=bar(124))
_p('archer_pull_up', {**_hang_front, 'hand': (172, 186), 'hand2': (68, 186), 'hip': (120, 94)}, {'hip': (139, 126)}, view='front', still=_front_bar)
_p('band_pulldown', {'hip': (100, 48), 'leg': (-90, 180), 'toe': 180, 'hand': (126, 146)}, {'hand': (116, 104)}, still=[('gear', 8, [(140, 204)])], gear=[band('hand', (140, 204))])
_p('lat_pulldown', {'hip': (98, 52), 't': 98, 'foot': (134, 5), 'hand': (112, 152)}, {'t': 106, 'hand': (106, 108)},
   still=[*box(76, 118, 42), ('place', 4, [(196, 0), (196, 205), (122, 205)])], gear=[band('hand', (122, 205)), dumbbell()])

# ── Back ────────────────────────────────────────────────────────────────────
_p('prone_y', on_front(arm=(-3, -3)), {'arm': (20, 20), 'n': 12})
_from_above = {'hip': (120, 92), 'leg': (-86, -88), 'toe': -100}
_p('reverse_snow_angel', {**_from_above, 'arm': (78, 82)}, {'arm': (-72, -80)}, view='above', still=MAT, secs=1.6)
_p('floor_pull', on_front(hip=(97, 9), hand=(196, 5), eb=-1), {'hip': (128, 9)}, gear=[lambda j: [('gear', 5, [(j['hip'][0] - 18, 1), (j['hip'][0] + 34, 1)])]])
_p('elbow_lift', on_back(arm=(-8, 88)), {'t': 163, 'arm': (-40, 88), 'n': 165})
_p('swimmer', on_front(arm=(20, 20), arm2=(-3, -3), leg2=(163, 163), toe2=163, n=12), {'arm': (-3, -3), 'arm2': (20, 20), 'leg': (163, 163), 'leg2': (180, 180), 'toe': 163, 'toe2': 180}, hold=0.4)

# ── Squat ───────────────────────────────────────────────────────────────────
_up = {'hip': (112, 87), 'foot': (114, 5), 'arm': (-85, -80)}
_down = {'hip': (80, 40), 't': 58, 'n': 75, 'arm': (5, 5)}
_p('chair_squat', _up, {**_down, 'hip': (76, 54), 't': 62}, still=chair(44, 86, back=46))
_p('squat', _up, _down)
_p('tempo_squat', _up, {**_down, 'hip': (82, 34)}, secs=2.6, hold=0.6)
_p('jump_squat', {**_up, **_down, 'arm': (-120, -100)}, {'hip': (112, 103), 't': 90, 'n': 90, 'arm': (70, 80), 'foot': (112, 21), 'toe': -60}, secs=0.6, hold=0.15)
_p('cossack_squat', {'hip': (120, 76), 'hand': (124, 104), 'hand2': (116, 104), 'foot': (168, 5), 'foot2': (72, 5)}, {'hip': (84, 38), 't': 84, 'hand': (94, 66), 'hand2': (86, 66)}, view='front')
_p('shrimp_squat', {**_up, 'arm': (0, 0), 'leg2': (-95, 105), 'toe2': 150, 'hand2': 'foot2'}, {'hip': (88, 42), 't': 60, 'n': 80, 'leg2': (-122, 72)})
_p('pistol_squat', {**_up, 'arm': (0, 0), 'leg2': (-65, -60), 'toe2': 20}, {'hip': (90, 28), 't': 55, 'n': 75, 'leg2': (4, 4), 'toe2': 70})
_p('goblet_squat', {**_up, 'arm': None, 'hand': (130, 120)}, {**_down, 'arm': None, 'hand': (128, 70)}, gear=[kettlebell()])
_p('back_squat', {**_up, 'arm': (-60, 140)}, {**_down, 'arm': (-85, 110)}, gear=[barbell('nape')])
_p('leg_press', {'hip': (82, 32), 't': 130, 'n': 118, 'foot': (146, 80), 'toe': 125, 'arm': (-70, -30)}, {'foot': (116, 62)},
   still=[('place', 5, [(98, 20), (74, 20), (38, 66)]), ('place', 4, [(74, 0), (74, 20)]), ('place', 3, [(110, 20), (200, 78), (200, 0)])], gear=[plate('sole', 125)])

# ── Hinge ───────────────────────────────────────────────────────────────────
_p('glute_bridge', on_back(), bridge(38), hold=0.5)
_sofa = {'n': 170, 'arm': (-20, 0), 'foot': (150, 5)}
_p('hip_thrust_chair', {**_sofa, 'hip': (104, 22), 't': 144}, {'hip': (112, 50), 't': 180}, still=box(26, 74, 40), hold=0.5)
_p('single_leg_bridge', on_back(leg2=(41, 41), toe2=110), bridge(38, leg2=(24, 24)))
_p('hamstring_walkout', bridge(36, foot=(136, 5)), bridge(20, foot=(184, 7), toe=60), secs=1.8)
_p('single_leg_deadlift', {**_up, 'leg2': (-94, -98), 'arm': (-90, -88)}, {'hip': (110, 85), 't': 4, 'n': 8, 'leg2': (-180, -180), 'toe2': -110})
_p('towel_leg_curl', bridge(38, foot=(140, 7), toe=50), bridge(18, foot=(186, 7)), gear=[lambda j: [('gear', 5, [(j['foot'][0] - 12, 1), (j['foot'][0] + 12, 1)])]])
_kneel = {'leg': (-90, 180), 'toe': 180}
_p('nordic_lower', {**_kneel, 'hip': (85, 48), 't': 90, 'arm': (-60, 60)}, {'hip': at(85, 6, 42, 42), 't': 42, 'leg': (222, 180), 'arm': (-60, 30)},
   still=[('place', 4, [(8, 0), (8, 40), (56, 40), (56, 15), (14, 15)])], secs=2.6)
_p('band_good_morning', {'arm': (-70, 120), 'hip': (112, 87), 'foot': (114, 5)}, {'hip': (90, 82), 't': 15, 'n': 22, 'arm': (-120, 60)}, gear=[band('toes', 'nape')])
_rdl = [{**_up, 'arm': (-88, -84)}, {'hip': (88, 80), 't': 20, 'n': 28, 'arm': (-92, -90)}]
_p('dumbbell_rdl', *_rdl, gear=[dumbbell()])
_p('kettlebell_deadlift', {'hip': (82, 56), 't': 38, 'n': 50, 'foot': (110, 5), 'arm': (-90, -88)}, {'hip': (112, 87), 't': 90, 'n': 90}, gear=[kettlebell()])
_p('kettlebell_swing', {'hip': (86, 74), 't': 20, 'n': 32, 'foot': (112, 5), 'arm': (-140, -140)}, {'hip': (114, 87), 't': 92, 'n': 90, 'arm': (0, 2)}, gear=[lambda j: kettlebell(down=degrees(atan2(j['hand'][1] - j['shoulder'][1], j['hand'][0] - j['shoulder'][0])))(j)], secs=0.7, hold=0.1)
_p('deadlift', {'hip': (80, 50), 't': 38, 'n': 48, 'foot': (110, 5), 'hand': (122, 26)}, {'hip': (112, 87), 't': 90, 'n': 90, 'hand': (120, 83)}, gear=[barbell(r=21)])
_p('leg_curl', on_front(hip=(112, 57), n=0, arm=(-70, -110)), {'leg': (180, 100), 'toe': 60}, still=box(84, 196, 45), gear=[lambda j: [('gear', 12, [(j['foot'][0] + (j['toes'][0] - j['foot'][0]) * -.3, j['foot'][1] + 8)])]])

# ── One leg ─────────────────────────────────────────────────────────────────


def _step_up(h):
    return ({'hip': (110, 86), 't': 84, 'foot': (146, h + 5), 'foot2': (102, 5)}, {'hip': (144, h + 87), 't': 90, 'foot2': (134, h + 14), 'toe2': -30})


_p('low_step_up', *_step_up(20), still=box(130, 184, 20))
_p('reverse_lunge', {'hip': (128, 87), 'foot': (130, 5), 'foot2': (128, 5)}, {'hip': (106, 48), 'foot2': (54, 14), 'toe2': -60})
_split = {'foot': (152, 5), 'foot2': (66, 14), 'toe2': -60}
_p('split_squat', {**_split, 'hip': (110, 76)}, {'hip': (110, 47)})
_p('rear_foot_split_squat', {'foot': (140, 5), 'foot2': (52, 54), 'toe2': -150, 'hip': (118, 84), 't': 86}, {'hip': (110, 52), 't': 78}, still=chair(20, 66))
_air = {'hip': (110, 102), 'foot': (126, 28), 'foot2': (98, 30), 'toe': -40, 'toe2': -60, 'arm': (-60, 0), 'arm2': (-120, -60)}
_lunge = {'hip': (110, 48), 'foot': (152, 5), 'foot2': (60, 14), 'toe': 0, 'toe2': -60, 'arm': (-120, -50), 'arm2': (-60, 30)}
_other = {**{a: _lunge[b] for a, b in (('foot', 'foot2'), ('foot2', 'foot'), ('toe', 'toe2'), ('toe2', 'toe'), ('arm', 'arm2'), ('arm2', 'arm'))}, 'hip': (110, 48)}
_p('jump_lunge', _lunge, _air, _other, _air, loop=True, secs=0.45, hold=0.12)
_p('single_leg_box_squat', {**_up, 'arm': (0, 0), 'leg2': (-65, -60), 'toe2': 20}, {'hip': (76, 54), 't': 60, 'n': 75, 'leg2': (-10, -10), 'toe2': 60}, still=chair(44, 86, back=46))
_p('dumbbell_lunge', {'hip': (128, 87), 'foot': (130, 5), 'foot2': (128, 5)}, {'hip': (106, 48), 'foot2': (54, 14), 'toe2': -60}, gear=[dumbbell()])
_p('dumbbell_step_up', *_step_up(34), still=box(130, 184, 34), gear=[dumbbell()])

# ── Calves ──────────────────────────────────────────────────────────────────
_raised = {'foot': (125, 15), 'toe': -58}
_p('calf_raise', {'hand': (158, 122)}, {'hip': (125, 98), **_raised, 'hand': (158, 126)}, still=wall(163), hold=0.4)
_edge = {'hip': (118, 102), 'foot': (120, 20), 'toe': 25, 'leg2': (-80, -140), 'toe2': -100}
_edge_up = {'hip': (125, 118), 'foot': (126, 36), 'toe': -55}
_p('single_calf_raise', {**_edge, 'hand': (158, 134)}, {**_edge_up, 'hand': (158, 142)}, still=[*wall(163), *box(127, 161, 19)], hold=0.4)
_p('bent_calf_raise', {'hip': (106, 80), 't': 84, 'foot': (112, 5), 'leg2': (-70, -140), 'toe2': -100, 'hand': (152, 122)},
   {'hip': (110, 90), 'foot': (118, 15), 'toe': -58, 'hand': (152, 126)}, still=wall(157), hold=0.4)
_p('dumbbell_calf_raise', {**_edge, 'arm2': (30, 10)}, _edge_up, still=[*wall(172), *box(127, 170, 19)], gear=[dumbbell()], hold=0.4)

# ── Core ────────────────────────────────────────────────────────────────────
_bug = on_back(arm=(90, 90), arm2=(90, 90), leg=(90, 0), leg2=(90, 0), toe=70, toe2=70)
_p('dead_bug', _bug, {'arm': (172, 172), 'leg2': (10, 8)}, _bug, {'arm2': (172, 172), 'leg': (10, 8), 'arm': (90, 90), 'leg2': (90, 0)}, loop=True)
_four = on_knees(arm=(-88, -88), arm2=(-88, -88), leg2=(-90, 180), toe2=180)
_p('bird_dog', _four, {'arm': (4, 4), 'leg2': (-180, 180), 'toe2': 250}, _four, {'arm2': (4, 4), 'leg': (-180, 180), 'toe': 250, 'arm': (-88, -88), 'leg2': (-90, 180), 'toe2': 180}, loop=True, hold=0.5)
_p('knee_plank', {'hip': at(70, 6, 17, 42), 't': 17, 'n': 8, 'leg': (197, 160), 'toe': 165, 'arm': (-88, 0)})
_p('plank', straight((28, 14), 8.2, arm=(-88, 0), n=2, **TOES))
_p('side_plank', straight((30, 8), 10.5, arm=(92, 90), arm2=(-90, -90, 1, .2), toe=-20))
_p('hollow_hold', on_back(t=163, n=158, arm=(166, 166), leg=(16, 16), toe=40, hip=(116, 9)))
_p('hanging_knee_raise', hang(leg=(-70, -125)), {'leg': (35, -75), 'toe': -40, 't': 97}, still=bar(124))
_p('v_up', on_back(hip=(118, 9), arm=(178, 178), leg=(2, 2), toe=60), {'t': 122, 'n': 112, 'arm': (32, 32), 'leg': (58, 58), 'toe': 90})
_p('l_sit', {'hip': (114, 42), 'hand': (116, 37), 'leg': (2, 2), 'toe': 50}, still=rail(116, 35))
_p('long_plank', straight((22, 14), 2.5, arm=(-32, 0), n=0, **TOES))
_p('hanging_leg_raise', hang(leg=(-70, -125)), {'leg': (8, 8), 'toe': 40, 't': 97}, still=bar(124))


def _flag(angle):
    return {'hip': at(66, 46, angle, BACK), 't': 180 + angle, 'n': 180, 'hand': (30, 42), 'leg': (angle, angle), 'toe': angle + 20}


_p('dragon_flag_lower', _flag(62), _flag(12), still=box(18, 100, 36), secs=2.2)
_p('band_antirotation', {'hip': (140, 82), 'ts': .25, 'hand': (138, 116), 'hand2': (134, 116), 'leg': (0, 0, 0, 0), 'toe': 90}, {'hand': (138, 146), 'hand2': (134, 146)},
   view='above', still=[('place', 12, [(24, 130)])], gear=[band('hand', (24, 130))])
_walk = {'foot': (142, 5), 'foot2': (98, 12), 'toe': 10, 'toe2': -40, 'hip': (120, 84), 'arm2': (-70, -45)}
_pass = {'foot': (118, 5), 'foot2': (112, 22), 'toe': 0, 'toe2': -40, 'hip': (120, 87), 'arm2': (-90, -80)}
_walk2 = {'foot': (98, 12), 'foot2': (142, 5), 'toe': -40, 'toe2': 10, 'hip': (120, 84), 'arm2': (-115, -100)}
_pass2 = {'foot': (112, 22), 'foot2': (118, 5), 'toe': -40, 'toe2': 0, 'hip': (120, 87), 'arm2': (-90, -80)}
_p('suitcase_carry', _walk, _pass, _walk2, _pass2, gear=[dumbbell()], loop=True, secs=0.4, hold=0, even=True)

# ── Arms ────────────────────────────────────────────────────────────────────
_curl = [{'arm': (-92, -86)}, {'arm': (-84, 62)}]
_p('band_curl', *_curl, gear=[band('toes', 'hand')])
_p('dumbbell_curl', *_curl, gear=[dumbbell()])
_p('dumbbell_triceps', {'arm': (88, 92)}, {'arm': (84, 222)}, gear=[dumbbell(angle=90)])
_p('ring_curl', straight((140, 6), 118, (126, 148), **_lean), straight((140, 6), 103), still=ring(126, 148))

# ── Quick movements ─────────────────────────────────────────────────────────


def _march(knee, foot, **kw):
    """One knee up, then the other."""
    a = {'leg': (knee, foot), 'leg2': (-90, -90), 'arm': (-115, -30), 'arm2': (-60, 35), 'toe': -20, 'toe2': 0, **kw}
    b = {**{x: a[x + '2'] for x in ('leg', 'arm', 'toe')}, **{x + '2': a[x] for x in ('leg', 'arm', 'toe')}}
    return a, b


_p('march', *_march(0, -92), secs=0.6, hold=0.1)
_p('light_march', *_march(-40, -100), secs=0.6, hold=0.1)
_p('high_knees', *_march(4, -95, hip=(120, 92)), secs=0.3, hold=0)
_box = {'hip': (112, 82), 'foot': (134, 5), 'foot2': (92, 8), 'toe2': -20, 't': 86}
_guard = (-55, 78)
_p('shadow_boxing', {**_box, 'arm': _guard, 'arm2': _guard}, {'arm': (0, 0), 't': 82, 'arm2': _guard}, {'arm': _guard, 't': 86}, {'arm2': (0, 0), 't': 82}, loop=True, secs=0.3, hold=0.1)
_rest = {'arm': (-80, -84), 'foot': (128, 5), 'foot2': (112, 5), 'arm2': (260, 264), 'hip': (120, 87)}
_high = {'arm': (62, 82), 'arm2': (118, 98)}
_p('step_jack', _rest, {**_high, 'foot': (164, 5), 'hip': (130, 82)}, _rest, {**_high, 'foot': (128, 5), 'foot2': (76, 5), 'hip': (110, 82)}, view='front', loop=True, secs=0.45, hold=0.1)
_p('jumping_jack', _rest, {**_high, 'foot': (156, 5), 'foot2': (84, 5), 'hip': (120, 80)}, view='front', secs=0.4, hold=0.08)
_climb = straight((28, 14), 19.3, (156, 4))
_climb = {'hip': _climb['hip'], 't': _climb['t'], 'hand': (156, 4), 'leg': (199, 199), 'leg2': (352, 212), 'toe': -70, 'toe2': -100}
_p('mountain_climber', _climb, {'leg': (300, 190), 'leg2': (300, 190), 'toe': -80, 'toe2': -80}, {'leg': (352, 212), 'leg2': (199, 199), 'toe': -100, 'toe2': -70}, secs=0.25, hold=0.03)
_crouch = {'hip': (100, 42), 't': 12, 'n': 25, 'hand': (152, 5), 'foot': (118, 5), 'toe': 0}
_plank = {**straight((26, 14), 19.8, (152, 5), **TOES), 'n': 12}
_stand_hand = {'hip': (118, 87), 't': 90, 'n': 90, 'hand': (124, 84), 'foot': (118, 5), 'toe': 0}
_jump = {'hip': (118, 104), 't': 90, 'n': 90, 'hand': (126, 206), 'foot': (118, 22), 'toe': -60}
_reach = {**_stand_hand, 'hand': (164, 118)}               # the arms come up in front
_p('burpee', _stand_hand, _crouch, _plank, _crouch, _reach, _jump, loop=True, secs=0.5, hold=0.1)
_p('burpee_press_up', _stand_hand, _crouch, _plank, {**straight((26, 14), 4), 'n': 4}, _plank, _crouch, _reach, _jump, loop=True, secs=0.5, hold=0.1)

# ── Warm-up ─────────────────────────────────────────────────────────────────
_p('arm_circles', *({'arm': (a, a)} for a in (-90, 0, 90, 180, 270)), loop=None, secs=0.6, hold=0, even=True)
_hips = {'hand': 'waist', 'foot': (136, 5), 'foot2': (104, 5)}
_p('hip_circles', {**_hips, 'hip': (133, 83), 't': 104}, {'hip': (120, 78), 't': 90}, {'hip': (107, 83), 't': 76}, {'hip': (120, 86), 't': 90}, view='front', loop=True, secs=0.6, hold=0)
_p('leg_swings', {'leg': (-38, -42), 'toe': 20, 'foot2': (118, 5), 'toe2': 0, 'hand2': (164, 122), 'arm': (-100, -90)}, {'leg': (-128, -140), 'toe': -70}, still=wall(169), secs=0.8, hold=0)
_p('cat_cow', on_knees(c=15, n=-55), {'c': -11, 'n': 35}, secs=1.8, hold=0.4)


def _fold(x):
    return {'hip': (x - 12, 86), 'foot': (x, 5), 't': -62, 'n': -75, 'hand': (x + 26, 5), 'toe': 0}


_p('inchworm', {'hip': (52, 87), 'foot': (52, 5), 'hand': (58, 84), 'n': 90}, _fold(52), {**straight((52, 14), 19.3, (180, 4), **TOES), 'n': 8}, _fold(154),
   {'hip': (154, 87), 't': 90, 'n': 90, 'hand': (160, 84)}, loop=None, secs=1.2)

# ── Stretches: most of them do not move ─────────────────────────────────────
_p('hip_flexor_stretch', {'hip': (116, 45), 't': 95, 'foot': (156, 5), 'leg2': (-112, 180), 'toe2': 180, 'hand': (150, 56)}, still=[('gear', 6, [(90, 2), (112, 2)])])
_p('hamstring_stretch', on_back(leg=(82, 82), toe=170, leg2=(0, 0), toe2=70, hand=(112, 42)))
_p('calf_stretch', {'hip': (128, 82), 't': 74, 'foot2': (84, 5), 'foot': (144, 5), 'hand': (190, 128)}, still=wall(196))
_p('figure_four', on_back(leg2=(72, -8), toe2=60, leg=(32, 146, .8, .7), toe=170, hand=(113, 34)))
_p('quad_stretch', on_back(n=172, leg2=(0, 0), toe2=-20, leg=(2, 166), toe=150, hand='foot', arm2=(185, 160)))
_p('butterfly', {'hip': (120, 12), 'leg': (14, 190, 1, .92), 'toe': 200, 'hand': (127, 16)}, view='front')
_p('deep_squat_hold', {'hip': (86, 28), 't': 66, 'n': 80, 'foot': (116, 5), 'hand': (146, 78)})
_p('childs_pose', {'hip': (70, 26), 't': -8, 'c': 6, 'n': -18, 'leg': (-26, 180), 'toe': 180, 'hand': (173, 4), 'eb': -1})
_p('doorway_stretch', {'arm': (4, 88), 'hip': (120, 85), 'foot': (128, 5)}, view='front', still=[('place', 5, [(172, 0), (172, 206), (68, 206), (68, 0)])])
_p('thread_needle', on_knees(t=-36, n=-20, arm=(186, 184), arm2=(8, -6)))
_p('cobra', on_front(hip=(97, 11), t=46, c=-6, n=70, hand=(145, 4)))
_p('spinal_twist', {'hip': (120, 110), 'arm': (2, 0), 'leg': (4, -96, .9, 1), 'leg2': (-14, -104, 1, 1), 'toe': -60, 'toe2': -60}, view='above', still=[('place', 3, [(48, 2), (192, 2), (192, 206), (48, 206), (48, 2)])])
_p('downward_dog', {'foot': (60, 8), 'hip': (102, 80), 't': -40, 'hand': (183, 12), 'n': -55, 'toe': -20})
_p('worlds_greatest', {'hip': (106, 40), 't': 24, 'foot': (164, 5), 'foot2': (28, 14), 'toe2': -60, 'hand2': (152, 6), 'arm': (-88, -88), 'n': 30}, {'arm': (92, 92), 'n': 50}, secs=1.6, hold=0.8)
_p('triceps_stretch', {'arm': (82, 222), 'hand2': 'elbow'}, view='front')


# ── From a pose to lines ────────────────────────────────────────────────────

def _limb(start, spec, target, lengths, bend, joints):
    """The middle joint and the end of an arm or a leg."""
    if target is None:
        a, b, *k = spec
        ka, kb = k or (1, 1)
        mid = at(*start, a, lengths[0] * ka)
        return mid, at(*mid, b, lengths[1] * kb)
    if isinstance(target, str):
        target = joints[target]
    (l1, l2), dx, dy = lengths, target[0] - start[0], target[1] - start[1]
    d = hypot(dx, dy)
    if d >= l1 + l2:                                       # a little too far away: the limb is straight, and longer
        return (start[0] + dx * l1 / (l1 + l2), start[1] + dy * l1 / (l1 + l2)), target
    off = acos(max(-1, min(1, (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d)))) if d else 0
    return at(*start, degrees(atan2(dy, dx) + bend * off), l1), target


def _joints(p, view):
    """The place of each joint in a pose."""
    side, x, y = view == 'side', *p['hip']
    j = {'hip': (x, y), 'shoulder': at(x, y, p['t'], BACK * p['ts'])}
    j['head'] = at(*j['shoulder'], p['t'] if p['n'] is None else p['n'], NECK)
    j['nape'] = at(*j['shoulder'], p['t'] + 60, 9)
    j['behind'] = at(*at(*j['shoulder'], p['t'], -8), p['t'] + 90, 10)
    j['middle'] = at(*at(x, y, p['t'], BACK * p['ts'] / 2), p['t'] + 90, p['c'])
    for far, s in (('', 1), ('2', -1)):
        j['hip2' if far else 'hip1'] = (x, y) if side else at(x, y, p['t'] - 90, s * HIPS)
        j['shoulder2' if far else 'shoulder1'] = j['shoulder'] if side else at(*j['shoulder'], p['t'] - 90, s * SHOULDERS)
        j['waist' + far] = (x + s * 12, y + 6)
    for far, s in (('', 1), ('2', -1)):
        mirror = not side and far
        for end, mid, root, spec, lengths, bend in (('foot', 'knee', 'hip', 'leg', (THIGH, SHIN), 1), ('hand', 'elbow', 'shoulder', 'arm', (UPPER, FORE), -1)):
            b = 'kb' if end == 'foot' else 'eb'
            own = p.get(end + far) is not None or p.get(spec + far) is not None
            target, angles = (p.get(end + far), p.get(spec + far)) if own else (p.get(end), p.get(spec))
            if mirror and not own:
                target = target + '2' if isinstance(target, str) else (2 * p['hip'][0] - target[0], target[1]) if target else None
                angles = (180 - angles[0], 180 - angles[1], *angles[2:]) if angles else None
            flip, start = p.get(b + far) or p[b], j[root + (far or '1')]
            j[mid + far], j[end + far] = _limb(start, angles, target, lengths, bend * flip, j)
            if not side and target:                        # from the front, an elbow and a knee bend out
                other = _limb(start, angles, target, lengths, -bend * flip, j)[0]
                if (other[0] - j[mid + far][0]) * s * flip > 0:
                    j[mid + far] = other
        toe = p.get('toe2') if far else p['toe']
        if toe is None:
            toe = 180 - p['toe'] if mirror else p['toe']
        if not side and p.get('foot') and p['toe'] == 0:
            toe = -35 if not far else 215                  # seen from the front, a foot on the floor points at you
        j['toes' + far] = at(*j['foot' + far], toe, FOOT if side else FOOT * .6)
        if view == 'above' and p.get('leg') and p['leg'][2:] == (0, 0):
            j['toes' + far] = at(*j['foot' + far], 90, 0)
    if view != 'above':                                    # a foot on its way forward does not go through the floor
        j = {k: (x, max(y, 4)) for k, (x, y) in j.items()}
    j['sole'] = at(*at(*j['foot'], p['toe'], FOOT / 2), p['toe'] - 90, 9)
    return j


def _figure(p, view):
    j = _joints(p, view)
    arm, leg = (lambda f: [j['shoulder' + (f or '1')], j['elbow' + f], j['hand' + f]]), (lambda f: [j['hip' + (f or '1')], j['knee' + f], j['foot' + f], j['toes' + f]])
    if view == 'side':
        # the middle of the back is on a curve through the three points
        (ax, ay), (mx, my), (bx, by) = j['hip'], j['middle'], j['shoulder']
        cx, cy = 2 * mx - (ax + bx) / 2, 2 * my - (ay + by) / 2
        back = [((1 - t) ** 2 * ax + 2 * t * (1 - t) * cx + t * t * bx, (1 - t) ** 2 * ay + 2 * t * (1 - t) * cy + t * t * by) for t in (0, .25, .5, .75, 1)]
        lines = [('far', 'leg', leg('2')), ('far', 'arm', arm('2')), ('body', 'back', back), ('body', 'head', [j['head']]), ('body', 'leg', leg('')), ('body', 'arm', arm(''))]
    else:
        top, low = j['shoulder'], j['hip']
        lines = [('body', 'front', [j['shoulder2'], j['shoulder1'], j['hip1'], j['hip2'], j['shoulder2'], top, low]), ('body', 'leg', leg('')), ('body', 'leg', leg('2')),
                 ('body', 'arm', arm('')), ('body', 'arm', arm('2')), ('body', 'head', [j['head']])]
    return [(part, WIDTHS[w], points) for part, w, points in lines], j


def _full(poses):
    """Each pose with all that it did not change. An arm with a new place for the hand no longer has its angles, and the other way round."""
    now, out = dict(STAND), []
    for p in poses:
        now = dict(now)
        for a, b in (('arm', 'hand'), ('leg', 'foot')):
            for far in ('', '2'):
                for x, y in ((a, b), (b, a)):
                    if p.get(x + far) is not None:
                        now[y + far] = None
        now.update({k: v for k, v in p.items() if v is not None or k not in ('arm', 'hand', 'leg', 'foot')})
        out.append(now)
    return out


def _between(a, b, t):
    """The pose at t (0 to 1) between two poses. A limb goes to its place if one of the two poses has a place for it."""
    out = {}
    for k in a.keys() | b.keys():
        x, y = a.get(k), b.get(k)
        if x is None or y is None or isinstance(x, str) or isinstance(y, str):
            out[k] = x if t < 1 and x is not None else y
        elif isinstance(x, tuple):
            if len(x) != len(y):
                x, y = x + (1, 1) * (len(x) == 2), y + (1, 1) * (len(y) == 2)
            out[k] = tuple(m + (n - m) * t for m, n in zip(x, y))
        else:
            out[k] = x + (y - x) * t
    if a.get('n') is None and b.get('n') is not None or b.get('n') is None and a.get('n') is not None:
        x, y = (p['t'] if p.get('n') is None else p['n'] for p in (a, b))
        out['n'] = x + (y - x) * t
    return out


def frame_ms(pic):
    return FRAME_MS if pic.secs > 0.8 else FRAME_MS // 2   # a quick movement needs more frames, or its arms become short between them


def _sequence(pic, poses):
    """The poses of one time through the movement, frame_ms apart."""
    if len(poses) == 1:
        return poses
    order = [*poses, poses[0]] if pic.loop else poses if pic.loop is None else [*poses, *poses[-2::-1]]
    out, moves, holds = [], max(2, ceil(pic.secs * 1000 / frame_ms(pic))), round(pic.hold * 1000 / frame_ms(pic))
    for a, b in zip(order, order[1:]):
        out += [a] * holds
        out += [_between(a, b, i / moves if pic.even else (1 - cos(pi * i / moves)) / 2) for i in range(moves)]
    return out


def _flat(points):
    """x, y, x, y in whole numbers, with y down as on a screen."""
    return [round(v) for x, y in points for v in (x, FLOOR - y)]


@lru_cache(maxsize=None)
def data(id):
    """What to draw: {width, height, frame_ms, still: [{part, width, points}], lines: [{part, width, edge}], frames: [[points of each line], ...]}, or
    None for an exercise without a picture. points is x, y, x, y in the units of width and height, with y down. Each line has round ends, and one
    point is a dot. part: 'place' (floor, wall, chair), 'gear', 'far' (the arm and the leg on the far side) or 'body'. edge is True for an
    arm in front of the body: draw it first in the colour of the page and EDGE wider, so that you can see it. First draw still, then lines in their
    sequence. After the last frame comes the first, and an exercise without a movement has one frame."""
    pic = POSES.get(id)
    if not pic:
        return None
    held = [line for line in pic.still if line[0] == 'gear']            # in front of the hands
    frames = []
    for p in _sequence(pic, _full(pic.poses)):
        lines, j = _figure(p, pic.view)
        frames.append([*lines, *held, *(line for g in pic.gear for line in g(j))])
    names = [(part, width) for part, width, _ in frames[0]]
    points = [[_flat(line[2]) for line in f] for f in frames]
    # the far arm or leg is not drawn if the near one always hides it
    near = {0: 4, 1: 5} if pic.view == 'side' else {}
    keep = [i for i in range(len(names)) if i not in near or any(f[i] != f[near[i]] for f in points)]
    floor = [] if pic.view == 'above' else [('place', 3, [(4, -2), (236, -2)])]
    return {'width': WIDTH, 'height': HEIGHT, 'frame_ms': frame_ms(pic),
            'still': [{'part': part, 'width': w, 'points': _flat(pts)} for part, w, pts in (*floor, *pic.still) if part != 'gear'],
            'lines': [{'part': names[i][0], 'width': names[i][1], 'edge': names[i] == ('body', WIDTHS['arm'])} for i in keep], 'frames': [[f[i] for i in keep] for f in points]}


@lru_cache(maxsize=None)
def svg(id):
    """data() for the macro exercise_picture (templates/_training.html): {width, height, secs, lines: [{part, width, points, values}]}. values has
    all the frames of a line that moves, and the first one again, as an <animate> wants them."""
    p = data(id)
    if not p:
        return None
    lines = [{**x, 'points': _words(x['points'])} for x in p['still']]
    for i, line in enumerate(p['lines']):
        words = [_words(f[i]) for f in p['frames']]
        drawn = {'part': line['part'], 'width': line['width'], 'points': words[0], 'values': ';'.join([*words, words[0]]) if len(set(words)) > 1 else None}
        lines += [{**drawn, 'part': 'edge', 'width': line['width'] + EDGE}, drawn] if line['edge'] else [drawn]
    return {'width': p['width'], 'height': p['height'], 'secs': round(len(p['frames']) * p['frame_ms'] / 1000, 2), 'lines': lines}


def _words(points):
    if len(points) == 2:
        points = points * 2                                # a polyline with one point draws nothing
    return ' '.join(map(str, points))


def for_apps(ids=None):
    """For GET /api/v1/exercises: the exercises with these ids, or all of them, each with how to do it and its picture."""
    found = exercises.BY_ID.values() if ids is None else [exercises.BY_ID[i] for i in dict.fromkeys(ids) if i in exercises.BY_ID]
    return [{'id': e.id, 'name': e.name, 'muscles': e.muscles, 'how': e.how, 'hold': e.hold, 'each_side': e.each_side, 'picture': data(e.id)} for e in found]
