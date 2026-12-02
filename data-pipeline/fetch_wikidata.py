"""Bulk-fetch and cache place enrichment records from Wikidata SPARQL.

Supports:
1. Enriching explicit Wikidata QIDs discovered in OSM / TravelType.
2. Bulk-discovering Indian tourist attractions, UNESCO heritage sites,
   national parks, waterfalls, temples, forts, and museums in India (wd:Q668).

Usage:
    python fetch_wikidata.py --from-osm output/osm_raw.ndjson --discover-india
"""

import argparse
import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx

from config import (
    CACHE_DIR,
    OUTPUT_DIR,
    USER_AGENT,
    WIKIDATA_SPARQL_URL,
    in_india_bbox,
    load_checkpoint,
    save_checkpoint,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("fetch_wikidata")

CACHE_FILE = CACHE_DIR / "wikidata_cache.json"

INDIA_BULK_CLASSES = [
    ("Q9259", "unesco"),          # UNESCO World Heritage Site
    ("Q570116", "attraction"),    # Tourist attraction
    ("Q46169", "national-park"),  # National park
    ("Q34038", "waterfall"),      # Waterfall
    ("Q33506", "museum"),         # Museum
    ("Q23413", "historic"),       # Castle / Fort
    ("Q44539", "religious"),      # Temple
]


def load_cache() -> dict[str, dict[str, Any]]:
    if not CACHE_FILE.exists():
        return {}
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_cache(cache: dict[str, dict[str, Any]]) -> None:
    tmp = CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CACHE_FILE)


def sparql_query(query: str, retries: int = 4) -> list[dict[str, Any]]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/sparql-results+json",
    }
    for attempt in range(retries):
        try:
            with httpx.Client(timeout=45.0, headers=headers) as client:
                resp = client.get(WIKIDATA_SPARQL_URL, params={"query": query, "format": "json"})
                if resp.status_code in {429, 502, 503, 504}:
                    wait = 2.0 * (2**attempt)
                    logger.warning("Wikidata returned %s; retrying in %.1fs", resp.status_code, wait)
                    time.sleep(wait)
                    continue
                resp.raise_for_status()
                return resp.json().get("results", {}).get("bindings", [])
        except httpx.HTTPError as exc:
            wait = 2.0 * (2**attempt)
            logger.warning("Wikidata SPARQL error (%s); retrying in %.1fs", exc, wait)
            time.sleep(wait)
    return []


def _parse_wkt_point(wkt: str) -> tuple[float, float] | None:
    if not wkt or "Point(" not in wkt:
        return None
    try:
        coords = wkt.split("Point(", 1)[1].rstrip(")").split()
        lon, lat = float(coords[0]), float(coords[1])
        return lat, lon
    except Exception:
        return None


def fetch_by_qids(qids: list[str], cache: dict[str, dict[str, Any]], batch_size: int = 80) -> dict[str, dict[str, Any]]:
    missing = [q for q in dict.fromkeys(qids) if q and q.startswith("Q") and q[1:].isdigit() and q not in cache]
    logger.info("Wikidata QIDs to fetch: %d (cached: %d)", len(missing), len(qids) - len(missing))

    for i in range(0, len(missing), batch_size):
        batch = missing[i : i + batch_size]
        values = " ".join(f"wd:{q}" for q in batch)
        query = f"""
SELECT ?item ?label ?altLabel ?desc ?image ?coord ?unesco ?wiki WHERE {{
  VALUES ?item {{ {values} }}
  OPTIONAL {{ ?item rdfs:label ?label FILTER (LANG(?label) = "en") }}
  OPTIONAL {{ ?item skos:altLabel ?altLabel FILTER (LANG(?altLabel) = "en") }}
  OPTIONAL {{ ?item schema:description ?desc FILTER (LANG(?desc) = "en") }}
  OPTIONAL {{ ?item wdt:P18 ?image }}
  OPTIONAL {{ ?item wdt:P625 ?coord }}
  OPTIONAL {{ ?item wdt:P1435 ?unesco }}
  OPTIONAL {{
    ?wiki schema:about ?item ;
          schema:isPartOf <https://en.wikipedia.org/> .
  }}
}}
"""
        rows = sparql_query(query)
        for row in rows:
            qid = row.get("item", {}).get("value", "").rsplit("/", 1)[-1]
            if not qid:
                continue
            entry = cache.setdefault(
                qid,
                {"wikidataId": qid, "altNames": [], "images": [], "categories": [], "unesco": False},
            )
            if row.get("label"):
                entry["name"] = row["label"]["value"]
            if row.get("altLabel"):
                alt = row["altLabel"]["value"]
                if alt not in entry["altNames"]:
                    entry["altNames"].append(alt)
            if row.get("desc"):
                entry["description"] = row["desc"]["value"]
            if row.get("image"):
                file_name = row["image"]["value"].rsplit("/", 1)[-1]
                if file_name and file_name not in entry["images"]:
                    entry["images"].append(file_name)
            if row.get("coord") and "latitude" not in entry:
                parsed = _parse_wkt_point(row["coord"]["value"])
                if parsed:
                    entry["latitude"], entry["longitude"] = parsed
            if row.get("unesco"):
                entry["unesco"] = True
            if row.get("wiki"):
                entry["wikipediaUrl"] = row["wiki"]["value"]

        for q in batch:
            cache.setdefault(q, {"wikidataId": q, "empty": True})
        save_cache(cache)
        time.sleep(1.1)
    return cache


