"""Collect public apparel product images and record source labels and hashes."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
import json
from pathlib import Path
import random
import re
import time
from urllib.parse import urlencode

import numpy as np
from PIL import Image
import requests


def get_json(url):
    for attempt in range(3):
        try:
            response = requests.get(url, timeout=35)
            response.raise_for_status()
            return response.json()
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def catalog():
    rows = []
    official = "https://shop.duke.edu"
    for offset in (0, 100, 200):
        params = dict(c=4811716, commercecategoryurl="/duke-men/mens-tees",
                      country="US", currency="USD", fieldset="search",
                      language="en", limit=100, n=2, offset=offset, pricelevel=5,
                      sort="commercecategory:desc", use_pcv="F")
        page = get_json(official + "/api/items?" + urlencode(params))
        for item in page["items"]:
            title = item.get("storedisplayname2", "")
            if "duke" not in title.lower():
                continue
            images = item.get("itemimages_detail", {}).get("urls", [])
            if not images:
                continue
            rows.append(dict(label=1, source="duke_store", title=title,
                             product_id="duke-" + str(item["internalid"]),
                             product_url=official + "/" + item["urlcomponent"],
                             image_url=images[0]["url"]))

    collections = {"duke-blue-devils": 1, "kentucky-wildcats": 0,
                   "north-carolina-tar-heels": 0, "kansas-jayhawks": 0,
                   "penn-state-nittany-lions": 0, "michigan-wolverines": 0}
    rng = random.Random(47)
    for collection, label in collections.items():
        url = f"https://www.47brand.com/collections/{collection}/products.json?limit=250"
        data = get_json(url)
        products = [p for p in data["products"] if p["product_type"] == "APP"]
        products = [p for p in products if not re.search(
            "BACKER|SHORTS|PANTS|JOGGER|SOCK", p["title"], re.I)]
        rng.shuffle(products)
        if not label:
            products = products[:40]
        for product in products:
            if not product["images"]:
                continue
            rows.append(dict(label=label, source="47brand", title=product["title"],
                             product_id="47-" + str(product["id"]),
                             product_url="https://www.47brand.com/products/" + product["handle"],
                             image_url=product["images"][0]["src"]))
    basics = get_json("https://wholesale.trueclassictees.com/collections/all/products.json?limit=250")
    products = [p for p in basics["products"] if re.search(
        r"Crew|Polo|Hood|Henley|V-Neck", p["title"], re.I)]
    products = [p for p in products if not re.search(r"pack|bundle", p["title"], re.I)]
    rng.shuffle(products)
    for product in products[:48]:
        if product["images"]:
            rows.append(dict(label=0, source="trueclassic", title=product["title"],
                             product_id="tc-" + str(product["id"]),
                             product_url="https://wholesale.trueclassictees.com/products/" + product["handle"],
                             image_url=product["images"][0]["src"]))
    return rows


def download(row, directory):
    row = dict(row)
    try:
        response = requests.get(row["image_url"], timeout=35)
        response.raise_for_status()
        image = Image.open(BytesIO(response.content)).convert("RGB")
        if min(image.size) < 180:
            return None
        image.thumbnail((900, 900))
        if row.get("derived") and row.get("crop_box"):
            image = image.crop(tuple(row["crop_box"]))
        filename = row["product_id"] + ".jpg"
        image.save(directory / filename, quality=94)
        row["file"] = filename
        row["sha256"] = hashlib.sha256((directory / filename).read_bytes()).hexdigest()
        row["retrieved_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        return row
    except Exception as error:
        print(f"Skipped {row['product_id']}: {error}", flush=True)
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.manifest:
        rows = json.loads(args.manifest.read_text())["images"]
    else:
        rows = catalog()
    print(f"Downloading {len(rows)} public product photos", flush=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        saved = list(pool.map(lambda row: download(row, args.output), rows))
    saved = [row for row in saved if row]
    document = {"label_definition": {"0": "other apparel", "1": "Duke branded apparel"},
                "image_rights": "Source owners retain image rights. Raw images are not distributed.",
                "images": saved}
    (args.output / "manifest.json").write_text(json.dumps(document, indent=2))
    print(f"Saved {len(saved)} images; Duke={sum(row['label'] for row in saved)}", flush=True)


if __name__ == "__main__":
    main()
