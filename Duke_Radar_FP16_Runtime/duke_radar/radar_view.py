"""Front-sector display: measured echoes, tentative ranges, and bearing-only detections."""

import math
import json
import cv2
import numpy as np

COLORS = {'duke_merch': (230, 120, 35), 'no_duke_cue': (190, 190, 190),
          'unknown': (30, 215, 255)}
NAMES = {'duke_merch': 'Duke merch', 'no_duke_cue': 'No Duke cue', 'unknown': 'Uncertain'}


def text(image, value, x, y, color=(210, 225, 210), scale=.48):
    cv2.putText(image, value, (int(x), int(y)), cv2.FONT_HERSHEY_SIMPLEX,
                scale, color, 1, cv2.LINE_AA)


def draw_radar(packet, hfov=60, width=680, height=800):
    image = np.full((height, width, 3), (15, 22, 17), np.uint8)
    cx, cy, radius = width//2, 425, min(width//2-28, 320)
    max_range = 4.0

    def point(yaw, distance, outer=False):
        r = radius + 14 if outer else radius * distance / max_range
        a = math.radians(yaw)
        return int(cx + r*math.sin(a)), int(cy-r*math.cos(a))

    text(image, 'FRONT SECTOR | CAMERA + HC-SR04', 18, 27, scale=.65)
    text(image, 'SIMULATED DATA' if packet.get('simulated') else 'Approximate sensor frame; not robot base',
         18, 52, (40, 180, 255) if packet.get('simulated') else (160, 180, 160))
    sonar = packet.get('ultrasonic', {})
    center, half = sonar.get('yaw_deg', 0), sonar.get('beam_deg', 15)/2
    zone = packet.get('green_zone', {})
    zone_radius, zone_min = zone.get('radius_m', 4), zone.get('min_range_m', .5)
    sector = ([point(center-half+a*2*half/40, zone_radius) for a in range(41)]
              + [point(center-half+a*2*half/40, zone_min) for a in range(40,-1,-1)])
    cv2.fillPoly(image, [np.array(sector, np.int32)], (25, 43, 29))
    for meters in (1, 2, 3, 4):
        cv2.ellipse(image, (cx, cy), (round(radius*meters/4),)*2, 0, 180, 360, (53, 77, 55), 1, cv2.LINE_AA)
        text(image, f'{meters}m', cx+5, cy-radius*meters/4+15, (100, 145, 100), .4)
    for yaw in (-90, -60, -30, 0, 30, 60, 90):
        cv2.line(image, (cx, cy), point(yaw, max_range), (43, 63, 46), 1, cv2.LINE_AA)
    for yaw in (-hfov/2, hfov/2):
        cv2.line(image, (cx, cy), point(yaw, max_range), (90, 110, 90), 1, cv2.LINE_AA)
    text(image, 'LEFT', 24, cy+20, scale=.4)
    text(image, 'SENSOR', cx-26, cy+20, scale=.4)
    text(image, 'RIGHT', width-65, cy+20, scale=.4)
    if sonar.get('valid') and sonar.get('distance_m') is not None:
        echo = sonar['distance_m']
        arc = np.array([point(center-half+a*2*half/30, echo) for a in range(31)], np.int32)
        cv2.polylines(image, [arc], False, (220, 120, 220), 3, cv2.LINE_AA)
        text(image, f'Unassigned echo: {echo:.2f} m' if packet['status'] != 'tentative_person_range'
             else f'Echo: {echo:.2f} m (tentative match)', 18, 76, (220, 155, 220))
    else:
        diagnostic = sonar.get('diagnostic', {})
        reported = diagnostic.get('reported_distance_m')
        message = f'Last reported: {reported:.2f} m | NOT USABLE' if reported is not None else 'No usable ultrasonic range'
        text(image, message, 18, 76, (160, 160, 210))
    target = packet.get('zone_target', {})
    active = bool(target.get('active'))
    message = (f"OUTPUT ACTIVE: #{target['person_id']} | {target['distance_m']:.2f} m | no Duke cue"
               if active else 'OUTPUT INACTIVE: ' + target.get('reason', packet.get('status', 'waiting')).replace('_',' '))
    text(image, message[:90], 18, 99, (80,240,120) if active else (160,180,170), .44)
    for index, obj in enumerate(packet.get('objects', [])):
        p = point(obj['bearing_deg'], 0, outer=True)
        cv2.rectangle(image, (p[0]-3, p[1]-3), (p[0]+3, p[1]+3), (110, 140, 110), 1)
        if index < 4:
            text(image, obj['kind'][:14] + ' ?', max(5, min(width-125, p[0]+5)),
                 max(98, p[1]+17+index*12), (135, 155, 135), .35)
    for person in packet.get('people', []):
        color = COLORS[person['apparel']]
        distance = person.get('distance_m')
        # radial rings show the measured slant range used by the green-zone rule
        p = point(person['bearing_deg'], distance or 0, outer=distance is None)
        cv2.circle(image, p, 7, color, -1 if distance is not None else 2, cv2.LINE_AA)
        if active and person['id'] == target.get('person_id'):
            cv2.circle(image,p,12,(70,245,110),2,cv2.LINE_AA)
        label = f"#{person['id']}"
        text(image, label, max(5, min(width-60, p[0]+10)), max(98, p[1]-8), color, .5)
    text(image, 'Outer symbols = bearing only, NOT a measured 4 m distance', 18, 472, (170, 185, 170), .43)
    text(image, 'Solid dot = tentative range | Ring = unknown distance', 18, 495, (170, 185, 170), .43)
    status = packet.get('status', 'waiting').replace('_', ' ')
    text(image, status[:80], 18, 524, (220, 200, 140), .48)
    text(image, f'Green zone: {zone_min:.1f}-{zone_radius:.1f} m | +/-{half:.1f} deg | sensor range',18,546,scale=.43)
    delta = sonar.get('frame_delta_ms')
    text(image, f'Camera/sonar delta: {delta:+.0f} ms' if delta is not None else 'Camera/sonar delta: unavailable',
         18,568,scale=.43)
    y = 598
    for person in packet.get('people', [])[:2]:
        distance = person.get('distance_m')
        label = f"#{person['id']}  {NAMES[person['apparel']]}  |  {person['bearing_deg']:+.1f} deg"
        text(image, label, 18, y, COLORS[person['apparel']], .5)
        value = f'{distance:.2f} m tentative' if distance is not None else 'distance unknown'
        text(image, value + f" | size check: {person.get('distance_check', 'unavailable')}", 36, y+19, scale=.4)
        y += 38
    extra = max(0, len(packet.get('people', []))-2)
    if extra:
        text(image, f'+ {extra} more people: see JSON output', 18, 681, scale=.38)
    draw_output_entry(image,packet)
    text(image, 'Apparel cues do not verify enrollment or fandom.', 18, height-13, (145, 160, 145), .4)
    return image


