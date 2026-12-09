"""Conservative camera/sonar association; never claims an echo proves identity."""

from dataclasses import dataclass
import math
import time
import uuid
from zone_policy import GreenZone, zone_target


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def apparel_state(label):
    if label.startswith('Duke merch'):
        return 'duke_merch'
    if label.startswith('No Duke merch'):
        return 'no_duke_cue'
    return 'unknown'


@dataclass
class Geometry:
    hfov_deg: float = 60.0
    sonar_yaw_deg: float = 0.0
    sonar_pitch_deg: float = 0.0
    beam_deg: float = 15.0
    aligned: bool = False
    person_height_m: float | None = None
    fx: float | None = None
    fy: float | None = None
    cx: float | None = None
    cy: float | None = None
    calibrated: bool = False

    def __post_init__(self):
        if not 10 <= self.hfov_deg <= 150 or not 1 <= self.beam_deg <= 60:
            raise ValueError('invalid camera or sonar angle')
        if not all(finite(v) and abs(v) <= 75 for v in (self.sonar_yaw_deg, self.sonar_pitch_deg)):
            raise ValueError('invalid sensor alignment')
        if self.person_height_m is not None and not .5 <= self.person_height_m <= 2.5:
            raise ValueError('person height must be 0.5 to 2.5 meters')

    def intrinsics(self, width, height):
        fx = self.fx if self.fx is not None else width / (2 * math.tan(math.radians(self.hfov_deg / 2)))
        fy = self.fy if self.fy is not None else fx
        cx = self.cx if self.cx is not None else width / 2
        cy = self.cy if self.cy is not None else height / 2
        if not all(finite(v) for v in (fx, fy, cx, cy)) or fx <= 0 or fy <= 0:
            raise ValueError('invalid camera intrinsics')
        return fx, fy, cx, cy

    def angles(self, x, y, width, height):
        fx, fy, cx, cy = self.intrinsics(width, height)
        return (math.degrees(math.atan2(x - cx, fx)),
                math.degrees(math.atan2(y - cy, fy)))

    def intersects_beam(self, box, width, height):
        left, top = self.angles(box[0], box[1], width, height)
        right, bottom = self.angles(box[2], box[3], width, height)
        half = self.beam_deg / 2
        return (left <= self.sonar_yaw_deg + half and right >= self.sonar_yaw_deg - half
                and top <= self.sonar_pitch_deg + half and bottom >= self.sonar_pitch_deg - half)


def full_body_range(person, geometry, width, height):
    # optional rough scale check for an upright person of KNOWN height
    if geometry.person_height_m is None:
        return None
    box, points = person['box'], person.get('points', [])
    if len(points) != 17 or min(points[15][2], points[16][2]) < .5:
        return None
    if max(point[2] for point in points[:5]) < .5:
        return None
    if min(box[0], box[1], width - box[2], height - box[3]) < 6 or box[3] - box[1] < 80:
        return None
    body_pixels = box[3]-box[1]
    head_y = min(point[1] for point in points[:5] if point[2] >= .5)
    if (head_y > box[1] + .35*body_pixels
            or min(points[15][1], points[16][1]) < box[1] + .7*body_pixels):
        return None
    fx, fy, cx, cy = geometry.intrinsics(width, height)
    z = fy * geometry.person_height_m / (box[3] - box[1])
    yaw, pitch = geometry.angles(*person.get('anchor', [(box[0]+box[2])/2, (box[1]+box[3])/2]), width, height)
    return z * math.sqrt(1 + math.tan(math.radians(yaw))**2 + math.tan(math.radians(pitch))**2)


