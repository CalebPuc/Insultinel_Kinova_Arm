"""Torso geometry and OCR shared by the webcam program."""
import re
import shutil
from pathlib import Path
import cv2
import numpy as np
import pytesseract


def torso_crop(frame, keypoints):
    # coco indices: shoulders 5/6, hips 11/12
    selected = keypoints[[5, 6, 11, 12]]
    if np.any(selected[:, 2] < 0.55):
        return None
    shoulders = selected[:2, :2]
    hips = selected[2:, :2]
    shoulders = shoulders[np.argsort(shoulders[:, 0])]
    hips = hips[np.argsort(hips[:, 0])]
    points = np.array([shoulders[0], shoulders[1], hips[1], hips[0]], np.float32)
    height, width = frame.shape[:2]
    if np.any(points < 2) or np.any(points[:, 0] >= width - 2):
        return None
    if np.any(points[:, 1] >= height - 2):
        return None
    if not cv2.isContourConvex(points.reshape(-1, 1, 2)):
        return None
    crop_width = int(max(np.linalg.norm(points[1] - points[0]),
                         np.linalg.norm(points[2] - points[3])))
    crop_height = int(min(np.linalg.norm(points[3] - points[0]),
                          np.linalg.norm(points[2] - points[1])))
    if crop_width < 65 or crop_height < 80:
        return None
    # straighten a tilted torso before reading the shirt
    target = np.array([[0, 0], [crop_width - 1, 0],
                       [crop_width - 1, crop_height - 1],
                       [0, crop_height - 1]], np.float32)
    transform = cv2.getPerspectiveTransform(points, target)
    crop = cv2.warpPerspective(frame, transform, (crop_width, crop_height))
    # discard torso edges, which often include arms or background
    mx, my = max(1, crop_width // 12), max(1, crop_height // 20)
    return crop[my:-my, mx:-mx], points

def has_duke_word(data, scale):
    # accept exact whole words with readable source letters and strong OCR scores
    tokens = []
    for i, text in enumerate(data["text"]):
        clean = re.sub(r"^[^A-Z]+|[^A-Z]+$", "", text.upper())
        confidence = float(data["conf"][i])
        height = data["height"][i] / scale
        if clean and confidence >= 70 and height >= 10:
            tokens.append((i, clean))
            if clean == "DUKE":
                return True
    # spaced D U K E must be consecutive tokens on the same text line
    for start in range(len(tokens) - 3):
        group = tokens[start:start + 4]
        if [word for _, word in group] != list("DUKE"):
            continue
        indices = [i for i, _ in group]
        if indices != list(range(indices[0], indices[0] + 4)):
            continue
        lines = {(data["block_num"][i], data["par_num"][i],
                  data["line_num"][i]) for i in indices}
        if len(lines) == 1:
            return True
    return False

def read_duke(torso):
    gray = cv2.cvtColor(torso, cv2.COLOR_BGR2GRAY)
    scale = max(1.0, min(3.0, 800 / gray.shape[1]))
    gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    contrast = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    _, binary = cv2.threshold(contrast, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # dark text on a light field is a useful second pass for white shirt lettering
    if np.median(binary) < 128:
        binary = cv2.bitwise_not(binary)
    for image in (contrast, binary):
        image = cv2.copyMakeBorder(image, 15, 15, 15, 15,
                                   cv2.BORDER_CONSTANT, value=255)
        data = pytesseract.image_to_data(
            image, lang="eng", config="--psm 11", timeout=2,
            output_type=pytesseract.Output.DICT,
        )
        if has_duke_word(data, scale):
            return True
    return False

def configure_tesseract(executable):
    windows = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if executable:
        pytesseract.pytesseract.tesseract_cmd = executable
    elif windows.exists():
        pytesseract.pytesseract.tesseract_cmd = str(windows)
    elif not shutil.which("tesseract"):
        raise RuntimeError("Install Tesseract or pass --tesseract with its executable path.")
    pytesseract.get_tesseract_version()
