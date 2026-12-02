"""Extract Indian travel POIs and settlements from a Geofabrik OpenStreetMap PBF extract.

Uses PyOsmium (osmium) as primary PBF streaming reader with Pyrosm fallback.
Never pulls bulk country data from public Overpass endpoints.

Usage:
    python extract_osm.py --region south --limit 25000
    python extract_osm.py --pbf-path ./india-latest.osm.pbf
"""

import argparse
import json
import logging
from pathlib import Path
from typing import Any

import httpx
from tqdm import tqdm

from config import (
    ATTRACTION_TOURISM,
    FOOD_AMENITY,
    GEOFABRIK_INDIA_URLS,
    LEISURE_VALUES,
    NATURAL_VALUES,
    OUTPUT_DIR,
    STAY_TOURISM,
    USER_AGENT,
    in_india_bbox,
    save_checkpoint,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("extract_osm")

SETTLEMENT_PLACES = {"city", "town", "village", "hamlet", "suburb"}
HISTORIC_KEEP = {
    "monument",
    "memorial",
    "castle",
    "fort",
    "ruins",
    "archaeological_site",
    "palace",
    "temple",
    "heritage",
    "tomb",
    "stepwell",
    "building",
}


def is_relevant_poi(tags: dict[str, str]) -> bool:
    if not (tags.get("name") or tags.get("name:en")):
        return False
    tourism = tags.get("tourism", "")
    amenity = tags.get("amenity", "")
    natural = tags.get("natural", "")
    leisure = tags.get("leisure", "")
    historic = tags.get("historic", "")
    water = tags.get("water", "")
    boundary = tags.get("boundary", "")
    if tourism in STAY_TOURISM or tourism in ATTRACTION_TOURISM:
        return True
    if amenity in FOOD_AMENITY or amenity == "place_of_worship":
        return True
    if natural in NATURAL_VALUES:
        return True
    if natural == "water" and water in {"lake", "reservoir", "lagoon"}:
        return True
    if leisure in LEISURE_VALUES:
        return True
    if historic and (historic in HISTORIC_KEEP or tags.get("wikidata") or tags.get("heritage")):
        return True
    if boundary in {"national_park", "protected_area"} and tags.get("protect_class") in {"1", "1a", "1b", "2", "4", None}:
        return True
    if tags.get("heritage") or tags.get("tourism") == "information":
        return False if tags.get("tourism") == "information" and tags.get("information") != "office" else bool(tags.get("heritage"))
    return False


def download_pbf(region: str, target_dir: Path) -> Path:
    url = GEOFABRIK_INDIA_URLS.get(region)
    if not url:
        raise ValueError(f"Unknown region '{region}'. Choose from: {', '.join(GEOFABRIK_INDIA_URLS)}")
    filename = url.rsplit("/", 1)[-1]
    dest = target_dir / filename
    existing = dest.stat().st_size if dest.exists() else 0

    headers = {"User-Agent": USER_AGENT}
    if existing > 0:
        headers["Range"] = f"bytes={existing}-"

    logger.info("Downloading %s -> %s (resume offset=%d)", url, dest, existing)
    with httpx.Client(timeout=60.0, follow_redirects=True, headers=headers) as client:
        with client.stream("GET", url) as resp:
            if resp.status_code == 416:
                logger.info("PBF file already completely downloaded: %s", dest)
                return dest
            resp.raise_for_status()
            mode = "ab" if resp.status_code == 206 else "wb"
            total = int(resp.headers.get("Content-Length") or 0) + (existing if mode == "ab" else 0)
            with open(dest, mode) as fh, tqdm(total=total or None, initial=existing if mode == "ab" else 0, unit="B", unit_scale=True, desc=filename) as bar:
                for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                    fh.write(chunk)
                    bar.update(len(chunk))
    return dest


def extract_with_osmium(pbf_path: Path, out_pois: Path, out_settlements: Path, limit: int | None = None) -> dict[str, int]:
    import osmium

    counts = {"pois": 0, "settlements": 0}
    seen_pois: set[str] = set()
    seen_settlements: set[str] = set()

    poi_fh = open(out_pois, "w", encoding="utf-8")
    settle_fh = open(out_settlements, "w", encoding="utf-8")

    class Handler(osmium.SimpleHandler):
        def _record(self, osm_type: str, osm_id: int, lat: float, lon: float, tags_obj: Any) -> None:
            if limit and counts["pois"] >= limit:
                return
            if not in_india_bbox(lat, lon):
                return
            tags = {t.k: t.v for t in tags_obj}
            place_val = tags.get("place", "")
            if place_val in SETTLEMENT_PLACES and (tags.get("name") or tags.get("name:en")):
                key = f"{osm_type}/{osm_id}"
                if key not in seen_settlements:
                    seen_settlements.add(key)
                    settle_fh.write(
                        json.dumps(
                            {
                                "osm_type": osm_type,
                                "osm_id": osm_id,
                                "lat": lat,
                                "lon": lon,
                                "tags": tags,
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                    counts["settlements"] += 1
            if is_relevant_poi(tags):
                key = f"{osm_type}/{osm_id}"
                if key not in seen_pois:
                    seen_pois.add(key)
                    poi_fh.write(
                        json.dumps(
                            {
                                "osm_type": osm_type,
                                "osm_id": osm_id,
                                "lat": lat,
                                "lon": lon,
                                "tags": tags,
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                    counts["pois"] += 1

        def node(self, n):
            if n.location.valid():
                self._record("node", n.id, n.location.lat, n.location.lon, n.tags)

        def way(self, w):
            if not w.nodes:
                return
            lats = [nd.lat for nd in w.nodes if nd.location.valid()]
            lons = [nd.lon for nd in w.nodes if nd.location.valid()]
            if not lats or not lons:
                return
            self._record("way", w.id, sum(lats) / len(lats), sum(lons) / len(lons), w.tags)

    try:
        logger.info("Parsing PBF with PyOsmium: %s", pbf_path)
        handler = Handler()
        handler.apply_file(str(pbf_path), locations=True)
    finally:
        poi_fh.close()
        settle_fh.close()

    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract India travel POIs from OSM PBF extract.")
    parser.add_argument("--region", default="south", choices=list(GEOFABRIK_INDIA_URLS.keys()), help="Geofabrik India extract region")
    parser.add_argument("--pbf-path", type=Path, default=None, help="Path to existing .osm.pbf file (skips download)")
    parser.add_argument("--limit", type=int, default=None, help="Optional max POI records to extract")
    args = parser.parse_args()

    pbf_path = args.pbf_path or download_pbf(args.region, OUTPUT_DIR)
    out_pois = OUTPUT_DIR / "osm_raw.ndjson"
    out_settlements = OUTPUT_DIR / "osm_settlements.ndjson"

    try:
        counts = extract_with_osmium(pbf_path, out_pois, out_settlements, limit=args.limit)
    except ImportError as exc:
        raise SystemExit(
            "PyOsmium (`osmium`) is required for PBF parsing. Install pipeline deps with: pip install -r data-pipeline/requirements.txt"
        ) from exc

    save_checkpoint("extract_osm", {"pbf_path": str(pbf_path), **counts})
    logger.info("OSM extraction complete: %d POIs, %d settlements -> %s", counts["pois"], counts["settlements"], out_pois)


if __name__ == "__main__":
    main()
