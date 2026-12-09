"""Fine-tune MobileNetV3 on grouped apparel or accessory examples and export ONNX."""

import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import random
import re
import time

import cv2
import numpy as np
from PIL import Image, ImageOps
from sklearn.metrics import accuracy_score, balanced_accuracy_score, confusion_matrix, roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold
import torch
from torch import nn
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms


MEAN = [0.485, 0.456, 0.406]
STD = [0.229, 0.224, 0.225]


def catalog_crop(image, view):
    width, height = image.size
    if view == 0:
        return image.crop((int(width * .25), int(height * .10),
                           int(width * .75), int(height * .68)))
    return image.crop((int(width * .12), int(height * .04),
                       int(width * .88), int(height * .88)))


def phash(image):
    gray = np.asarray(image.convert("L").resize((32, 32)), np.float32)
    dct = cv2.dct(gray)[:8, :8].flatten()[1:]
    return dct > np.median(dct)


def make_groups(rows, directory):
    parents = list(range(len(rows)))

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    titles, hashes = [], []
    for row in rows:
        title = re.sub(r"[^a-z0-9 ]", "", row["title"].lower())
        titles.append(re.sub(r"\s+", " ", title).strip())
        with Image.open(directory / row["file"]) as image:
            hashes.append((phash(image), phash(catalog_crop(image, 0))))
    for i in range(len(rows)):
        for j in range(i):
            same_title = titles[i] == titles[j]
            same_hash = rows[i]["sha256"] == rows[j]["sha256"]
            similar = (np.count_nonzero(hashes[i][0] != hashes[j][0]) <= 6
                       and np.count_nonzero(hashes[i][1] != hashes[j][1]) <= 6)
            if same_title or same_hash or similar:
                parents[root(i)] = root(j)
    return np.array([root(i) for i in range(len(rows))])


