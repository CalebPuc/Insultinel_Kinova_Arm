"""Vision can request speech once the independent park and range checks pass."""

import time

from .link import MAX_AGE, number

CONFIRM_S = 2.


class Gate:
    def __init__(self, confirm_s=CONFIRM_S):
        self.confirm_s = confirm_s
        self.candidate = self.since = None

    def check(self, arm, vision, sonar, face_ready, face_reason, *, muted=False, now=None, camera_only=False):
        now = time.monotonic() if now is None else now
        output = dict(active=False, distance_m=None, person_id=None, sensor_seq=None,
                      sonar_m=sonar.get("distance_m") if sonar.get("valid") else None,
                      sonar_reason=sonar.get("reason"), face_ready=face_ready, face_reason=face_reason,
                      arm_ready=False, vision_ready=False, speech_requested=False,
                      apparel=None, association=None, frame_id=None)

        def result(state, reason, *, reset=True):
            if reset:
                self.candidate = self.since = None
            return dict(output, state=state, reason=reason)

        if arm is None or arm.age_upper(now) > .4:
            return result("WAIT", "waiting for lab arm link")
        if arm.data.get("ready") is not True or arm.data.get("physical") is not True:
            return result("WAIT", arm.data.get("reason", "arm not parked"))
        output["arm_ready"] = True
        if not face_ready:
            return result("WAIT", f"Pi mouth: {face_reason}")
        if vision is None or vision.age_upper(now) > MAX_AGE:
            return result("WAIT", "waiting for fresh Omen camera")
        d = vision.data
        output["vision_ready"] = type(d.get("seq")) is int
        if d.get("active") is not True:
            return result("SCANNING", str(d.get("reason", "no eligible person")))
        if camera_only:
            if (d.get("mode") != "camera_only" or not isinstance(d.get("session"), str)
                    or type(d.get("seq")) is not int or type(d.get("person_id")) is not int):
                return result("WAIT", "start the Omen with -CameraOnly")
            key = d["session"], d["person_id"], arm.data.get("park_id")
            if key != self.candidate:
                self.candidate, self.since = key, now
            if now - self.since < self.confirm_s:
                return result("CONFIRMING", "checking the same person for two seconds", reset=False)
            output.update(active=True, person_id=d["person_id"], speech_requested=not muted,
                          park_id=arm.data.get("park_id"), apparel="no_duke_cue", association="camera_only")
            return result("ACTIVE", "no Duke cue visible (camera only)", reset=False)
        if sonar.get("valid") is not True or sonar.get("simulated") is not False:
            return result("SCANNING", f"Pi sonar: {sonar.get('reason', 'no fresh echo')}")
        age, distance, bearing = d.get("sonar_age_upper_s"), d.get("distance_m"), d.get("bearing_deg")
        if not number(age) or not 0 <= age <= MAX_AGE:
            return result("SCANNING", "no fresh matched sonar")
        # age is measured at the Omen reply, so add only that reply's transit bound
        # and time in the local cache. age_upper() of the frame already includes camera age.
        if age + vision.transit_upper(now) > MAX_AGE:
            return result("SCANNING", "matched sonar expired in transit")
        if (not number(distance) or not .5 <= distance <= 4. or not number(bearing)
                or abs(bearing) > 7.5 or not number(sonar.get("distance_m"))
                or abs(sonar["distance_m"] - distance) > max(.15, .15 * distance)
                or not isinstance(d.get("session"), str) or type(d.get("seq")) is not int
                or type(d.get("person_id")) is not int or type(d.get("sonar_seq")) is not int
                or type(sonar.get("seq")) is not int or d["sonar_seq"] > sonar["seq"]
                or not isinstance(d.get("sonar_session"), str) or d["sonar_session"] != sonar.get("session")):
            return result("SCANNING", "camera and current Pi echo do not agree")
        key = d["session"], d["person_id"], d["sonar_session"], arm.data.get("park_id")
        if key != self.candidate:
            self.candidate, self.since = key, now
        if now - self.since < self.confirm_s:
            return result("CONFIRMING", "holding same eligible target for two seconds", reset=False)
        output.update(active=True, distance_m=distance, person_id=d["person_id"], sensor_seq=d["sonar_seq"],
                      speech_requested=not muted, park_id=arm.data.get("park_id"),
                      apparel="no_duke_cue", association="tentative", frame_id="ultrasonic_link")
        return result("ACTIVE", "matched ultrasonic range", reset=False)