class Fusion:
    def __init__(self, geometry=None, allow_simulated=False, confirmations=3, zone_radius_m=4.0):
        self.geometry = geometry or Geometry()
        self.zone_radius_m = GreenZone(radius_m=zone_radius_m).radius_m
        self.allow_simulated, self.confirmations = allow_simulated, confirmations
        self.session, self.seq = uuid.uuid4().hex, 0
        self._reset()

    def _reset(self):
        self.candidate, self.hits, self.last_ping = None, 0, None
        self.last_distance = self.last_stamp = None

    def update(self, people, objects, width, height, frame_stamp, sensor, now=None):
        now = time.time() if now is None else now
        self.seq += 1
        geom = self.geometry
        rows = []
        for person in people:
            box = person['box']
            anchor = person.get('anchor', [(box[0]+box[2])/2, (box[1]+box[3])/2])
            yaw, pitch = geom.angles(*anchor, width, height)
            estimate = full_body_range(person, geom, width, height)
            rows.append({'id': int(person['id']), 'apparel': apparel_state(person['label']),
                         'label': person['label'], 'bearing_deg': round(yaw, 2),
                         'current_region_scores': {kind: round(float(score), 4)
                                                   for kind, score in person.get('region_scores', {}).items()
                                                   if finite(score)},
                         'pitch_deg': round(pitch, 2), 'box': list(map(float, box)),
                         'distance_m': None, 'x_right_m': None, 'forward_m': None,
                         'camera_size_estimate_m': round(estimate, 3) if estimate is not None else None,
                         'distance_check': 'unavailable', 'association': 'bearing_only',
                         'range_verified': False, 'range_captured_at': None})
        scene = []
        for obj in objects:
            box = obj['box']
            yaw, _ = geom.angles((box[0]+box[2])/2, (box[1]+box[3])/2, width, height)
            scene.append({'kind': obj['kind'], 'box': list(map(float, box)),
                          'bearing_deg': round(yaw, 2), 'distance_m': None,
                          'carried_by_person': obj.get('carried_by_person', False)})
        simulated = bool(sensor.get('simulated', False))
        packet = {'v': 1, 'type': 'vision_range_fusion', 'session': self.session,
                  'seq': self.seq, 'captured_at': frame_stamp, 'published_at': now,
                  'frame_id': 'camera_sensor_approx_2d', 'valid': False,
                  'camera_source': 'live',
                  'simulated': simulated, 'geometry_calibrated': geom.calibrated,
                  'alignment_confirmed': geom.aligned, 'status': 'no_range',
                  'green_zone': GreenZone(radius_m=self.zone_radius_m,
                                          center_bearing_deg=geom.sonar_yaw_deg,
                                          half_angle_deg=geom.beam_deg/2).packet(),
                  'people': rows, 'objects': scene, 'ultrasonic': {
                      'distance_m': None, 'captured_at': sensor.get('captured_at'),
                      'valid': False, 'reason': sensor.get('reason', 'not_connected'),
                      'session': sensor.get('session'), 'seq': sensor.get('seq'),
                      'diagnostic': sensor.get('diagnostic', {}),
                      'frame_delta_ms': round(1000*(frame_stamp-sensor['captured_at']),1)
                                        if finite(sensor.get('captured_at')) else None,
                      'yaw_deg': geom.sonar_yaw_deg, 'beam_deg': geom.beam_deg}}

        def finish():
            packet['zone_target'] = zone_target(packet, now)
            return packet

        def reject(reason):
            self._reset()
            packet['status'] = reason
            return finish()

        if not finite(frame_stamp) or not -.05 <= now - frame_stamp <= .5:
            packet['people'], packet['objects'] = [], []
            return reject('stale_camera')
        packet['valid'] = True
        if simulated and not self.allow_simulated:
            return reject('simulated_data_disabled')
        stamp, distance = sensor.get('captured_at'), sensor.get('distance_m')
        if sensor.get('valid') is not True or not finite(distance) or not .02 <= distance <= 4:
            return reject('ultrasonic_' + str(sensor.get('reason', 'invalid_or_stale')))
        if not finite(stamp) or not -.05 <= now-stamp <= .5:
            packet['ultrasonic']['reason'] = 'stale_or_clock_mismatch'
            return reject('ultrasonic_stale_or_clock_mismatch')
        packet['ultrasonic'].update(distance_m=distance, valid=True, reason='ok')
        # a valid echo can still belong to an earlier frame or a different reflector
        if abs(frame_stamp - stamp) > .15:
            return reject('camera_sonar_time_mismatch')
        if not geom.aligned:
            return reject('mount_alignment_unconfirmed')
        if distance < .5:
            return reject('too_close_for_coincident_origin_approximation')
        possible = [(i, person) for i, person in enumerate(people)
                    if geom.intersects_beam(person['box'], width, height)]
        if len(possible) != 1:
            return reject('multiple_people_in_beam' if possible else 'echo_without_person_in_beam')
        index, person = possible[0]
        row = rows[index]
        if abs(row['bearing_deg'] - geom.sonar_yaw_deg) > geom.beam_deg / 2:
            return reject('person_center_outside_beam')
        if any(not obj.get('carried_by_person') and geom.intersects_beam(obj['box'], width, height)
               for obj in objects):
            return reject('other_detected_object_in_beam')
        raw = sensor.get('raw_distance_m')
        if finite(raw) and abs(raw - distance) > max(.15, .15 * distance):
            return reject('unstable_ultrasonic_range')
        estimate = row['camera_size_estimate_m']
        if estimate is not None:
            row['distance_check'] = 'consistent' if abs(estimate-distance) <= max(.35, .35*estimate) else 'mismatch'
            if row['distance_check'] == 'mismatch':
                row['association'] = 'range_mismatch'
                return reject('camera_size_range_mismatch')
        ping = (sensor.get('session'), sensor.get('seq'))
        if not isinstance(ping[0], str) or not isinstance(ping[1], int):
            return reject('missing_ping_identity')
        if self.candidate != row['id']:
            self._reset()
            self.candidate = row['id']
        if ping != self.last_ping:
            if self.last_distance is not None:
                interval = stamp - self.last_stamp
                if interval <= 0 or interval > .25 or abs(distance-self.last_distance) > .15 + 1.5*interval:
                    self.hits = 0
            self.hits += 1
            self.last_ping, self.last_distance, self.last_stamp = ping, distance, stamp
        if self.hits < self.confirmations:
            row['association'] = 'confirming'
            packet['status'] = f'confirming_{self.hits}_of_{self.confirmations}_pings'
            return finish()
        # this is a tentative match, even with a consistent full-body size estimate
        yaw = math.radians(row['bearing_deg'])
        pitch = math.radians(row['pitch_deg'])
        forward = distance / math.sqrt(1 + math.tan(yaw)**2 + math.tan(pitch)**2)
        row.update(distance_m=distance, x_right_m=round(forward*math.tan(yaw), 3),
                   forward_m=round(forward, 3), association='tentative', range_captured_at=stamp)
        packet['status'] = 'tentative_person_range'
        return finish()
