"""Display-only animation using the Pi's mouth acknowledgment."""
from time import monotonic


class SimLunge:
    def __init__(self):
        self.started = None
        self.last_on = None
        self.armed = True

    def advance(self, status, now=None):
        now = monotonic() if now is None else now
        on = (status.get("state") == "ACTIVE" and status.get("association") == "camera_only"
              and status.get("speech_requested") is True and status.get("face_reason") == "enabled")
        if not on:
            self.started = None
            if self.last_on is None or now - self.last_on >= .6:
                self.armed = True
            return 0.
        if self.armed:
            self.started, self.armed = now, False
        self.last_on = now
        if self.started is None:
            return 0.
        t = now - self.started
        phase = min(1., max(0., t / .18 if t < .18 else (1. - t) / .82))
        return phase * phase * (3. - 2. * phase)

    def draw(self, cv, image, status):
        amount = self.advance(status)
        h, w = image.shape[:2]
        unit = min(1., w / 530, h / 410)
        ox, oy = w - int(251 * unit) - 10, 65

        def pt(x, y):
            return ox + int(x * unit), oy + int(y * unit)

        cv.rectangle(image, pt(0, 0), pt(251, 131), (24, 24, 30), -1)
        cv.rectangle(image, pt(0, 0), pt(251, 131), (120, 112, 104), 1)
        cv.putText(image, "VIRTUAL ARM | SIM", pt(9, 20), cv.FONT_HERSHEY_SIMPLEX,
                   .47 * unit, (210, 220, 230), 1, cv.LINE_AA)
        points = (pt(37, 109), pt(56 + 21 * amount, 71 + 10 * amount),
                  pt(113 + 36 * amount, 55 + 8 * amount),
                  pt(157 + 65 * amount, 67 + 1 * amount))
        cv.line(image, pt(15, 113), pt(236, 113), (76, 77, 86), 1, cv.LINE_AA)
        cv.rectangle(image, pt(24, 108), pt(51, 119), (125, 126, 153), -1)
        for a, b in zip(points, points[1:]):
            cv.line(image, a, b, (219, 184, 114), max(2, int(8 * unit)), cv.LINE_AA)
        for joint in points[:-1]:
            cv.circle(image, joint, max(2, int(5 * unit)), (214, 225, 238), -1, cv.LINE_AA)
        center = points[-1]
        radius = max(4, int(14 * unit))
        cv.circle(image, center, radius, (251, 214, 139), -1, cv.LINE_AA)
        x, y = center
        for x_eye in (x - radius // 3, x + radius // 3):
            cv.circle(image, (x_eye, y - radius // 4), max(1, radius // 8), (40, 40, 49), -1, cv.LINE_AA)
        cv.ellipse(image, (x, y + radius // 3), (max(1, radius // 3), max(1, int(radius * (.12 + .18 * amount)))),
                   0, 0, 360, (40, 40, 49), -1, cv.LINE_AA)
