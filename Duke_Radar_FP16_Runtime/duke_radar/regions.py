"""Visible clothing, headwear, and carried-object regions for each person."""

from dataclasses import dataclass
import cv2
import numpy as np

from cues import torso_crop


@dataclass
class Region:
    kind: str
    image: np.ndarray
    box: np.ndarray
    complete: bool = True


def crop_region(frame, coordinates, kind, complete=True):
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = np.rint(coordinates).astype(int)
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(width, x2), min(height, y2)
    if x2 - x1 < 40 or y2 - y1 < 40:
        return None
    return Region(kind, frame[y1:y2, x1:x2], np.array([x1, y1, x2, y2]), complete)


def head_region(frame, box, points):
    face = points[:5][points[:5, 2] >= .35]
    if not len(face):
        shoulders = points[[5, 6]][points[[5, 6], 2] >= .35]
        if not len(shoulders):
            return None
        # back-facing hats can be located from shoulders without facial landmarks
        center_x = float(np.mean(shoulders[:, 0])) if len(shoulders) > 1 else (box[0]+box[2])/2
        half_width = max(25, (box[2]-box[0])*.25)
        bottom = float(np.median(shoulders[:, 1])) - .1 * half_width
        return crop_region(frame, [center_x-half_width, box[1]-.1*half_width,
                                   center_x+half_width, bottom], "hat/head", complete=False)
    face_x, face_y = np.median(face[:, :2], axis=0)
    half_width = max(float(np.ptp(face[:, 0])) * 1.1, (box[2] - box[0]) * .25, 25)
    shoulders = points[[5, 6]][points[[5, 6], 2] >= .35]
    bottom = face_y + half_width * 1.15
    if len(shoulders):
        shoulder_y = float(np.median(shoulders[:, 1]))
        bottom = min(bottom, shoulder_y - max(3, (shoulder_y - face_y) * .12))
    top = min(box[1] - half_width * .15, face_y - half_width * 1.5)
    return crop_region(frame, [face_x - half_width, top, face_x + half_width, bottom], "hat/head")


def clothing_regions(frame, box, points):
    regions = []
    torso = torso_crop(frame, points)
    if torso is not None:
        image, polygon = torso
        bounds = np.r_[polygon.min(axis=0), polygon.max(axis=0)]
        regions.append(Region("shirt", image, bounds))
    else:
        # use the visible shoulder/hip on a profile, or the upper body box
        shoulders = points[[5, 6]][points[[5, 6], 2] >= .35]
        hips = points[[11, 12]][points[[11, 12], 2] >= .35]
        width, height = box[2] - box[0], box[3] - box[1]
        top = float(np.median(shoulders[:, 1])) if len(shoulders) else box[1] + .22 * height
        bottom = float(np.median(hips[:, 1])) if len(hips) else min(box[3], top + 1.3 * width)
        if bottom - top < 60:
            bottom = min(box[3], top + .45 * height)
        region = crop_region(frame, [box[0] + .07 * width, top,
                                     box[2] - .07 * width, bottom], "shirt", complete=False)
        if region is not None:
            regions.append(region)
    head = head_region(frame, box, points)
    if head is not None:
        regions.append(head)
    face = points[:5][points[:5, 2] >= .35]
    shoulders = points[[5, 6]][points[[5, 6], 2] >= .35]
    if len(face) and len(shoulders):
        # an OCR-only collar/chest crop also covers text on scarves and lanyards
        center_x = (box[0] + box[2]) / 2
        shoulder_y = float(np.median(shoulders[:, 1]))
        half_width = (box[2] - box[0]) * .35
        neck = crop_region(frame, [center_x-half_width, float(np.median(face[:, 1])),
                                  center_x+half_width, shoulder_y+half_width], "neck/chest")
        if neck is not None:
            regions.append(neck)
    return regions


def network_predictions(network, image):
    height, width = image.shape[:2]
    ratio = min(640 / width, 640 / height)
    resized = cv2.resize(image, (round(width * ratio), round(height * ratio)))
    left, top = (640 - resized.shape[1]) // 2, (640 - resized.shape[0]) // 2
    canvas = np.full((640, 640, 3), 114, np.uint8)
    canvas[top:top + resized.shape[0], left:left + resized.shape[1]] = resized
    network.setInput(cv2.dnn.blobFromImage(canvas, 1 / 255, swapRB=True))
    return network.forward()[0].T, ratio, left, top


class AccessoryDetector:
    def __init__(self, model):
        self.network = cv2.dnn.readNetFromONNX(str(model))
        self.people = []

    def detect(self, frame):
        predictions, ratio, left, top = network_predictions(self.network, frame)
        # coco has bags and drinkware; hats are examined through the head crop
        classes = {0: "person", 24: "backpack", 26: "bag", 39: "bottle", 41: "cup"}
        class_ids = predictions[:, 4:84].argmax(axis=1)
        scores = predictions[:, 4:84].max(axis=1)
        objects = []
        self.people = []
        for class_id, kind in classes.items():
            selected = predictions[(class_ids == class_id) & (scores >= .40)]
            boxes, confidences = [], []
            for row in selected:
                x, y, w, h = row[:4]
                boxes.append([(x - w/2 - left)/ratio, (y - h/2 - top)/ratio, w/ratio, h/ratio])
                confidences.append(float(row[4 + class_id]))
            keep = cv2.dnn.NMSBoxes(boxes, confidences, .40, .50)
            for i in np.asarray(keep).reshape(-1):
                x, y, w, h = boxes[i]
                region = crop_region(frame, [x, y, x+w, y+h], kind)
                if region is not None:
                    if kind == "person":
                        self.people.append(region.box.astype(np.float32))
                    else:
                        objects.append(region)
        return objects


def accessory_owner(region, detections):
    # withhold attribution when two people are similarly close to the object
    scores = []
    center = (region.box[:2] + region.box[2:]) / 2
    object_area = np.prod(region.box[2:] - region.box[:2])
    for index, (box, points) in enumerate(detections):
        intersection = np.maximum(0, np.minimum(box[2:], region.box[2:])
                                  - np.maximum(box[:2], region.box[:2])).prod()
        fraction = intersection / max(1, object_area)
        if fraction < .20:
            continue
        wrists = points[[9, 10]][points[[9, 10], 2] >= .35, :2]
        anchors = wrists if len(wrists) else np.array([(box[:2] + box[2:]) / 2])
        distance = np.linalg.norm(anchors - center, axis=1).min()
        distance /= max(1, np.linalg.norm(box[2:] - box[:2]))
        if region.kind in ("cup", "bottle") and (not len(wrists) or distance > .18):
            continue
        scores.append((distance + .3 * (1 - fraction), index))
    scores.sort()
    if not scores or (len(scores) > 1 and scores[1][0] - scores[0][0] < .15):
        return None
    return scores[0][1]