def draw_output_entry(image, packet):
    width=image.shape[1]
    cv2.rectangle(image,(10,690),(width-10,775),(68,91,74),1)
    transport=packet.get('output_transport',{})
    clients=transport.get('clients',0)
    if not packet.get('output_enabled',False):
        state='STREAM OFF (--serve-fusion required)'
    elif clients==0:
        state='NO CONNECTED RECEIVER'
    elif transport.get('last_write_age_ms') is None:
        state=f'{clients} reader(s) connected; waiting for first write'
    else:
        state=f"{clients} reader(s) | socket write #{transport.get('last_write_seq')} ({transport['last_write_age_ms']:.0f} ms ago)"
    text(image,'TO ARM LAPTOP: '+state,20,710,scale=.42)
    target=(transport.get('last_write_target') or {}) if clients and packet.get('output_enabled') else {}
    fields={'active':bool(target.get('active')),
            'person_id':target.get('person_id') if target.get('active') else None,
            'distance_m':target.get('distance_m') if target.get('active') else None}
    payload=json.dumps(fields,separators=(',',':')) if target else 'Nothing written to a connected receiver yet.'
    text(image,payload,20,733,(100,240,140),.44)
    text(image,'Last socket-write target fields; application receipt not acknowledged.',20,756,scale=.35)


def combined_view(camera, packet, hfov=60):
    height = 800
    scale = min(1000/camera.shape[1], height/camera.shape[0])
    resized = cv2.resize(camera, (round(camera.shape[1]*scale), round(camera.shape[0]*scale)))
    left = np.full((height, resized.shape[1], 3), 12, np.uint8)
    left[:resized.shape[0]] = resized
    return np.concatenate((left, draw_radar(packet, hfov)), axis=1)


def draw_sonar_guide(image, geometry):
    height, width = image.shape[:2]
    fx, fy, cx, cy = geometry.intrinsics(width, height)
    yaw, pitch, half = geometry.sonar_yaw_deg, geometry.sonar_pitch_deg, geometry.beam_deg/2
    x1, x2 = [round(cx+fx*math.tan(math.radians(yaw+a))) for a in (-half, half)]
    y1, y2 = [round(cy+fy*math.tan(math.radians(pitch+a))) for a in (-half, half)]
    x1, x2 = [max(0,min(width-1,x)) for x in (x1,x2)]
    y1, y2 = [max(0,min(height-1,y)) for y in (y1,y2)]
    cv2.rectangle(image,(x1,y1),(x2,y2),(165,85,165),1,cv2.LINE_AA)
    label = 'Approx. sonar region' if geometry.aligned else 'Sonar guide: alignment unconfirmed'
    text(image,label,max(5,min(width-300,x1)),max(72,y1-8),(200,140,200),.43)


def draw_range_status(image, packet):
    height, width = image.shape[:2]
    cv2.rectangle(image,(0,height-88),(width,height),(15,15,15),-1)
    sonar = packet.get('ultrasonic', {})
    distance = sonar.get('distance_m')
    if sonar.get('valid') and distance is not None:
        first = f'HC-SR04 MEASURED: {distance:.2f} m'
    else:
        value = sonar.get('diagnostic', {}).get('reported_distance_m')
        first = f'HC-SR04 last report: {value:.2f} m (not usable)' if value is not None else 'HC-SR04: no fresh measurement'
    text(image,first,12,height-62,(230,190,230),.65)
    text(image,'Match: '+packet.get('status','waiting').replace('_',' ')[:100],12,height-38,scale=.49)
    target = packet.get('zone_target', {})
    enabled = packet.get('output_enabled',False)
    last = (f"GREEN ZONE ACTIVE | #{target['person_id']} | {target['distance_m']:.2f} m"
            if target.get('active') else 'Green-zone output inactive: '+target.get('reason','waiting').replace('_',' '))
    if not enabled:
        last += ' | start with --serve-fusion to stream'
    text(image,last[:125],12,height-14,(80,240,120) if target.get('active') else (190,190,190),.46)