def discover_india_places(cache: dict[str, dict[str, Any]], per_class_limit: int = 500) -> list[dict[str, Any]]:
    discovered: dict[str, dict[str, Any]] = {}
    ckpt = load_checkpoint("fetch_wikidata")
    done_classes = set(ckpt.get("done_classes") or [])

    for qclass, cat in INDIA_BULK_CLASSES:
        if qclass in done_classes:
            logger.info("Skipping already-fetched Wikidata class %s (%s)", qclass, cat)
            continue
        query = f"""
SELECT ?item ?itemLabel ?desc ?coord ?image ?unesco ?wiki ?stateLabel WHERE {{
  ?item wdt:P31/wdt:P279? wd:{qclass} ;
        wdt:P17 wd:Q668 ;
        wdt:P625 ?coord .
  OPTIONAL {{ ?item schema:description ?desc FILTER (LANG(?desc) = "en") }}
  OPTIONAL {{ ?item wdt:P18 ?image }}
  OPTIONAL {{ ?item wdt:P1435 ?unesco }}
  OPTIONAL {{ ?item wdt:P131 ?state }}
  OPTIONAL {{
    ?wiki schema:about ?item ;
          schema:isPartOf <https://en.wikipedia.org/> .
  }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}
LIMIT {per_class_limit}
"""
        logger.info("Querying Wikidata India class %s (%s)...", qclass, cat)
        rows = sparql_query(query)
        for row in rows:
            qid = row.get("item", {}).get("value", "").rsplit("/", 1)[-1]
            if not qid:
                continue
            parsed = _parse_wkt_point(row.get("coord", {}).get("value", ""))
            if not parsed or not in_india_bbox(*parsed):
                continue
            name = (row.get("itemLabel") or {}).get("value") or ""
            if not name or name == qid:
                continue
            entry = discovered.setdefault(
                qid,
                {
                    "wikidataId": qid,
                    "name": name,
                    "altNames": [],
                    "description": (row.get("desc") or {}).get("value") or "",
                    "latitude": parsed[0],
                    "longitude": parsed[1],
                    "state": (row.get("stateLabel") or {}).get("value") or "",
                    "images": [],
                    "categories": [],
                    "unesco": bool(row.get("unesco")),
                    "wikipediaUrl": (row.get("wiki") or {}).get("value"),
                },
            )
            if cat not in entry["categories"]:
                entry["categories"].append(cat)
            if row.get("image"):
                file_name = row["image"]["value"].rsplit("/", 1)[-1]
                if file_name and file_name not in entry["images"]:
                    entry["images"].append(file_name)
            cache[qid] = entry

        done_classes.add(qclass)
        save_cache(cache)
        save_checkpoint("fetch_wikidata", {"done_classes": sorted(done_classes)})
        time.sleep(1.5)

    return [v for v in cache.values() if not v.get("empty") and v.get("latitude") is not None]


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch Wikidata enrichment and Indian heritage POIs.")
    parser.add_argument("--from-osm", type=Path, default=OUTPUT_DIR / "osm_raw.ndjson")
    parser.add_argument("--discover-india", action="store_true", help="Also run bulk Indian heritage/attraction SPARQL discovery")
    parser.add_argument("--limit", type=int, default=400, help="Per-class SPARQL limit for --discover-india")
    args = parser.parse_args()

    cache = load_cache()
    if args.from_osm.exists():
        qids: list[str] = []
        with open(args.from_osm, encoding="utf-8") as fh:
            for line in fh:
                row = json.loads(line)
                qid = (row.get("tags") or {}).get("wikidata")
                if qid:
                    qids.append(qid)
        fetch_by_qids(qids, cache)

    if args.discover_india:
        discover_india_places(cache, per_class_limit=args.limit)

    out_path = OUTPUT_DIR / "wikidata_raw.ndjson"
    count = 0
    with open(out_path, "w", encoding="utf-8") as fh:
        for entry in cache.values():
            if entry.get("empty"):
                continue
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            count += 1
    logger.info("Wikidata export complete: %d records -> %s", count, out_path)


if __name__ == "__main__":
    main()
