"""Reuse the existing COCO detector for visible obstacles and apparel regions."""

import cv2
import numpy as np
from regions import crop_region, network_predictions

LABELS = ('person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant '
          'stop_sign parking_meter bench bird cat dog horse sheep cow elephant bear zebra giraffe '
          'backpack umbrella handbag tie suitcase frisbee skis snowboard sports_ball kite baseball_bat '
          'baseball_glove skateboard surfboard tennis_racket bottle wine_glass cup fork knife spoon bowl '
          'banana apple sandwich orange broccoli carrot hot_dog pizza donut cake chair couch potted_plant '
          'bed dining_table toilet tv laptop mouse remote keyboard cell_phone microwave oven toaster sink '
          'refrigerator book clock vase scissors teddy_bear hair_drier toothbrush').split()


class RadarObjects:
    def __init__(self, network):
        self.network = network
        self.people, self.scene_objects = [], []

    def detect(self, frame):
        predictions, ratio, left, top = network_predictions(self.network, frame)
        class_ids = predictions[:, 4:84].argmax(axis=1)
        scores = predictions[:, 4:84].max(axis=1)
        self.people, self.scene_objects = [], []
        apparel = []
        kinds = {24: 'backpack', 26: 'bag', 39: 'bottle', 41: 'cup'}
        for class_id in np.unique(class_ids[scores >= .4]):
            selected = predictions[(class_ids == class_id) & (scores >= .4)]
            boxes, confidence = [], []
            for row in selected:
                x, y, w, h = row[:4]
                boxes.append([(x-w/2-left)/ratio, (y-h/2-top)/ratio, w/ratio, h/ratio])
                confidence.append(float(row[4+class_id]))
            keep = cv2.dnn.NMSBoxes(boxes, confidence, .4, .5)
            for index in np.asarray(keep).reshape(-1):
                x, y, w, h = boxes[index]
                kind = kinds.get(int(class_id), LABELS[int(class_id)])
                region = crop_region(frame, [x, y, x+w, y+h], kind)
                if region is None:
                    continue
                if class_id == 0:
                    self.people.append(region.box.astype(np.float32))
                else:
                    self.scene_objects.append({'kind': LABELS[int(class_id)],
                                               'box': region.box.tolist(), '_region': region})
                    if class_id in kinds:
                        apparel.append(region)
        return apparel
