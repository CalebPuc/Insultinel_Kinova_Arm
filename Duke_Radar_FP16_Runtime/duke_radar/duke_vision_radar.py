"""Duke apparel camera with conservative HC-SR04 association and a front-sector map."""

import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
from pathlib import Path
import time

import cv2
import numpy as np
from PIL import Image, ImageOps

from cues import configure_tesseract, read_duke
from regions import clothing_regions, AccessoryDetector, accessory_owner, network_predictions
from fast_inference import InferenceRuntime, LatestCapture
from distance_receiver import DistanceReader
from ultrasonic_pi import RangeServer
from radar_fusion import Fusion, Geometry
from radar_view import combined_view, draw_sonar_guide, draw_range_status, COLORS
from zone_policy import zone_target
from radar_objects import RadarObjects
from camera_geometry import Rectifier


ROOT = Path(__file__).resolve().parent
WINDOW = "Duke camera + ultrasonic radar - Q to quit"
RUNTIME = None


def load_network(model):
    return RUNTIME.load(model) if RUNTIME else cv2.dnn.readNetFromONNX(str(model))


class FastAccessoryDetector(AccessoryDetector):
    def __init__(self, model):
        self.network = load_network(model)
        self.people = []


def draw_person_label(image, box, text, color):
    # keep the complete label inside the image and below the status bar
    height, width = image.shape[:2]
    font, scale, thickness = cv2.FONT_HERSHEY_SIMPLEX, .65, 2
    padding = 8
    max_width = min(440, width - 2 * padding)
    lines, line = [], ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if line and cv2.getTextSize(candidate, font, scale, thickness)[0][0] > max_width - 2 * padding:
            lines.append(line)
            line = word
        else:
            line = candidate
    if line:
        lines.append(line)
    (_, text_height), baseline = cv2.getTextSize("Ag", font, scale, thickness)
    line_height = text_height + baseline + 6
    label_width = max(cv2.getTextSize(line, font, scale, thickness)[0][0] for line in lines) + 2 * padding
    label_height = len(lines) * line_height + 2 * padding
    x = int(np.clip(box[0], padding, width - label_width - padding))
    y = int(np.clip(box[1] + padding, 65, height - label_height - padding))
    cv2.rectangle(image, (x, y), (x + label_width, y + label_height), (18, 18, 18), -1)
    cv2.rectangle(image, (x, y), (x + label_width, y + label_height), color, 2)
    for row, line in enumerate(lines):
        cv2.putText(image, line, (x + padding, y + padding + text_height + row * line_height),
                    font, scale, (255, 255, 255), thickness, cv2.LINE_AA)


class ApparelClassifier:
    def __init__(self, model, fit=False):
        self.network = load_network(model)
        self.fit = fit

    def predict(self, bgr):
        # exactly the same resize and normalization used during training
        rgb = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        if self.fit:
            rgb = ImageOps.pad(rgb, (224, 224), method=Image.Resampling.BILINEAR,
                               color=(127, 127, 127))
        else:
            rgb = rgb.resize((224, 224), Image.Resampling.BILINEAR)
        rgb = np.asarray(rgb)
        normalized = rgb.astype(np.float32) / 255
        normalized = (normalized - np.array([.485, .456, .406], np.float32))
        normalized /= np.array([.229, .224, .225], np.float32)
        self.network.setInput(normalized.transpose(2, 0, 1)[None].copy())
        logits = self.network.forward().reshape(-1)
        probabilities = np.exp(logits - logits.max())
        return float(probabilities[1] / probabilities.sum())


