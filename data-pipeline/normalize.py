"""Normalize raw OSM, Wikidata, and TravelType records into the unified TravelXpert schema.

Usage:
    python normalize.py
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import BACKEND_ROOT, OUTPUT_DIR, in_india_bbox

sys.path.insert(0, str(BACKEND_ROOT))
from app.services.geo import geohash, slug  # noqa: E402
from app.services.osm_normalize import classify, commons_file_url, hidden_gem  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("normalize")


def normalize_osm_row(row: dict[str, Any]) -> dict[str, Any] | None:
    tags = row.get("tags") or {}
    name = tags.get("name") or tags.get("name:en")
    lat, lon = row.get("lat"), row.get("lon")
    if not name or lat is None or lon is None:
        return None
    lat, lon = float(lat), float(lon)
    if not in_india_bbox(lat, lon):
        return None

    osm_type = row.get("osm_type") or "node"
    osm_id = row.get("osm_id")
    kind, categories = classify(tags)
    is_gem, score, signals = hidden_gem(tags, kind, categories)

    images = []
    if tags.get("wikimedia_commons"):
        img = commons_file_url(tags["wikimedia_commons"])
        if img:
            images.append(img)

    desc = tags.get("description") or tags.get("description:en") or ""
    if not desc:
        label = categories[0].replace("-", " ")
        city_hint = tags.get("addr:city") or tags.get("addr:district") or ""
        desc = f"Listed on OpenStreetMap as a {label}" + (f" in {city_hint}." if city_hint else ".")

    addr_parts = [tags.get(k) for k in ("addr:housenumber", "addr:street", "addr:suburb", "addr:city")]
    address = ", ".join(p for p in addr_parts if p)
    state = tags.get("addr:state") or ""
    district = tags.get("addr:district") or ""
    city = tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:village") or ""

    now = datetime.now(timezone.utc).isoformat()
    opening = tags.get("opening_hours")
    cuisine = tags.get("cuisine")

    return {
        "id": f"osm_{osm_type}_{osm_id}",
        "name": name,
        "nameLower": name.lower(),
        "altNames": [tags[k] for k in ("name:en", "alt_name", "old_name") if tags.get(k) and tags.get(k) != name],
        "type": kind,
        "categories": categories,
        "description": {"short": desc[:280], "long": desc, "source": "OpenStreetMap"},
        "location": {
            "state": state,
            "district": district,
            "city": city,
            "address": address,
            "coordinates": {"latitude": lat, "longitude": lon},
        },
        "images": images,
        "pricing": {
            "amount": None,
            "currency": "INR",
            "unit": "per night" if kind == "stay" else "per person" if kind == "food" else "entry",
            "source": None,
            "isEstimate": False,
            "lastUpdated": None,
        },
        "rating": None,
        "ratingCount": None,
        "hotelStars": tags.get("stars"),
        "openingHours": (
            {"text": opening, "source": "OpenStreetMap", "verificationStatus": "community_mapped"}
            if opening
            else None
        ),
        "amenities": [i.replace("_", " ") for i in (tags.get("tourism") or "").split(";") if i] if kind == "stay" else [],
        "cuisine": cuisine.replace(";", ", ") if cuisine else None,
        "website": tags.get("website") or tags.get("contact:website"),
        "phone": tags.get("phone") or tags.get("contact:phone"),
        "accessibility": tags.get("wheelchair"),
        "tags": [f"{k}={v}" for k, v in tags.items() if k in {"tourism", "historic", "natural", "amenity", "leisure", "cuisine", "heritage"}],
        "isHiddenGem": is_gem,
        "discoveryScore": score,
        "discoverySignals": signals,
        "source": {
            "provider": "OpenStreetMap",
            "sourceId": f"{osm_type}/{osm_id}",
            "license": "ODbL-1.0",
            "attribution": "© OpenStreetMap contributors",
        },
        "osmId": f"{osm_type}/{osm_id}",
        "wikidataId": tags.get("wikidata"),
        "wikipedia": tags.get("wikipedia"),
        "destinationKey": f"city-{slug(city)}" if city else None,
        "lastSyncedAt": now,
        "verificationStatus": "needs_review" if is_gem else "community_mapped",
        "geohash": geohash(lat, lon),
    }


def normalize_wikidata_row(row: dict[str, Any]) -> dict[str, Any] | None:
    qid = row.get("wikidataId")
    name = row.get("name")
    lat, lon = row.get("latitude"), row.get("longitude")
    if not qid or not name or lat is None or lon is None:
        return None
    lat, lon = float(lat), float(lon)
    if not in_india_bbox(lat, lon):
        return None

    cats = list(row.get("categories") or ["attraction"])
    if row.get("unesco") and "historic" not in cats:
        cats.append("historic")
    desc = row.get("description") or f"{name} (Wikidata {qid})."
    images = []
    for fname in row.get("images") or []:
        img = commons_file_url(fname)
        if img:
            images.append(img)

    now = datetime.now(timezone.utc).isoformat()
    tags = ["wikidata"]
    if row.get("unesco"):
        tags.append("unesco")
    return {
        "id": f"wd_{qid}",
        "name": name,
        "nameLower": name.lower(),
        "altNames": row.get("altNames") or [],
        "type": "attraction",
        "categories": cats,
        "description": {"short": desc[:280], "long": desc, "source": "Wikidata"},
        "location": {
            "state": row.get("state") or "",
            "district": "",
            "city": "",
            "address": "",
            "coordinates": {"latitude": lat, "longitude": lon},
        },
        "images": images,
        "pricing": {"amount": None, "currency": "INR", "unit": "entry", "source": None, "isEstimate": False, "lastUpdated": None},
        "rating": None,
        "ratingCount": None,
        "openingHours": None,
        "amenities": [],
        "cuisine": None,
        "website": row.get("wikipediaUrl"),
        "phone": None,
        "accessibility": None,
        "tags": tags,
        "isHiddenGem": False,
        "discoveryScore": 0,
        "discoverySignals": [],
        "source": {
            "provider": "Wikidata",
            "sourceId": qid,
            "license": "CC0-1.0",
            "attribution": "Wikidata contributors",
        },
        "osmId": None,
        "wikidataId": qid,
        "wikipedia": row.get("wikipediaUrl"),
        "destinationKey": None,
        "lastSyncedAt": now,
        "verificationStatus": "verified_encyclopedia",
        "geohash": geohash(lat, lon),
    }


def normalize_traveltype_row(row: dict[str, Any]) -> dict[str, Any] | None:
    name = row.get("name")
    lat, lon = row.get("lat"), row.get("lng")
    if not name or lat is None or lon is None:
        return None
    lat, lon = float(lat), float(lon)
    if not in_india_bbox(lat, lon):
        return None

    cats = [c.get("slug") for c in (row.get("categories") or []) if isinstance(c, dict) and c.get("slug")]
    if not cats:
        cats = ["attraction"]
    desc = row.get("description") or f"Curated point of interest in {row.get('city_name') or row.get('city_slug') or 'India'} via TravelType."
    images = []
    if row.get("image_url"):
        images.append(
            {
                "url": row["image_url"],
                "source": row.get("image_source") or "TravelType",
                "creator": None,
                "license": "See image_source / CC-BY-4.0 metadata",
                "attributionUrl": row.get("url") or "https://traveltype.app/en/data",
            }
        )
    now = datetime.now(timezone.utc).isoformat()
    city = row.get("city_name") or (row.get("city_slug") or "").replace("-", " ").title()
    return {
        "id": f"tt_{row.get('id') or slug(name)}",
        "name": name,
        "nameLower": name.lower(),
        "altNames": [],
        "type": "attraction",
        "categories": cats,
        "description": {"short": desc[:280], "long": desc, "source": "TravelType"},
        "location": {
            "state": "",
            "district": "",
            "city": city,
            "address": city,
            "coordinates": {"latitude": lat, "longitude": lon},
        },
        "images": images,
        "pricing": {"amount": None, "currency": "INR", "unit": "entry", "source": None, "isEstimate": False, "lastUpdated": None},
        "rating": None,
        "ratingCount": None,
        "openingHours": None,
        "amenities": [],
        "cuisine": None,
        "website": row.get("url"),
        "phone": None,
        "accessibility": None,
        "tags": list(row.get("tags") or []),
        "isHiddenGem": False,
        "discoveryScore": 0,
        "discoverySignals": [],
        "source": {
            "provider": "TravelType",
            "sourceId": str(row.get("id") or row.get("slug") or ""),
            "license": "CC-BY-4.0",
            "attribution": "TravelType Points of Interest (CC-BY 4.0)",
        },
        "osmId": str(row["osm_id"]) if row.get("osm_id") else None,
        "wikidataId": row.get("wikidata_qid"),
        "wikipedia": None,
        "destinationKey": f"city-{row.get('city_slug')}" if row.get("city_slug") else None,
        "lastSyncedAt": now,
        "verificationStatus": "community_curated",
        "geohash": geohash(lat, lon),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Normalize raw OSM, Wikidata, and TravelType datasets.")
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR / "normalized.ndjson")
    args = parser.parse_args()

    total = 0
    with open(args.output, "w", encoding="utf-8") as out:
        for path, fn in [
            (OUTPUT_DIR / "osm_raw.ndjson", normalize_osm_row),
            (OUTPUT_DIR / "wikidata_raw.ndjson", normalize_wikidata_row),
            (OUTPUT_DIR / "traveltype_raw.ndjson", normalize_traveltype_row),
        ]:
            if not path.exists():
                continue
            count = 0
            with open(path, encoding="utf-8") as src:
                for line in src:
                    if not line.strip():
                        continue
                    record = fn(json.loads(line))
                    if record:
                        out.write(json.dumps(record, ensure_ascii=False) + "\n")
                        count += 1
                        total += 1
            logger.info("Normalized %d records from %s", count, path.name)

    logger.info("Total normalized records written: %d -> %s", total, args.output)


if __name__ == "__main__":
    main()
