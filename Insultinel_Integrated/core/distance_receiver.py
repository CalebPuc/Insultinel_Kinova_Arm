"""Fresh ultrasonic range for teammates: Python API, console, or ROS 2 Range."""

import argparse
from collections import deque
import json
import math
import socket
import threading
import time


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate(packet, now, max_age=.5, allow_simulated=False):
    if not isinstance(packet, dict) or packet.get('v') != 1 or packet.get('type') != 'ultrasonic_range':
        raise ValueError('bad_message')
    json.dumps(packet, allow_nan=False)
    if not isinstance(packet.get('session'), str) or not 1 <= len(packet['session']) <= 80:
        raise ValueError('bad_session')
    if not isinstance(packet.get('seq'), int) or isinstance(packet['seq'], bool) or packet['seq'] < 1:
        raise ValueError('bad_sequence')
    stamp = packet.get('captured_at')
    if not finite_number(stamp) or not -.25 <= now - stamp <= max_age:
        raise ValueError('stale_or_clock_mismatch')
    if not isinstance(packet.get('valid'), bool) or not isinstance(packet.get('simulated'), bool):
        raise ValueError('bad_validity')
    if packet['simulated'] and not allow_simulated:
        raise ValueError('simulated_data_disabled')
    if packet.get('target_associated') is not False:
        raise ValueError('expected_unassociated_sensor_range')
    distance = packet.get('distance_m')
    if packet['valid']:
        if not finite_number(distance) or not .02 <= distance <= 4.0:
            raise ValueError('invalid_range')
    elif distance is not None:
        raise ValueError('invalid_sample_must_have_null_distance')
    return packet


class DistanceReader:
    def __init__(self, host='127.0.0.1', port=8766, max_age=.5, allow_simulated=False):
        self.host, self.port = host, port
        self.max_age, self.allow_simulated = max_age, allow_simulated
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._latest = self._received = None
        self._history = deque(maxlen=32)
        self._observation = None
        self._reason = 'not_connected'
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _clear(self, reason):
        with self._lock:
            self._latest = self._received = None
            self._history.clear()
            self._reason = reason

    def _observe(self, packet):
        if not isinstance(packet, dict) or packet.get('type') != 'ultrasonic_range':
            return
        value = packet.get('distance_m')
        if not finite_number(value):
            value = packet.get('raw_distance_m')
        with self._lock:
            self._observation = {'reported_distance_m': value if finite_number(value) else None,
                                 'source_captured_at': packet.get('captured_at')
                                                       if finite_number(packet.get('captured_at')) else None,
                                 'reported_reason': str(packet.get('reason', 'unknown')),
                                 'simulated': bool(packet.get('simulated', False)),
                                 'received_monotonic': time.monotonic()}

    def _diagnostic(self):
        with self._lock:
            observed = dict(self._observation) if self._observation else {}
        if observed:
            observed['receive_age_ms'] = round(1000*(time.monotonic()-observed.pop('received_monotonic')),1)
            stamp = observed.get('source_captured_at')
            observed['source_age_ms'] = round(1000*(time.time()-stamp),1) if finite_number(stamp) else None
        return observed

    def snapshot(self):
        with self._lock:
            packet, received, reason = self._latest, self._received, self._reason
        if packet is None:
            return {'valid': False, 'distance_m': None, 'reason': reason, 'target_associated': False,
                    'diagnostic': self._diagnostic()}
        row = dict(packet)
        age = time.time() - packet['captured_at']
        if received is None or time.monotonic() - received > self.max_age or not -.25 <= age <= self.max_age:
            row.update(valid=False, distance_m=None, reason='stale_or_clock_mismatch')
        row['age_ms'] = round(age * 1000, 1)
        row['diagnostic'] = self._diagnostic()
        return row

    def snapshot_at(self, frame_stamp, max_delta=.15):
        # a newer invalid sample must veto older history immediately
        latest = self.snapshot()
        if not latest['valid'] or not finite_number(frame_stamp):
            return latest
        with self._lock:
            history = list(self._history)
        now, mono = time.time(), time.monotonic()
        candidates = [(packet, received) for packet, received in history
                      if packet['valid'] and -.05 <= now-packet['captured_at'] <= self.max_age
                      and mono-received <= self.max_age
                      and packet['session'] == latest['session']]
        if not candidates:
            return latest
        packet, received = min(candidates, key=lambda item: abs(item[0]['captured_at']-frame_stamp))
        if abs(packet['captured_at']-frame_stamp) > max_delta:
            return latest
        row = dict(packet)
        row['age_ms'] = round(1000*(now-packet['captured_at']),1)
        row['diagnostic'] = latest.get('diagnostic', {})
        row['matched_to_camera_frame'] = True
        return row

    def get_distance_m(self):
        row = self.snapshot()
        return row['distance_m'] if row['valid'] else None

    def close(self):
        self._stop.set()
        self._thread.join(timeout=1)
        self._clear('closed')

    def _run(self):
        while not self._stop.is_set():
            try:
                with socket.create_connection((self.host, self.port), timeout=.3) as connection:
                    connection.settimeout(.1)
                    buffered, previous = b'', None
                    self._clear('waiting_for_sample')
                    while not self._stop.is_set():
                        try:
                            chunk = connection.recv(4096)
                        except socket.timeout:
                            continue
                        if not chunk:
                            self._clear('disconnected')
                            break
                        buffered += chunk
                        lines = buffered.split(b'\n')
                        buffered = lines.pop()
                        if len(buffered) > 16384 or any(len(line) > 16384 for line in lines):
                            raise ValueError('oversized_message')
                        for line in lines:
                            try:
                                decoded = json.loads(line)
                                self._observe(decoded)
                                packet = validate(decoded, time.time(), self.max_age, self.allow_simulated)
                                identity = (packet['session'], packet['seq'])
                                if previous and identity[0] == previous[0] and identity[1] <= previous[1]:
                                    raise ValueError('repeated_or_out_of_order_sample')
                                previous = identity
                                with self._lock:
                                    self._latest = packet
                                    self._received = time.monotonic()
                                    if not packet['valid']:
                                        self._history.clear()
                                    self._history.append((packet, self._received))
                            except (ValueError, TypeError) as error:
                                self._clear(str(error))
            except (OSError, ValueError) as error:
                self._clear(f'connection_error: {error}')
            self._stop.wait(.3)


