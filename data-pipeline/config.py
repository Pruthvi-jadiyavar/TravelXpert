"""Shared configuration, constants, and checkpoint helpers for the TravelXpert data pipeline."""

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

PIPELINE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PIPELINE_ROOT.parent
BACKEND_ROOT = PROJECT_ROOT / "backend"

load_dotenv(BACKEND_ROOT / ".env")
load_dotenv(PIPELINE_ROOT / ".env")

OUTPUT_DIR = PIPELINE_ROOT / "output"
CACHE_DIR = PIPELINE_ROOT / "cache"
CHECKPOINT_DIR = PIPELINE_ROOT / "checkpoints"

for _directory in (OUTPUT_DIR, CACHE_DIR, CHECKPOINT_DIR):
    _directory.mkdir(parents=True, exist_ok=True)

GEOFABRIK_INDIA_URLS = {
    "india": "https://download.geofabrik.de/asia/india-latest.osm.pbf",
    "north": "https://download.geofabrik.de/asia/india/northern-zone-latest.osm.pbf",
    "south": "https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf",
    "east": "https://download.geofabrik.de/asia/india/eastern-zone-latest.osm.pbf",
    "west": "https://download.geofabrik.de/asia/india/western-zone-latest.osm.pbf",
    "central": "https://download.geofabrik.de/asia/india/central-zone-latest.osm.pbf",
    "northeast": "https://download.geofabrik.de/asia/india/north-eastern-zone-latest.osm.pbf",
}

WIKIDATA_SPARQL_URL = os.getenv("WIKIDATA_SPARQL_URL", "https://query.wikidata.org/sparql")
TRAVELTYPE_API_BASE = os.getenv("TRAVELTYPE_API_BASE", "https://traveltype.app").rstrip("/")
TRAVELTYPE_API_KEY = os.getenv("TRAVELTYPE_API_KEY", "")
USER_AGENT = os.getenv(
    "HTTP_USER_AGENT",
    "TravelXpertDataPipeline/1.0 (India travel discovery; mailto:contact@travelxpert.local)",
)

INDIA_BBOX = {
    "min_lat": 6.0,
    "max_lat": 37.5,
    "min_lon": 68.0,
    "max_lon": 97.5,
}

# Target OSM tags for extraction
STAY_TOURISM = {
    "hotel",
    "guest_house",
    "hostel",
    "motel",
    "apartment",
    "camp_site",
    "resort",
    "chalet",
    "alpine_hut",
}
FOOD_AMENITY = {"restaurant", "cafe", "fast_food", "food_court"}
ATTRACTION_TOURISM = {
    "attraction",
    "museum",
    "viewpoint",
    "gallery",
    "artwork",
    "zoo",
    "aquarium",
    "theme_park",
    "picnic_site",
}
NATURAL_VALUES = {"peak", "waterfall", "beach", "cave_entrance", "spring", "hot_spring"}
LEISURE_VALUES = {"nature_reserve", "park", "garden"}


def in_india_bbox(lat: float, lon: float) -> bool:
    return (
        INDIA_BBOX["min_lat"] <= lat <= INDIA_BBOX["max_lat"]
        and INDIA_BBOX["min_lon"] <= lon <= INDIA_BBOX["max_lon"]
    )


def load_checkpoint(name: str) -> dict[str, Any]:
    path = CHECKPOINT_DIR / f"{name}.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_checkpoint(name: str, state: dict[str, Any]) -> None:
    path = CHECKPOINT_DIR / f"{name}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(path)