class Apparel(Dataset):
    def __init__(self, rows, directory, augment, view="apparel"):
        self.rows, self.directory, self.augment = rows, directory, augment
        self.view = view
        steps = [transforms.Resize((224, 224))]
        if augment:
            steps += [transforms.RandomAffine(8, translate=(.04, .04), scale=(.90, 1.10)),
                      transforms.RandomPerspective(.30 if view == "full" else .12,
                                                   p=.35 if view == "full" else .25),
                      transforms.ColorJitter(.25, .20, .12, .015),
                      transforms.RandomApply([transforms.GaussianBlur(3)], p=.15)]
        steps += [transforms.ToTensor(), transforms.Normalize(MEAN, STD)]
        self.transform = transforms.Compose(steps)

    def __len__(self):
        return len(self.rows) * 2

    def __getitem__(self, index):
        row, view = self.rows[index // 2], index % 2
        with Image.open(self.directory / row["file"]) as image:
            image = image.convert("RGB")
            if self.view == "full":
                if view == 1:
                    w, h = image.size
                    image = image.crop((int(w*.03), int(h*.03), int(w*.97), int(h*.97)))
                image = ImageOps.pad(image, (224, 224), method=Image.Resampling.BILINEAR,
                                     color=(127, 127, 127))
            else:
                image = catalog_crop(image, view)
            tensor = self.transform(image)
        return tensor, row["label"]


def evaluate(model, loader):
    probabilities, labels = [], []
    model.eval()
    with torch.inference_mode():
        for images, target in loader:
            probabilities.extend(model(images).softmax(1)[:, 1].tolist())
            labels.extend(target.tolist())
    return np.array(probabilities).reshape(-1, 2).mean(1), np.array(labels)[::2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--backbone", choices=["small", "large"], default="large")
    parser.add_argument("--view", choices=["apparel", "full"], default="apparel")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(4)
    torch.manual_seed(42)
    random.seed(42)
    np.random.seed(42)
    document = json.loads((args.data / "manifest.json").read_text())
    rows = document["images"]
    splits = {"train": [], "validation": [], "test": []}
    conflicts = set()
    if all(row.get("split") in splits and "group" in row for row in rows):
        # replay published train/validation/test assignments without reshuffling
        for row in rows:
            splits[row["split"]].append(row)
    else:
        groups = make_groups(rows, args.data)
        # conflicting catalog labels in a near-duplicate group are excluded
        conflicts = {g for g in groups if len({rows[i]["label"] for i in np.where(groups == g)[0]}) > 1}
        selected = [i for i, g in enumerate(groups) if g not in conflicts]
        rows = [rows[i] for i in selected]
        groups = groups[selected]
        labels = np.array([row["label"] for row in rows])
        splitter = StratifiedGroupKFold(5, shuffle=True, random_state=42)
        folds = list(splitter.split(np.zeros(len(rows)), labels, groups))
        test, validation = set(folds[0][1]), set(folds[1][1])
        for i, row in enumerate(rows):
            row["group"] = int(groups[i])
            row["split"] = "test" if i in test else "validation" if i in validation else "train"
            splits[row["split"]].append(row)
    group_sets = [{row["group"] for row in split} for split in splits.values()]
    assert all(not group_sets[i] & group_sets[j] for i in range(3) for j in range(i))
    document["images"] = rows
    if conflicts:
        document["excluded_conflicting_groups"] = len(conflicts)
    else:
        document.setdefault("excluded_conflicting_groups", 0)
    (args.output / "dataset_manifest.json").write_text(json.dumps(document, indent=2))
    loaders = {name: DataLoader(Apparel(split, args.data, name == "train", args.view),
                               batch_size=24, shuffle=name == "train", num_workers=0)
               for name, split in splits.items()}
    print("splits", {name: dict(Counter(row["label"] for row in split))
                     for name, split in splits.items()}, flush=True)
    if args.backbone == "large":
        model = models.mobilenet_v3_large(weights=models.MobileNet_V3_Large_Weights.DEFAULT)
    else:
        model = models.mobilenet_v3_small(weights=models.MobileNet_V3_Small_Weights.DEFAULT)
    model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, 2)
    for layer in model.features[:6]:
        for parameter in layer.parameters():
            parameter.requires_grad = False
    optimizer = torch.optim.AdamW([
        {"params": [p for p in model.features.parameters() if p.requires_grad], "lr": 0.00015},
        {"params": model.classifier.parameters(), "lr": 0.001},
    ], weight_decay=.01)
    counts = np.bincount([row["label"] for row in splits["train"]])
    criterion = nn.CrossEntropyLoss(weight=torch.tensor(counts.sum() / (2 * counts), dtype=torch.float32))
    best_loss, best_accuracy, best, best_epoch = float("inf"), -1, None, 0
    history = []
    started = time.time()
    for epoch in range(args.epochs):
        model.train()
        # keep pretrained batch-normalization statistics stable on this small dataset
        for module in model.modules():
            if isinstance(module, nn.BatchNorm2d):
                module.eval()
        loss_sum, count = 0, 0
        for images, target in loaders["train"]:
            optimizer.zero_grad(set_to_none=True)
            loss = criterion(model(images), target)
            loss.backward()
            optimizer.step()
            loss_sum += loss.item() * len(target)
            count += len(target)
        scores, targets = evaluate(model, loaders["validation"])
        val_loss = float(-np.mean(targets * np.log(scores + 1e-7)
                                  + (1 - targets) * np.log(1 - scores + 1e-7)))
        accuracy = float(balanced_accuracy_score(targets, scores >= .5))
        history.append(dict(epoch=epoch + 1, train_loss=loss_sum / count,
                            validation_loss=val_loss, validation_balanced_accuracy=accuracy))
        print(history[-1], "elapsed", round(time.time() - started), flush=True)
        if accuracy > best_accuracy or (accuracy == best_accuracy and val_loss < best_loss):
            best_loss, best_accuracy = val_loss, accuracy
            best, best_epoch = copy.deepcopy(model.state_dict()), epoch + 1
        if epoch + 1 - best_epoch >= 6:
            break
    model.load_state_dict(best)
    model.eval()
    scores, targets = evaluate(model, loaders["validation"])
    # choose conservative operating thresholds using only validation examples
    positive_threshold, negative_threshold = .995, .005
    for threshold in np.linspace(.90, .995, 40):
        predicted = scores >= threshold
        if predicted.sum() >= 5 and targets[predicted].mean() >= .95:
            positive_threshold = float(threshold)
            break
    for threshold in np.linspace(.10, .005, 40):
        predicted = scores <= threshold
        if predicted.sum() >= 5 and (1 - targets[predicted]).mean() >= .95:
            negative_threshold = float(threshold)
            break
    test_scores, test_targets = evaluate(model, loaders["test"])
    predictions = test_scores >= .5
    decided = (test_scores >= positive_threshold) | (test_scores <= negative_threshold)
    positive = test_scores >= positive_threshold
    metrics = {
        "task": ("Duke accessories versus comparison accessories or no hat" if args.view == "full"
                 else "Duke branded apparel versus comparison apparel; enrollment is not a label"),
        "backbone": f"torchvision MobileNetV3 {args.backbone} ImageNet pretrained, fine-tuned tail and classifier",
        "counts": {name: {"total": len(split), "duke": sum(r['label'] for r in split),
                           "other": sum(1-r['label'] for r in split),
                           "groups": len({r['group'] for r in split})} for name, split in splits.items()},
        "best_epoch": best_epoch, "history": history,
        "view": args.view,
        "test_accuracy_at_0_5": float(accuracy_score(test_targets, predictions)),
        "test_balanced_accuracy_at_0_5": float(balanced_accuracy_score(test_targets, predictions)),
        "test_auc": float(roc_auc_score(test_targets, test_scores)),
        "test_confusion_at_0_5": confusion_matrix(test_targets, predictions).tolist(),
        "positive_threshold": positive_threshold, "negative_threshold": negative_threshold,
        "test_decision_coverage": float(decided.mean()),
        "test_decided_accuracy": float(accuracy_score(test_targets[decided], predictions[decided])) if decided.any() else None,
        "test_positive_precision": float(test_targets[positive].mean()) if positive.any() else None,
        "test_positive_recall": float(positive[test_targets == 1].mean()),
        "limitations": ["Catalog photos, not a webcam benchmark", "Limited apparel sources and comparison brands",
                        "No labeled examples from the user's room", "Scores are not calibrated probabilities of affiliation",
                        "Pose, OCR, and temporal fusion were not measured by this classifier-only test"],
        "test_predictions": [dict(product_id=row["product_id"], label=int(label), score=float(score))
                             for row, label, score in zip(splits["test"], test_targets, test_scores)],
    }
    (args.output / "metrics.json").write_text(json.dumps(metrics, indent=2))
    torch.save(best, args.output / "duke_classifier.pt")
    torch.onnx.export(model, torch.zeros(1, 3, 224, 224),
                      str(args.output / "duke_classifier.onnx"), opset_version=12,
                      input_names=["image"], output_names=["logits"], dynamo=False)
    print(json.dumps({k: v for k, v in metrics.items() if k not in ("history", "test_predictions")}, indent=2), flush=True)


if __name__ == "__main__":
    main()