def run_ros(reader):
    import rclpy
    from rclpy.clock import Clock
    from rclpy.clock_type import ClockType
    from rclpy.node import Node
    from sensor_msgs.msg import Range

    rclpy.init()
    node = Node('guard_ultrasonic_receiver')
    if node.get_parameter('use_sim_time').value:
        node.destroy_node()
        rclpy.shutdown()
        raise RuntimeError('This physical-sensor adapter uses synchronized system time; keep use_sim_time false.')
    publisher = node.create_publisher(Range, '/guard/ultrasonic_range', 1)
    steady_clock = Clock(clock_type=ClockType.STEADY_TIME)

    def publish():
        row = reader.snapshot()
        message = Range()
        stamp = row.get('captured_at') if row['valid'] else time.time()
        seconds = int(stamp)
        message.header.stamp.sec = seconds
        message.header.stamp.nanosec = int((stamp - seconds) * 1e9)
        message.header.frame_id = 'ultrasonic_link'
        message.radiation_type = Range.ULTRASOUND
        message.field_of_view = math.radians(15)
        message.min_range, message.max_range = .02, 4.0
        message.range = float(row['distance_m']) if row['valid'] else float('nan')
        publisher.publish(message)

    node.create_timer(.1, publish, clock=steady_clock)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--ros', action='store_true')
    parser.add_argument('--allow-simulated', action='store_true', help='bench tests only')
    args = parser.parse_args()
    reader = DistanceReader(args.host, args.port, allow_simulated=args.allow_simulated)
    try:
        if args.ros:
            run_ros(reader)
        else:
            while True:
                print(json.dumps(reader.snapshot(), allow_nan=False), flush=True)
                time.sleep(.1)
    except KeyboardInterrupt:
        pass
    finally:
        reader.close()


if __name__ == '__main__':
    main()