class PersonDetector:
    def __init__(self, model):
        self.network = load_network(model)

    def detect(self, image):
        height, width = image.shape[:2]
        predictions, ratio, left, top = network_predictions(self.network, image)
        predictions = predictions[predictions[:, 4] >= .45]
        if not len(predictions):
            return []
        centers = predictions[:, :4].copy()
        centers[:, 0] = (centers[:, 0] - left) / ratio
        centers[:, 1] = (centers[:, 1] - top) / ratio
        centers[:, 2:] /= ratio
        boxes = np.column_stack((centers[:, 0] - centers[:, 2] / 2,
                                 centers[:, 1] - centers[:, 3] / 2, centers[:, 2:]))
        selected = cv2.dnn.NMSBoxes(boxes.tolist(), predictions[:, 4].tolist(), .45, .5)
        detections = []
        for index in np.asarray(selected).reshape(-1):
            x, y, w, h = boxes[index]
            points = predictions[index, 5:].reshape(17, 3).copy()
            points[:, 0] = (points[:, 0] - left) / ratio
            points[:, 1] = (points[:, 1] - top) / ratio
            xyxy = np.array([max(0, x), max(0, y), min(width - 1, x + w), min(height - 1, y + h)])
            detections.append((xyxy, points))
        return detections


def overlap(a, b):
    size = np.maximum(0, np.minimum(a[2:], b[2:]) - np.maximum(a[:2], b[:2]))
    intersection = size.prod()
    return float(intersection / (np.prod(a[2:] - a[:2]) + np.prod(b[2:] - b[:2]) - intersection + 1e-6))


@dataclass
class Track:
    box: np.ndarray
    created: float
    seen: float
    region_seen: dict = field(default_factory=dict)
    last_ocr: dict = field(default_factory=dict)
    scores: dict = field(default_factory=dict)
    text_hits: dict = field(default_factory=dict)

    def verdict(self, now, positive, negative, accessory_positive, accessory_negative,
                history_seconds=4, text_seconds=5):
        for kind, hits in self.text_hits.items():
            text = [stamp for stamp in hits if now - stamp < text_seconds]
            if len(text) >= 2 and text[-1] - text[0] >= .5:
                prefix = "Duke merch" if now - self.region_seen.get(kind, -1) < .5 else "Recent Duke cue"
                return f"{prefix} - {kind} DUKE text", (0, 210, 0)
        medians, complete_shirt = {}, False
        for kind, observations in self.scores.items():
            recent = [(stamp, score, complete) for stamp, score, complete in observations
                      if now - stamp < history_seconds]
            if len(recent) < 3 or recent[-1][0] - recent[0][0] < .8:
                continue
            median = float(np.median([score for _, score, _ in recent]))
            medians[kind] = median
            full_view = all(complete for _, _, complete in recent)
            threshold = positive if kind == "shirt" and full_view else max(.97, accessory_positive)
            if kind == "shirt" and not full_view:
                threshold = max(.97, positive)
            if median >= threshold:
                prefix = "Duke merch" if now - self.region_seen.get(kind, -1) < .5 else "Recent Duke cue"
                return f"{prefix} - {kind} model match", (0, 210, 0)
            if kind == "shirt":
                complete_shirt = full_view
        if complete_shirt and medians.get("shirt", 1) <= negative:
            accessory_scores = [score for kind, score in medians.items() if kind != "shirt"]
            waiting = any(kind not in medians for kind, stamp in self.region_seen.items()
                          if now - stamp < .5 and kind in ("hat/head", "bag", "backpack"))
            if not waiting and all(score <= accessory_negative for score in accessory_scores):
                return "No Duke merch detected", (200, 200, 200)
        return "Unsure - checking visible clothing/accessories", (0, 210, 255)


def associate(detections, tracks, next_id, now, max_gap=1.5):
    # one-to-one associations by best box overlap; discard evidence after gaps
    tracks = {i: track for i, track in tracks.items() if now - track.seen < max_gap}
    pairs = sorted([(overlap(box, track.box), index, i)
                    for index, (box, _) in enumerate(detections)
                    for i, track in tracks.items()], reverse=True)
    assigned, used = {}, set()
    for score, index, i in pairs:
        if score >= .3 and index not in assigned and i not in used:
            assigned[index] = i
            used.add(i)
    for index, (box, _) in enumerate(detections):
        if index not in assigned:
            assigned[index] = next_id
            tracks[next_id] = Track(box, now, now)
            next_id += 1
        track = tracks[assigned[index]]
        track.box, track.seen = box, now
    return assigned, tracks, next_id


