"""Collect Duke and comparison headwear and bags with source provenance."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import re
from urllib.parse import urlencode

from collect_data import get_json, download


def catalog():
    rows, seen = [], set()
    categories = [("/duke-men/mens-headwear", "hat"),
                  ("/gifts/school-supplies/backpacks-and-bags", "bag"),
                  ("/duke-women/womens-accessories/bags-and-purses", "bag")]
    for category, kind in categories:
        for offset in (0, 100):
            params = dict(c=4811716, commercecategoryurl=category, country="US",
                          currency="USD", fieldset="search", language="en",
                          limit=100, n=2, offset=offset, pricelevel=5,
                          sort="commercecategory:desc", use_pcv="F")
            page = get_json("https://shop.duke.edu/api/items?" + urlencode(params))
            for item in page["items"]:
                title = item.get("storedisplayname2", "")
                images = item.get("itemimages_detail", {}).get("urls", [])
                if not images or item["internalid"] in seen:
                    continue
                if not re.search(r"Duke|Blue Devil", title, re.I):
                    continue
                if kind == "bag" and re.search(r"tag|wallet|card holder|diaper|clutch", title, re.I):
                    continue
                seen.add(item["internalid"])
                rows.append(dict(label=1, source="duke_store", kind=kind,
                                 title=title, product_id="accessory-duke-" + str(item["internalid"]),
                                 product_url="https://shop.duke.edu/" + item["urlcomponent"],
                                 image_url=images[0]["url"]))
            if offset + 100 >= page["total"]:
                break
    rng = random.Random(91)
    for collection, label in [("duke-blue-devils", 1), ("kentucky-wildcats", 0),
                              ("north-carolina-tar-heels", 0), ("kansas-jayhawks", 0)]:
        products = get_json(f"https://www.47brand.com/collections/{collection}/products.json?limit=250")["products"]
        hats = [p for p in products if p["product_type"] == "HDW"]
        rng.shuffle(hats)
        for product in hats[:40]:
            # avoid catalog back views that do not display any affiliation cue
            images = [im for im in product["images"] if not re.search(
                r"-HR-B|_back|BACK", im["src"], re.I)][:2]
            for view, image in enumerate(images):
                rows.append(dict(label=label, source="47brand", kind="hat",
                                 title=product["title"],
                                 product_id=f"accessory-47-{product['id']}-v{view}",
                                 product_url="https://www.47brand.com/products/" + product["handle"],
                                 image_url=image["src"]))
    bags = get_json("https://topodesigns.com/collections/backpacks/products.json?limit=250")["products"]
    rng.shuffle(bags)
    for product in bags[:55]:
        if product["images"]:
            rows.append(dict(label=0, source="topodesigns", kind="bag",
                             title=product["title"], product_id="accessory-topo-" + str(product["id"]),
                             product_url="https://topodesigns.com/products/" + product["handle"],
                             image_url=product["images"][0]["src"]))
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rows = json.loads(args.manifest.read_text())["images"] if args.manifest else catalog()
    print(f"Downloading {len(rows)} accessory photos", flush=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        saved = list(pool.map(lambda row: download(row, args.output), rows))
    saved = [row for row in saved if row]
    document = {"label_definition": {"0": "comparison accessory or no hat", "1": "Duke accessory"},
                "images": saved, "image_rights": "Source owners retain image rights."}
    (args.output / "manifest.json").write_text(json.dumps(document, indent=2))
    print(f"Saved {len(saved)} accessory images", flush=True)


if __name__ == "__main__":
    main()
