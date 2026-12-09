"""Optional calibrated rectification, preserving the model's pixel coordinates."""

import json
from pathlib import Path
import cv2
import numpy as np


class Rectifier:
    def __init__(self, geometry, calibration=None):
        self.geometry, self.maps, self.size = geometry, None, None
        self.calibration = json.loads(Path(calibration).read_text()) if calibration else None
        if self.calibration:
            data = self.calibration
            self.matrix = np.asarray(data['camera_matrix'], np.float64)
            self.distortion = np.asarray(data['distortion_coefficients'], np.float64)
            if (self.matrix.shape != (3, 3) or not np.isfinite(self.matrix).all()
                    or not np.isfinite(self.distortion).all() or self.matrix[0, 0] <= 0
                    or self.matrix[1, 1] <= 0 or min(data['image_size']) < 1):
                raise ValueError('invalid camera calibration')
            geometry.calibrated = True

    def apply(self, frame):
        if self.calibration is None:
            return frame
        height, width = frame.shape[:2]
        if self.size != (width, height):
            original_width, original_height = self.calibration['image_size']
            # a different aspect ratio may change the sensor crop, not just scale it
            if abs(width/height - original_width/original_height) > .01:
                raise ValueError('calibration aspect ratio differs; recalibrate at this capture resolution')
            matrix = self.matrix.copy()
            matrix[0] *= width/original_width
            matrix[1] *= height/original_height
            self.maps = cv2.initUndistortRectifyMap(matrix, self.distortion, None,
                                                 matrix, (width, height), cv2.CV_32FC1)
            self.size = (width, height)
            g = self.geometry
            g.fx, g.fy, g.cx, g.cy = matrix[0, 0], matrix[1, 1], matrix[0, 2], matrix[1, 2]
            g.hfov_deg = float(np.degrees(np.arctan2(width-g.cx, g.fx) + np.arctan2(g.cx, g.fx)))
        return cv2.remap(frame, *self.maps, cv2.INTER_LINEAR)