def main():
    global RUNTIME
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--rotate180", action="store_true", help="correct an upside-down camera before detection")
    parser.add_argument("--picamera", action="store_true")
    parser.add_argument("--video", type=Path)
    parser.add_argument("--image", type=Path, help="classify a cropped clothing photo and print its score")
    parser.add_argument("--headless", action="store_true", help="print results without opening a window")
    parser.add_argument("--max-frames", type=int, default=0)
    parser.add_argument("--no-ocr", action="store_true")
    parser.add_argument("--tesseract")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--slow", action="store_true", help="longer evidence windows for slow boards")
    parser.add_argument("--engine", choices=("auto", "opencv", "onnx", "directml", "cuda"), default="auto")
    parser.add_argument("--gpu", type=int, default=0, help="CUDA device or DirectML adapter index")
    parser.add_argument("--tf32", action="store_true", help="allow CUDA TF32 arithmetic; validate classification results before use")
    parser.add_argument("--parallel-detectors", action="store_true", help="try overlapping the two independent detector sessions")
    parser.add_argument("--sync-camera", action="store_true", help="disable the latest-frame webcam reader")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--ocr-interval", type=float, default=.8)
    parser.add_argument("--profile", action="store_true", help="print rolling stage timings")
    parser.add_argument('--range-host', default='127.0.0.1')
    parser.add_argument('--range-port', type=int, default=8766)
    parser.add_argument('--aligned', action='store_true', help='sensor beside lens, axes aligned; confirm physically first')
    parser.add_argument('--hfov', type=float, default=60, help='camera horizontal FOV; 60 is an uncalibrated starting estimate')
    parser.add_argument('--sonar-yaw', type=float, default=0, help='sensor points this many degrees right of camera')
    parser.add_argument('--sonar-pitch', type=float, default=0, help='sensor points this many degrees below camera')
    parser.add_argument('--calibration', type=Path, help='camera intrinsics JSON from calibrate_camera.py')
    parser.add_argument('--person-height-m', type=float, help='optional rough check: one upright, fully visible person of this known height')
    parser.add_argument('--serve-fusion', action='store_true', help='serve JSON on localhost:8767 for the team')
    parser.add_argument('--fusion-port', type=int, default=8767)
    parser.add_argument('--fusion-jsonl', type=Path, help='optional timestamped fusion log')
    parser.add_argument('--zone-radius-m', type=float, default=4.0, help='green forward-zone radius in meters, max 4')
    parser.add_argument('--diagnostics', action='store_true', help='print sensor/association/zone status changes')
    parser.add_argument('--save-last-frame', type=Path, help='save camera/radar view for a headless smoke test')
    args = parser.parse_args()
    if args.engine not in ("cuda", "auto"):
        parser.error("This FP16 runtime bundle requires CUDA on the Omen.")
    args.engine = "cuda"
    if args.width < 160 or args.height < 160 or args.ocr_interval < .1 or args.gpu < 0:
        parser.error("width/height must be >=160, ocr-interval >=0.1, gpu >=0")
    if not all(1 <= port <= 65535 for port in (args.range_port, args.fusion_port)):
        parser.error('invalid TCP port')
    if args.video and args.aligned:
        parser.error('recorded video cannot be associated with a live sensor; remove --aligned')
    if args.video and args.serve_fusion:
        parser.error('recorded video is offline only; do not serve it as live robot input')
    geometry = Geometry(hfov_deg=args.hfov, sonar_yaw_deg=args.sonar_yaw,
                        sonar_pitch_deg=args.sonar_pitch, aligned=args.aligned,
                        person_height_m=args.person_height_m)
    rectifier = Rectifier(geometry, args.calibration)
    fusion = Fusion(geometry, zone_radius_m=args.zone_radius_m)
    history_seconds, text_seconds, max_gap = (30, 30, 20) if args.slow else (4, 5, 1.5)
    cv2.setNumThreads(max(1, args.threads))
    RUNTIME = InferenceRuntime(args.engine, args.threads, args.gpu, args.tf32)
    classifier = ApparelClassifier(ROOT / "models/duke_classifier.onnx")
    metrics = json.loads((ROOT / "models/metrics.json").read_text())
    positive, negative = metrics["positive_threshold"], metrics["negative_threshold"]
    if args.image:
        image = cv2.imread(str(args.image))
        if image is None:
            raise SystemExit(f"Could not open {args.image}")
        score = classifier.predict(image)
        label = "Duke apparel model match" if score >= positive else "Other apparel model match" if score <= negative else "Unsure"
        print(json.dumps(dict(label=label, model_score=score)))
        return
    accessory_classifier = ApparelClassifier(ROOT / "models/accessory_classifier.onnx", fit=True)
    accessory_metrics = json.loads((ROOT / "models/accessory_metrics.json").read_text())
    accessory_positive = accessory_metrics["positive_threshold"]
    accessory_negative = accessory_metrics["negative_threshold"]
    ocr_enabled = not args.no_ocr
    if ocr_enabled:
        try:
            configure_tesseract(args.tesseract)
        except Exception as error:
            print(f"OCR unavailable: {error}\nContinuing with the trained image model.")
            ocr_enabled = False
    detector = PersonDetector(ROOT / "models/person_pose.onnx")
    accessory_detector = RadarObjects(load_network(ROOT / 'models/accessory_objects.onnx'))
    camera, pi_camera = None, None
    tracks, next_id, pending = {}, 1, None
    pool = ThreadPoolExecutor(max_workers=1)
    detector_pool = ThreadPoolExecutor(max_workers=2) if args.parallel_detectors else None
    timings = deque(maxlen=60)
    last_completed = None
    started, count = time.monotonic(), 0
    ocr_status = "OCR on" if ocr_enabled else "OCR off"
    distance_reader, fusion_server, fusion_log = None, None, None
    last_diagnostic = None
    try:
        distance_reader = DistanceReader(args.range_host, args.range_port)
        if args.serve_fusion:
            fusion_server = RangeServer(port=args.fusion_port)
        if args.fusion_jsonl:
            fusion_log = args.fusion_jsonl.open('w', encoding='utf-8')
        if args.picamera:
            from picamera2 import Picamera2

            pi_camera = Picamera2()
            pi_camera.configure(pi_camera.create_video_configuration(
                main={"size": (args.width, args.height), "format": "RGB888"}))
            pi_camera.start()
        else:
            camera = cv2.VideoCapture(str(args.video) if args.video else args.camera)
            if not args.video:
                camera.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
                camera.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
                camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if not camera.isOpened():
                raise RuntimeError("Camera unavailable. Close other camera apps or try --camera 1.")
            if not args.video and not args.sync_camera:
                camera = LatestCapture(camera)
        if not args.headless:
            cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(WINDOW, 1500, 800)
        while True:
            cycle_start = time.monotonic()
            if pi_camera is not None:
                frame = pi_camera.capture_array()
            else:
                ok, frame = camera.read()
                if not ok:
                    if args.video:
                        break
                    raise RuntimeError("Could not read a camera frame.")
            captured = (camera.last_timestamp if isinstance(camera, LatestCapture)
                        else time.monotonic())
            frame_stamp = time.time() - (time.monotonic() - captured)
            if args.rotate180:
                frame = cv2.rotate(frame, cv2.ROTATE_180)
            frame = rectifier.apply(frame)
            inference_start = time.monotonic()
            if detector_pool:
                pose_future = detector_pool.submit(detector.detect, frame)
                object_future = detector_pool.submit(accessory_detector.detect, frame)
                detections, objects = pose_future.result(), object_future.result()
            else:
                detections = detector.detect(frame)
                objects = accessory_detector.detect(frame)
            detectors_finished = time.monotonic()
            for box in accessory_detector.people:
                if not detections or max(overlap(box, other) for other, _ in detections) < .30:
                    detections.append((box, np.zeros((17, 3), np.float32)))
            now = time.monotonic()
            assigned, tracks, next_id = associate(detections, tracks, next_id, now, max_gap)
            if pending is not None and pending[0].done():
                future, i, kind, created, ocr_captured = pending
                try:
                    hit = future.result()
                    if hit and i in tracks and tracks[i].created == created:
                        if now - ocr_captured < text_seconds and tracks[i].region_seen.get(kind, -1) >= ocr_captured:
                            tracks[i].text_hits.setdefault(kind, deque(maxlen=10)).append(ocr_captured)
                    ocr_status = "OCR on"
                except Exception as error:
                    print(f"OCR error: {error}")
                    ocr_status = "OCR error - see terminal"
                pending = None
            output = frame.copy()
            candidates, summaries, fusion_people = [], [], []
            owned_objects = {index: [] for index in range(len(detections))}
            owned_regions = set()
            for region in objects:
                owner = accessory_owner(region, detections)
                if owner is not None:
                    owned_objects[owner].append(region)
                    owned_regions.add(id(region))
            for index, (box, points) in enumerate(detections):
                i, track = assigned[index], tracks[assigned[index]]
                visible = clothing_regions(frame, box, points) + owned_objects[index]
                selected = {}
                for region in visible:
                    previous = selected.get(region.kind)
                    if previous is None or region.image.size > previous.image.size:
                        selected[region.kind] = region
                region_scores = {}
                for kind, region in selected.items():
                    track.region_seen[kind] = now
                    if kind in ("shirt", "hat/head", "bag", "backpack"):
                        network = classifier if kind == "shirt" else accessory_classifier
                        score = network.predict(region.image)
                        region_scores[kind] = score
                        track.scores.setdefault(kind, deque(maxlen=80)).append((now, score, region.complete))
                    rx1, ry1, rx2, ry2 = region.box.astype(int)
                    cv2.rectangle(output, (rx1, ry1), (rx2, ry2), (200, 170, 60), 1)
                    if ocr_enabled and min(region.image.shape[:2]) >= 70:
                        candidates.append((track.last_ocr.get(kind, -float("inf")), i, kind, region.image))
                label, color = track.verdict(now, positive, negative, accessory_positive,
                                             accessory_negative, history_seconds, text_seconds)
                x1, y1, x2, y2 = box.astype(int)
                cv2.rectangle(output, (x1, y1), (x2, y2), color, 2)
                summaries.append(dict(id=i, label=label, model_score=region_scores.get("shirt"),
                                      region_scores=region_scores))
                torso = points[[5, 6, 11, 12]]
                visible_torso = torso[torso[:, 2] >= .4, :2]
                anchor = visible_torso.mean(axis=0).tolist() if len(visible_torso) >= 2 else [(x1+x2)/2, (y1+y2)/2]
                fusion_people.append({'id': i, 'label': label, 'box': box.tolist(),
                                      'points': points.tolist(), 'anchor': anchor,
                                      'region_scores': region_scores})
            scene_objects = [{key: value for key, value in obj.items() if key != '_region'} |
                             {'carried_by_person': id(obj['_region']) in owned_regions}
                             for obj in accessory_detector.scene_objects]
            fused = fusion.update(fusion_people, scene_objects, frame.shape[1], frame.shape[0],
                                  frame_stamp, distance_reader.snapshot_at(frame_stamp))
            fused['camera_source'] = 'recorded_video' if args.video else 'live'
            fused['zone_target'] = zone_target(fused)
            fused['output_enabled'] = bool(fusion_server)
            fused['output_transport'] = fusion_server.output_status() if fusion_server else {}
            draw_sonar_guide(output, geometry)
            for person in fused['people']:
                distance = person['distance_m']
                range_label = f'{distance:.2f} m tentative' if distance is not None else 'range unassigned'
                active = fused['zone_target']['active'] and fused['zone_target']['person_id'] == person['id']
                color = (30, 220, 255) if active else COLORS[person['apparel']]
                draw_person_label(output, person['box'], f"#{person['id']} {person['label']} | {range_label}", color)
            draw_range_status(output, fused)
            if args.diagnostics:
                state = (fused['status'], fused['zone_target']['active'], fused['zone_target']['reason'])
                if state != last_diagnostic:
                    print(json.dumps({'diagnostic': {'association': fused['status'],
                          'ultrasonic': fused['ultrasonic'], 'zone_target': fused['zone_target']}},
                          allow_nan=False), flush=True)
                    last_diagnostic = state
            if fusion_server:
                fusion_server.publish(fused)
            if fusion_log:
                fusion_log.write(json.dumps(fused, allow_nan=False) + '\n')
                fusion_log.flush()
            if pending is None and candidates:
                last, i, kind, crop = min(candidates, key=lambda row: row[0])
                if now - last >= args.ocr_interval:
                    tracks[i].last_ocr[kind] = now
                    pending = (pool.submit(read_duke, crop.copy()), i, kind, tracks[i].created, now)
            count += 1
            finished = time.monotonic()
            timings.append({"detectors_ms": 1000 * (detectors_finished - inference_start),
                            "regions_ms": 1000 * (finished - detectors_finished),
                            "pipeline_ms": 1000 * (finished - inference_start),
                            "cycle_ms": 1000 * (finished - (last_completed or cycle_start)),
                            "frame_age_ms": 1000 * (finished - captured)})
            last_completed = finished
            rolling_fps = 1000 / max(.001, np.mean([t["cycle_ms"] for t in timings]))
            if args.headless:
                print(json.dumps(fused, allow_nan=False), flush=True)
            else:
                cv2.rectangle(output, (0, 0), (output.shape[1], 53), (15, 15, 15), -1)
                for row, text in enumerate((f"{rolling_fps:.1f} processed FPS | {ocr_status} | Q: quit",
                                            "Labels describe visible apparel; student/fan status is unverified.")):
                    cv2.putText(output, text, (10, 20 + row * 22),
                                cv2.FONT_HERSHEY_SIMPLEX, .48, (255, 255, 255), 1)
                output = combined_view(output, fused, geometry.hfov_deg)
                cv2.imshow(WINDOW, output)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
                if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                    break
            if args.save_last_frame:
                view = combined_view(output, fused, geometry.hfov_deg) if args.headless else output
                if not cv2.imwrite(str(args.save_last_frame), view):
                    raise RuntimeError('could not save radar frame')
            if args.profile and count % 30 == 0:
                print(json.dumps({"profile": {key: round(float(np.mean([t[key] for t in timings])), 2)
                                              for key in timings[0]}, "processed_fps": round(rolling_fps, 2)}), flush=True)
            if args.max_frames and count >= args.max_frames:
                break
    finally:
        if fusion_log:
            fusion_log.close()
        if fusion_server:
            fusion_server.close()
        if distance_reader:
            distance_reader.close()
        pool.shutdown(wait=True, cancel_futures=True)
        if detector_pool:
            detector_pool.shutdown(wait=True, cancel_futures=True)
        if camera is not None:
            camera.release()
        if pi_camera is not None:
            pi_camera.stop()
            pi_camera.close()
        if not args.headless:
            cv2.destroyAllWindows()
        if timings:
            print(json.dumps({"summary": {"frames": count, "engines": RUNTIME.loaded,
                  "window_frames": len(timings),
                  "mean_ms": {key: round(float(np.mean([t[key] for t in timings])), 2)
                              for key in timings[0]},
                  "processed_fps": round(1000 / np.mean([t["cycle_ms"] for t in timings]), 2)}}), flush=True)


if __name__ == "__main__":
    main()
