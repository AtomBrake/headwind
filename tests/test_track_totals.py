"""The distance, moving time and climb of a GPX recording: along the ground, as the apps count them (ios/Shared/RideTracker.swift), under the id it
always had; and Core Location's "speed not known" (-1) in a FIT from Strava's iPhone app. Tracks made here."""
import json
import struct
from datetime import datetime, timedelta, timezone

import pytest

from services import parser, workouts
from tests.test_unread_files import FIT_EPOCH, _crc

START = datetime(2026, 1, 10, 9, tzinfo=timezone.utc)
M = 1 / 111_194.93                          # degrees of latitude in a metre, on _haversine's sphere


def gpx(segments, creator='t', kind='cycling'):
    """segments: lists of (seconds, metres north, altitude)."""
    pts = ''.join('<trkseg>' + ''.join(
        f'<trkpt lat="{50 + m * M:.9f}" lon="0"><ele>{ele}</ele><time>{(START + timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ")}</time></trkpt>'
        for s, m, ele in seg) + '</trkseg>' for seg in segments)
    return (f'<?xml version="1.0"?><gpx version="1.1" creator="{creator}" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>t</name>'
            f'<type>{kind}</type>{pts}</trk></gpx>').encode()


NOISY = [(s, s * 3, 100 + 1.5 * (s % 2)) for s in range(601)]       # 1,800 m at 3 m/s on the flat, the altitude 1.5 m up and down each second


@pytest.mark.parametrize('kind', ['cycling', 'running'])
def test_altitude_noise_adds_no_distance(kind):
    act = parser.parse_gpx(gpx([NOISY], kind=kind))
    assert act['distance'] == pytest.approx(1800, abs=1)
    assert act['distance'] == pytest.approx(json.loads(act['streams'])['distance']['data'][-1], abs=1)     # the chart ends at the same figure


def test_the_id_is_still_made_from_the_distance_it_always_was():
    act = parser.parse_gpx(gpx([NOISY]))
    assert act['idDistance'] > 1950                                 # with the altitude's noise in it, as before
    assert act['id'] == 'imp_5866aefb022b2a'                                 # what Headwind saved this file as before: never to be changed to make a test pass


def test_a_recording_on_foot_sent_again_without_a_client_id_is_the_same_one(monkeypatch):
    asked = []

    def known(wid):
        asked.append(wid)
        return {'id': wid}
    monkeypatch.setattr(workouts, '_get', known)
    data = gpx([NOISY], kind='running')
    _, created = workouts.save_from_gpx(1, data, sport='Run')
    old = parser.parse_gpx(data, stopped_speed=0.2)['idDistance']
    assert not created and asked == [workouts.track_id(1, f'2026-01-10T09:00:00|{round(old)}')] and round(old) > 1950


def test_a_pause_between_segments_counts_for_nothing():
    act = parser.parse_gpx(gpx([[(s, s * 5, 100) for s in range(11)], [(s, s * 5, 100) for s in range(600, 611)]]))
    assert act['distance'] == pytest.approx(100, abs=0.5) and act['movingTime'] == 20


def test_slow_is_moving_and_drift_at_a_stop_is_not():
    slow = [(s, s * 0.5, 100) for s in range(101)]                  # pushing the bike up a hill: 0.5 m/s
    still = [(100 + s, 50 + s * 0.1, 100) for s in range(1, 101)]   # drift: 0.1 m/s
    assert parser.parse_gpx(gpx([slow + still]))['movingTime'] == 100


def test_a_repeated_time_is_left_out():
    twice = [(0, 0, 100), (1, 5, 100), (1, 9, 100), (2, 10, 100)]
    act = parser.parse_gpx(gpx([twice]))
    assert act['distance'] == pytest.approx(10, abs=0.1) and act['movingTime'] == 2


@pytest.mark.parametrize('creator', parser.APP_CREATORS)
def test_the_climb_of_an_apps_ride_leaves_out_the_noise(creator):
    assert parser.parse_gpx(gpx([NOISY], creator))['totalElevationGain'] == 0
    hill = [(s, s * 3, 100 + s * 0.2) for s in range(301)]
    assert parser.parse_gpx(gpx([hill], creator))['totalElevationGain'] == pytest.approx(60, abs=4)


def test_the_climb_of_other_files_stays_as_it_was():
    assert parser.parse_gpx(gpx([NOISY], 'Headwind'))['totalElevationGain'] > 50      # an export of any activity, a Garmin's too


# ---------- FIT ----------

def fit(speeds):
    """A FIT with a position, a distance and a speed (field 6, mm/s) each second, at 5 m/s."""
    fields = ((253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85), (5, 4, 0x86), (6, 2, 0x84))
    body = bytearray(struct.pack('<BBBHB', 0x40, 0, 0, 20, len(fields)) + b''.join(struct.pack('BBB', *f) for f in fields))
    ts = int(START.timestamp()) - FIT_EPOCH
    for i, v in enumerate(speeds):
        body += struct.pack('<BIiiIH', 0, ts + i, round((50 + i * 5 * M) * 2 ** 31 / 180), 0, i * 500, round(v * 1000) & 0xFFFF)
    header = struct.pack('<BBHI4s', 14, 0x10, 2132, len(body), b'.FIT')
    out = header + struct.pack('<H', _crc(header)) + bytes(body)
    return out + struct.pack('<H', _crc(out))


def test_a_speed_the_phone_did_not_know_is_not_232_km_h():
    act = parser.parse_fit(fit([-1, -1] + [5] * 20 + [-1] + [6] * 20))
    speeds = json.loads(act['streams'])['velocity_smooth']['data']
    assert len(speeds) == 43 and set(speeds) == {5, 6}              # the gaps filled, as any other missing reading's
    assert act['maxSpeed'] == 6


def test_a_real_speed_stays():
    assert json.loads(parser.parse_fit(fit([5, 24.5, 5]))['streams'])['velocity_smooth']['data'] == [5, 24.5, 5]
