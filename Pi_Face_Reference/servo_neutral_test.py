"""Hold BCM17 at 1500 us for ten seconds, then stop pulses. Stop all mouth workers first."""
import time
import pigpio

pi = pigpio.pi('127.0.0.1', 8888)
if not pi.connected:
    pi.stop()
    raise SystemExit('pigpiod is not reachable on localhost:8888.')
try:
    pi.set_mode(17, pigpio.OUTPUT)
    result = pi.set_servo_pulsewidth(17, 1500)
    if result < 0:
        raise RuntimeError(f'Servo command failed: {result}')
    print('Holding physical pin 11 / BCM17 at 1500 us for 10 seconds. Ctrl+C stops early.', flush=True)
    time.sleep(10)
finally:
    try:
        pi.set_servo_pulsewidth(17, 0)
    finally:
        pi.stop()
    print('Servo pulses stopped.', flush=True)
