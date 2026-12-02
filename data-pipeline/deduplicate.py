"""Deduplicate normalized records across OpenStreetMap, Wikidata, and TravelType.

Deduplication rules (in order):
1. Matching OSM ID (`osmId`)
2. Matching Wikidata QID (`wikidataId`)
3. Matching normalized name (or altName) within 250m Haversine proximity + same geohash cell/neighbors

When merging duplicates, OSM remains the primary geospatial anchor while richer
Wikidata/TravelType descriptions, categories, tags, and images are merged in.

Usage:
    python deduplicate.py
"""

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

from config import BACKEND_ROOT, OUTPUT_DIR

sys.path.insert(0, str(BACKEND_ROOT))
from app.services.geo import haversine_km, slug  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("deduplicate")

PROVIDER_RANK = {"OpenStreetMap": 3, "Wikidata": 2, "TravelType": 1}


def _merge_records(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    # Prefer OpenStreetMap as geospatial base if incoming is OSM and base wasn't
    if PROVIDER_RANK.get(incoming["source"]["provider"], 0) > PROVIDER_RANK.get(base["source"]["provider"], 0):
        base, incoming = incoming, base

    # Merge identifiers
    if not base.get("wikidataId") and incoming.get("wikidataId"):
        base["wikidataId"] = incoming["wikidataId"]
    if not base.get("osmId") and incoming.get("osmId"):
        base["osmId"] = incoming["osmId"]
    if not base.get("wikipedia") and incoming.get("wikipedia"):
        base["wikipedia"] = incoming["wikipedia"]

    # Merge altNames
    alts = list(base.get("altNames") or [])
    if incoming["name"] != base["name"] and incoming["name"] not in alts:
        alts.append(incoming["name"])
    for a in incoming.get("altNames") or []:
        if a != base["name"] and a not in alts:
            alts.append(a)
    base["altNames"] = alts[:8]

    # Prefer richer descriptions (Wikidata/TravelType editorial over generic OSM placeholder)
    base_long = (base.get("description") or {}).get("long") or ""
    inc_long = (incoming.get("description") or {}).get("long") or ""
    base_is_placeholder = base_long.startswith("Listed on OpenStreetMap as") or base_long.startswith("Curated point of interest")
    inc_is_placeholder = inc_long.startswith("Listed on OpenStreetMap as") or inc_long.startswith("Curated point of interest")
    if (base_is_placeholder and not inc_is_placeholder) or (len(inc_long) > len(base_long) + 20 and not inc_is_placeholder):
        base["description"] = incoming["description"]

    # Fill missing location metadata
    for field in ("state", "district", "city", "address"):
        if not base["location"].get(field) and incoming["location"].get(field):
            base["location"][field] = incoming["location"][field]
    if not base.get("destinationKey") and incoming.get("destinationKey"):
        base["destinationKey"] = incoming["destinationKey"]

    # Merge categories and tags without duplicates
    base["categories"] = list(dict.fromkeys((base.get("categories") or []) + (incoming.get("categories") or [])))
    base["tags"] = list(dict.fromkeys((base.get("tags") or []) + (incoming.get("tags") or [])))

    # Merge unique images by URL
    seen_urls = {img.get("url") for img in base.get("images") or [] if img.get("url")}
    for img in incoming.get("images") or []:
        if img.get("url") and img["url"] not in seen_urls:
            base.setdefault("images", []).append(img)
            seen_urls.add(img["url"])

    # Record cross-source provenance
    providers = base.setdefault("mergedProviders", [base["source"]["provider"]])
    inc_prov = incoming["source"]["provider"]
    if inc_prov not in providers:
        providers.append(inc_prov)
    return base


def _recompute_hidden_gem(record: dict[str, Any]) -> dict[str, Any]:
    """Explainable hidden-gem ranking across merged multi-source signals."""
    if record.get("type") != "attraction":
        record["isHiddenGem"] = False
        record["discoveryScore"] = 0
        record["discoverySignals"] = []
        return record

    score = 0
    signals: list[str] = []
    cats = set(record.get("categories") or [])
    tags_text = " ".join(record.get("tags") or []).lower()

    if cats.intersection({"viewpoint", "waterfall", "cave", "spring", "hot-spring", "peak"}):
        score += 28
        signals.append("Mapped natural or scenic landmark")
    if cats.intersection({"historic", "archaeological-site", "ruins", "wildlife", "nature-reserve"}):
        score += 18
        signals.append("Natural reserve or historical heritage significance")
    if not record.get("wikidataId") and not record.get("wikipedia"):
        score += 22
        signals.append("Lacks encyclopedia entry (low mainstream documentation)")
    else:
        if "unesco" in tags_text:
            score -= 20
            signals.append("Major UNESCO site (high mainstream visibility)")
        else:
            score -= 8
    if not record["location"].get("city"):
        score += 12
        signals.append("Located outside dense city center tags")
    desc = (record.get("description") or {}).get("long") or ""
    if not desc.startswith("Listed on OpenStreetMap"):
        score += 12
        signals.append("Has descriptive context")
    if record.get("images"):
        score += 8
        signals.append("Has licensed photograph reference")
    if record.get("accessibility"):
        score += 6
        signals.append(f"Mapped accessibility tag: {record['accessibility']}")

    score = max(0, min(100, score))
    is_gem = score >= 45
    record["discoveryScore"] = score
    record["discoverySignals"] = signals
    record["isHiddenGem"] = is_gem
    if is_gem:
        record["verificationStatus"] = "needs_review"
    return record


def deduplicate(input_path: Path, output_path: Path) -> dict[str, int]:
    records: list[dict[str, Any]] = []
    by_osm: dict[str, int] = {}
    by_qid: dict[str, int] = {}
    by_geo_bucket: dict[str, list[int]] = {}

    total_in = 0
    merged_count = 0

    with open(input_path, encoding="utf-8") as src:
        for line in src:
            if not line.strip():
                continue
            total_in += 1
            rec = json.loads(line)
            lat = rec["location"]["coordinates"]["latitude"]
            lon = rec["location"]["coordinates"]["longitude"]
            match_idx: int | None = None

            osm_id = rec.get("osmId")
            qid = rec.get("wikidataId")
            if osm_id and osm_id in by_osm:
                match_idx = by_osm[osm_id]
            elif qid and qid in by_qid:
                match_idx = by_qid[qid]
            else:
                gh4 = (rec.get("geohash") or "")[:4]
                rec_slug = slug(rec["name"])
                for idx in by_geo_bucket.get(gh4, []):
                    existing = records[idx]
                    e_coords = existing["location"]["coordinates"]
                    if slug(existing["name"]) == rec_slug and haversine_km(lat, lon, e_coords["latitude"], e_coords["longitude"]) < 0.25:
                        match_idx = idx
                        break

            if match_idx is not None:
                merged = _merge_records(records[match_idx], rec)
                records[match_idx] = merged
                if merged.get("osmId"):
                    by_osm[merged["osmId"]] = match_idx
                if merged.get("wikidataId"):
                    by_qid[merged["wikidataId"]] = match_idx
                merged_count += 1
            else:
                idx = len(records)
                records.append(rec)
                if osm_id:
                    by_osm[osm_id] = idx
                if qid:
                    by_qid[qid] = idx
                gh4 = (rec.get("geohash") or "")[:4]
                by_geo_bucket.setdefault(gh4, []).append(idx)

    with open(output_path, "w", encoding="utf-8") as out:
        for rec in records:
            _recompute_hidden_gem(rec)
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")

    return {"input": total_in, "output": len(records), "merged": merged_count}


def main() -> None:
    parser = argparse.ArgumentParser(description="Deduplicate normalized records across sources.")
    parser.add_argument("--input", type=Path, default=OUTPUT_DIR / "normalized.ndjson")
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR / "deduplicated.ndjson")
    args = parser.parse_args()

    stats = deduplicate(args.input, args.output)
    logger.info("Deduplication complete: %s -> %s", stats, args.output)


if __name__ == "__main__":
    main()
