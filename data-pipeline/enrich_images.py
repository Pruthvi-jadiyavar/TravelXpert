"""Enrich image references with verified creator/photographer and license metadata.

Queries Wikimedia Commons MediaWiki API (`prop=imageinfo&iiprop=extmetadata|url`)
and caches responses locally so repeated runs never spam Commons.

Usage:
    python enrich_images.py --limit 200
"""

import argparse
import html
import json
import logging
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx

from config import CACHE_DIR, OUTPUT_DIR, USER_AGENT

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("enrich_images")

IMAGE_CACHE_FILE = CACHE_DIR / "commons_image_cache.json"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"


def _strip_html(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = re.sub(r"<[^>]+>", "", html.unescape(raw)).strip()
    return " ".join(cleaned.split())[:140] or None


def _commons_filename(image: dict[str, Any]) -> str | None:
    attr_url = image.get("attributionUrl") or ""
    if "commons.wikimedia.org/wiki/File:" in attr_url:
        return unquote(attr_url.rsplit("File:", 1)[-1]).replace(" ", "_")
    url = image.get("url") or ""
    if "Special:FilePath/" in url:
        return unquote(url.split("Special:FilePath/", 1)[-1].split("?")[0]).replace(" ", "_")
    return None


def load_cache() -> dict[str, dict[str, Any]]:
    if not IMAGE_CACHE_FILE.exists():
        return {}
    try:
        return json.loads(IMAGE_CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_cache(cache: dict[str, dict[str, Any]]) -> None:
    tmp = IMAGE_CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    tmp.replace(IMAGE_CACHE_FILE)


def fetch_commons_batch(filenames: list[str], cache: dict[str, dict[str, Any]]) -> None:
    missing = [f for f in dict.fromkeys(filenames) if f and f not in cache]
    if not missing:
        return
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    with httpx.Client(timeout=20.0, headers=headers) as client:
        for i in range(0, len(missing), 25):
            batch = missing[i : i + 25]
            titles = "|".join(f"File:{name}" for name in batch)
            try:
                resp = client.get(
                    COMMONS_API,
                    params={
                        "action": "query",
                        "titles": titles,
                        "prop": "imageinfo",
                        "iiprop": "url|extmetadata",
                        "iiurlwidth": 960,
                        "format": "json",
                    },
                )
                resp.raise_for_status()
                pages = (resp.json().get("query") or {}).get("pages") or {}
                for page in pages.values():
                    title = (page.get("title") or "").replace("File:", "", 1).replace(" ", "_")
                    info = (page.get("imageinfo") or [None])[0]
                    if not info:
                        continue
                    ext = info.get("extmetadata") or {}
                    creator = _strip_html((ext.get("Artist") or {}).get("value"))
                    lic = _strip_html((ext.get("LicenseShortName") or {}).get("value"))
                    thumb = info.get("thumburl") or info.get("url")
                    if title:
                        cache[title] = {
                            "url": thumb,
                            "creator": creator,
                            "license": lic or "See Wikimedia Commons file page",
                            "attributionUrl": info.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/File:{title}",
                            "source": "Wikimedia Commons",
                        }
            except httpx.HTTPError as exc:
                logger.warning("Commons imageinfo batch failed: %s", exc)
            for name in batch:
                cache.setdefault(name, {"empty": True})
            save_cache(cache)
            time.sleep(0.5)


def enrich_file(input_path: Path, output_path: Path, max_lookup: int = 500) -> dict[str, int]:
    cache = load_cache()
    records = [json.loads(line) for line in open(input_path, encoding="utf-8") if line.strip()]

    candidates: list[str] = []
    for rec in records:
        for img in rec.get("images") or []:
            if img.get("source") == "Wikimedia Commons":
                fname = _commons_filename(img)
                if fname and fname not in cache:
                    candidates.append(fname)
                    if len(candidates) >= max_lookup:
                        break
        if len(candidates) >= max_lookup:
            break

    if candidates:
        logger.info("Fetching Wikimedia Commons metadata for %d images...", len(candidates))
        fetch_commons_batch(candidates, cache)

    enriched = 0
    with open(output_path, "w", encoding="utf-8") as out:
        for rec in records:
            updated_imgs = []
            for img in rec.get("images") or []:
                fname = _commons_filename(img)
                meta = cache.get(fname or "") if fname else None
                if meta and not meta.get("empty"):
                    updated_imgs.append(
                        {
                            "url": meta.get("url") or img.get("url"),
                            "source": meta.get("source") or img.get("source") or "Wikimedia Commons",
                            "creator": meta.get("creator") or img.get("creator"),
                            "license": meta.get("license") or img.get("license"),
                            "attributionUrl": meta.get("attributionUrl") or img.get("attributionUrl"),
                        }
                    )
                    enriched += 1
                else:
                    updated_imgs.append(img)
            rec["images"] = updated_imgs
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")

    return {"records": len(records), "images_enriched": enriched}


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich image license and photographer metadata.")
    parser.add_argument("--input", type=Path, default=OUTPUT_DIR / "deduplicated.ndjson")
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR / "enriched.ndjson")
    parser.add_argument("--limit", type=int, default=400, help="Max Wikimedia imageinfo lookups")
    args = parser.parse_args()

    stats = enrich_file(args.input, args.output, max_lookup=args.limit)
    logger.info("Image enrichment complete: %s -> %s", stats, args.output)


if __name__ == "__main__":
    main()
