"""Orchestrate the TravelXpert India data ingestion pipeline end-to-end.

Example runs:
    # Run Wikidata + TravelType enrichment -> normalize -> dedupe -> images -> SQLite + Firestore
    python run_pipeline.py --skip-osm --discover-wikidata --traveltype-cities 25 --to-sqlite --to-firestore

    # Run full OSM PBF region + Wikidata + TravelType
    python run_pipeline.py --region south --osm-limit 20000 --discover-wikidata --to-sqlite --to-firestore
"""

import argparse
import subprocess
import sys
from pathlib import Path

from config import PIPELINE_ROOT


def _run(script: str, args: list[str]) -> None:
    cmd = [sys.executable, str(PIPELINE_ROOT / script), *args]
    print(f"\n>>> Running: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run TravelXpert India data ingestion pipeline.")
    parser.add_argument("--skip-osm", action="store_true", help="Skip Geofabrik OSM PBF extraction step")
    parser.add_argument("--region", default="south", help="Geofabrik India extract region")
    parser.add_argument("--pbf-path", type=Path, default=None, help="Existing local .osm.pbf path")
    parser.add_argument("--osm-limit", type=int, default=20000, help="Max OSM POIs to extract")
    parser.add_argument("--discover-wikidata", action="store_true", help="Run bulk India SPARQL query in addition to OSM QIDs")
    parser.add_argument("--traveltype-cities", type=int, default=25, help="Max TravelType India cities to fetch (0 to skip)")
    parser.add_argument("--image-limit", type=int, default=300, help="Max Wikimedia imageinfo metadata lookups")
    parser.add_argument("--to-sqlite", action="store_true", help="Load final catalog into backend/data/catalog.sqlite")
    parser.add_argument("--to-firestore", action="store_true", help="Upload final catalog to Firebase Firestore")
    args = parser.parse_args()

    if not args.skip_osm:
        osm_args = ["--region", args.region]
        if args.pbf_path:
            osm_args += ["--pbf-path", str(args.pbf_path)]
        if args.osm_limit:
            osm_args += ["--limit", str(args.osm_limit)]
        _run("extract_osm.py", osm_args)

    wd_args = []
    if args.discover_wikidata:
        wd_args.append("--discover-india")
    _run("fetch_wikidata.py", wd_args)

    if args.traveltype_cities > 0:
        _run("fetch_traveltype.py", ["--max-cities", str(args.traveltype_cities)])

    _run("normalize.py", [])
    _run("deduplicate.py", [])
    _run("enrich_images.py", ["--limit", str(args.image_limit)])

    imp_args = []
    if args.to_sqlite:
        imp_args.append("--to-sqlite")
    if args.to_firestore:
        imp_args.append("--to-firestore")
    _run("import_firestore.py", imp_args)


if __name__ == "__main__":
    main()
