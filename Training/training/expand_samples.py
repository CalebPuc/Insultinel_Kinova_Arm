"""Add catalog examples while protecting the published validation/test products."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import re
import shutil
from urllib.parse import urlencode

import numpy as np
from PIL import Image
import requests

from collect_data import get_json, download
from train import make_groups, phash, catalog_crop


def fetch(url):
    try:
        return get_json(url)
    except requests.RequestException as error:
        print(f"Skipped unavailable catalog: {url}: {error}", flush=True)
        return {"items": [], "products": []}


def candidates():
    rows = {"apparel": [], "accessories": []}
    for category in ("mens-hoodies", "mens-crew-sweatshirts", "mens-outerwear", "mens-polos"):
        params = dict(c=4811716, commercecategoryurl="/duke-men/"+category,
                      country="US", currency="USD", fieldset="search", language="en",
                      limit=100, n=2, offset=0, pricelevel=5, sort="commercecategory:desc", use_pcv="F")
        data = fetch("https://shop.duke.edu/api/items?"+urlencode(params))
        for p in data.get("items", []):
            images = p.get("itemimages_detail", {}).get("urls", [])
            title = p.get("storedisplayname2", "")
            if images and re.search("Duke|Blue Devil", title, re.I):
                rows["apparel"].append(dict(label=1, source="duke_store", kind="apparel",
                    title=title, product_id="more-duke-"+str(p["internalid"]),
                    product_url="https://shop.duke.edu/"+p["urlcomponent"], image_url=images[0]["url"]))

    rng = random.Random(2026)
    teams = [("duke-blue-devils", 1), ("depaul-blue-demons", 0),
             ("notre-dame-fighting-irish", 0), ("michigan-wolverines", 0),
             ("penn-state-nittany-lions", 0), ("georgetown-hoyas", 0)]
    for team, label in teams:
        data = fetch(f"https://www.47brand.com/collections/{team}/products.json?limit=250")
        for product_type, target, kind in [("APP", "apparel", "apparel"), ("HDW", "accessories", "hat")]:
            products = [p for p in data.get("products", []) if p["product_type"] == product_type]
            products = [p for p in products if not re.search("SHORTS|PANTS|SOCK|BACKER", p["title"], re.I)]
            rng.shuffle(products)
            for p in products[:45]:
                images = [i for i in p["images"] if not re.search(r"-HR-B|_back|BACK", i["src"], re.I)]
                if images:
                    rows[target].append(dict(label=label, source="47brand", kind=kind,
                        title=p["title"], product_id="more-47-"+str(p["id"]),
                        product_url="https://www.47brand.com/products/"+p["handle"], image_url=images[0]["src"]))

    for team, label in [("duke-blue-devils", 1), ("kentucky-wildcats", 0),
                         ("north-carolina-tar-heels", 0), ("kansas-jayhawks", 0)]:
        data = fetch(f"https://www.campuscolors.com/collections/{team}/products.json?limit=250")
        for p in data.get("products", [])[:70]:
            if not p["images"]:
                continue
            title = p["title"]
            if re.search("hat|cap|beanie|visor", title, re.I):
                target, kind = "accessories", "hat"
            elif re.search("shirt|tee|hood|crew|polo|jacket|tank", title, re.I):
                target, kind = "apparel", "apparel"
            else:
                continue
            rows[target].append(dict(label=label, source="campuscolors", kind=kind, title=title,
                product_id="more-campus-"+str(p["id"]),
                product_url="https://www.campuscolors.com/products/"+p["handle"], image_url=p["images"][0]["src"]))

    basic = fetch("https://wholesale.trueclassictees.com/collections/all/products.json?limit=250&page=2")
    products = [p for p in basic.get("products", []) if re.search("crew|hood|polo|henley|v-neck", p["title"], re.I)
                and not re.search("pack|bundle", p["title"], re.I)]
    rng.shuffle(products)
    for p in products[:70]:
        if p["images"]:
            rows["apparel"].append(dict(label=0, source="trueclassic", kind="apparel", title=p["title"],
                product_id="more-tc-"+str(p["id"]), product_url="https://wholesale.trueclassictees.com/products/"+p["handle"],
                image_url=p["images"][0]["src"]))

    # extra catalog angles are only accepted after OCR confirms a visible DUKE word
    for category in ("mens-headwear", "mens-tees"):
        params = dict(c=4811716, commercecategoryurl="/duke-men/"+category,
                      country="US", currency="USD", fieldset="search", language="en",
                      limit=100, n=2, offset=0, pricelevel=5, sort="commercecategory:desc", use_pcv="F")
        data = fetch("https://shop.duke.edu/api/items?"+urlencode(params))
        for p in data.get("items", []):
            title = p.get("storedisplayname2", "")
            if not re.search("Duke|Blue Devil", title, re.I):
                continue
            target, kind = ("accessories", "hat") if category=="mens-headwear" else ("apparel", "apparel")
            for view, image in enumerate(p.get("itemimages_detail", {}).get("urls", [])[1:3], 1):
                rows[target].append(dict(label=1, source="duke_store", kind=kind, title=title,
                    product_id=f"more-angle-{p['internalid']}-v{view}",
                    product_url="https://shop.duke.edu/"+p["urlcomponent"], image_url=image["url"],
                    requires_visible_text=True))
    return rows


def fingerprints(rows, directory):
    hashes = []
    for row in rows:
        with Image.open(directory/row["file"]) as im:
            hashes.append((phash(im), phash(catalog_crop(im, 0))))
    return hashes


def append_protected(old_document, old_directory, fresh, directory):
    old = old_document["images"]
    downloaded_count = len(fresh)
    old_sha = {row["sha256"] for row in old}
    unique = {row["sha256"]: row for row in fresh if row["sha256"] not in old_sha}
    fresh = list(unique.values())
    for row in old:
        shutil.copyfile(old_directory/row["file"], directory/row["file"])
    old_hashes = fingerprints(old, directory)
    new_hashes = fingerprints(fresh, directory)
    new_groups = make_groups(fresh, directory)
    rejected, matches = set(), {}
    for i, row in enumerate(fresh):
        for j, previous in enumerate(old):
            same = (row["product_url"].split("?")[0] == previous["product_url"].split("?")[0]
                    or re.sub(r"\W", "", row["title"].lower()) == re.sub(r"\W", "", previous["title"].lower())
                    or row["sha256"] == previous["sha256"])
            similar = (np.count_nonzero(new_hashes[i][0] != old_hashes[j][0]) <= 6
                       and np.count_nonzero(new_hashes[i][1] != old_hashes[j][1]) <= 6)
            if same or similar:
                if previous["split"] != "train" or previous["label"] != row["label"]:
                    rejected.add(int(new_groups[i]))
                else:
                    matches[int(new_groups[i])] = previous["group"]
    # reject contradictory labels within the new connected groups
    for group in set(new_groups.tolist()):
        if len({fresh[i]["label"] for i in np.where(new_groups==group)[0]}) > 1:
            rejected.add(group)
    rng = random.Random(2026)
    next_group = max(r["group"] for r in old)+1
    assignments = {}
    for group in sorted(set(new_groups.tolist())-rejected):
        if group in matches:
            assignments[group] = (matches[group], "train")
        else:
            assignments[group] = (next_group, "validation" if rng.random()<.20 else "train")
            next_group += 1
    added = []
    for i, row in enumerate(fresh):
        group = int(new_groups[i])
        if group in assignments:
            row["group"], row["split"] = assignments[group]
            row["expansion"] = "additional public catalog sample"
            added.append(row)
    result = dict(old_document)
    result["images"] = old + added
    result["expansion_summary"] = dict(previous=len(old), added=len(added),
        downloaded_new=downloaded_count, excluded_new=downloaded_count-len(added),
        protected_test_ids=[r["product_id"] for r in old if r["split"]=="test"],
        split_counts=dict(Counter(r["split"] for r in old+added)),
        protection="New groups matching any published validation/test product were excluded; old assignments were retained.")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True,
                        help="workspace holding original image folders")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    data = candidates()
    for name, manifest, old_dir in [("apparel","dataset_manifest.json","duke_training_data"),
                                    ("accessories","accessory_manifest.json","duke_accessory_data")]:
        old_doc = json.loads((root / "models" / manifest).read_text())
        known_urls = {row["image_url"].split("?")[0] for row in old_doc["images"]}
        candidates_by_url = {row["image_url"].split("?")[0]: row for row in data[name]}
        rows = [row for url, row in candidates_by_url.items() if url not in known_urls]
        folder = args.output / name
        folder.mkdir(parents=True, exist_ok=True)
        print(name, "new candidate downloads", len(rows), flush=True)
        with ThreadPoolExecutor(max_workers=6) as pool:
            downloaded = list(pool.map(lambda row: download(row, folder), rows))
        downloaded = [row for row in downloaded if row]
        import cv2
        import sys
        sys.path.insert(0, str(root))
        from cues import read_duke
        accepted = []
        for row in downloaded:
            if row.get("requires_visible_text"):
                try:
                    if not read_duke(cv2.imread(str(folder / row["file"]))):
                        continue
                except RuntimeError:
                    continue
                row["review"] = "Exact DUKE word confirmed by OCR on an additional product view."
            accepted.append(row)
        document = append_protected(old_doc, args.root / old_dir, accepted, folder)
        (folder / "manifest.json").write_text(json.dumps(document, indent=2))
        summary = {key: value for key, value in document["expansion_summary"].items()
                   if key != "protected_test_ids"}
        print(name, summary, flush=True)


if __name__ == "__main__":
    main()
