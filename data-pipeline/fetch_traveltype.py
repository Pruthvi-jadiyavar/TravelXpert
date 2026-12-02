"""Fetch Indian cities and POIs from the TravelType Open Data API (CC-BY 4.0).

API docs: https://traveltype.app/en/developers
Open data: https://traveltype.app/en/data
Rate limit: 60 req/min per IP — this script throttles below 45 req/min and checkpoints per city.

Usage:
    python fetch_traveltype.py --max-cities 30 --poi-limit 50
"""

import argparse
import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx

from config import (
    OUTPUT_DIR,
    TRAVELTYPE_API_BASE,
    TRAVELTYPE_API_KEY,
    USER_AGENT,
    in_india_bbox,
    load_checkpoint,
    save_checkpoint,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("fetch_traveltype")


class RateLimitedClient:
    def __init__(self, min_interval_sec: float = 1.4) -> None:
        self.min_interval = min_interval_sec
        self._last = 0.0
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if TRAVELTYPE_API_KEY:
            headers["Authorization"] = f"Bearer {TRAVELTYPE_API_KEY}"
        self.client = httpx.Client(timeout=20.0, headers=headers)

    def get_json(self, path: str, params: dict[str, Any] | None = None, retries: int = 4) -> dict[str, Any] | None:
        url = f"{TRAVELTYPE_API_BASE}{path}"
        for attempt in range(retries):
            elapsed = time.monotonic() - self._last
            if elapsed < self.min_interval:
                time.sleep(self.min_interval - elapsed)
            self._last = time.monotonic()
            try:
                resp = self.client.get(url, params=params)
                if resp.status_code == 429:
                    wait = 5.0 * (attempt + 1)
                    logger.warning("TravelType 429 rate limit on %s; sleeping %.1fs", path, wait)
                    time.sleep(wait)
                    continue
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()
                return resp.json()
            except httpx.HTTPError as exc:
                wait = 2.0 * (2**attempt)
                logger.warning("TravelType HTTP error on %s: %s (retry in %.1fs)", path, exc, wait)
                time.sleep(wait)
        return None

    def close(self) -> None:
        self.client.close()


def fetch_india_cities(client: RateLimitedClient, max_cities: int | None = None) -> list[dict[str, Any]]:
    cities: list[dict[str, Any]] = []
    offset = 0
    limit = 100
    while True:
        payload = client.get_json("/api/public/cities", params={"country": "IN", "limit": limit, "offset": offset})
        if not payload:
            break
        batch = payload.get("cities") or []
        if not batch:
            break
        cities.extend(batch)
        if max_cities and len(cities) >= max_cities:
            cities = cities[:max_cities]
            break
        total = payload.get("total") or 0
        offset += len(batch)
        if offset >= total or len(batch) < limit:
            break
    return cities


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch Indian POI catalog from TravelType Open Data API.")
    parser.add_argument("--max-cities", type=int, default=40, help="Max Indian cities to query (ordered by POI count)")
    parser.add_argument("--poi-limit", type=int, default=50, help="POIs per city (API max 50)")
    parser.add_argument("--reset", action="store_true", help="Ignore prior checkpoint and restart")
    args = parser.parse_args()

    out_path = OUTPUT_DIR / "traveltype_raw.ndjson"
    cities_path = OUTPUT_DIR / "traveltype_cities.json"
    ckpt = {} if args.reset else load_checkpoint("fetch_traveltype")
    done_slugs = set(ckpt.get("done_slugs") or [])
    seen_ids = set(ckpt.get("seen_ids") or [])

    client = RateLimitedClient()
    try:
        cities = fetch_india_cities(client, max_cities=args.max_cities)
        cities_path.write_text(json.dumps(cities, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.info("Found %d TravelType cities in India (processing up to %s)", len(cities), args.max_cities)

        mode = "w" if args.reset or not out_path.exists() else "a"
        written = 0
        with open(out_path, mode, encoding="utf-8") as fh:
            for city in cities:
                cslug = city.get("slug")
                if not cslug or cslug in done_slugs:
                    continue
                payload = client.get_json(
                    "/api/public/pois/search",
                    params={"city": cslug, "limit": min(args.poi_limit, 50), "lang": "en"},
                )
                pois = (payload or {}).get("pois") or []
                for poi in pois:
                    if (poi.get("country_iso2") or "").upper() != "IN":
                        continue
                    lat, lng = poi.get("lat"), poi.get("lng")
                    if lat is None or lng is None or not in_india_bbox(float(lat), float(lng)):
                        continue
                    pid = str(poi.get("id") or "")
                    if not pid or pid in seen_ids:
                        continue
                    seen_ids.add(pid)
                    poi["city_name"] = city.get("name")
                    fh.write(json.dumps(poi, ensure_ascii=False) + "\n")
                    written += 1

                done_slugs.add(cslug)
                save_checkpoint(
                    "fetch_traveltype",
                    {"done_slugs": sorted(done_slugs), "seen_ids": sorted(seen_ids)},
                )
        logger.info("TravelType fetch complete: %d new India POIs written to %s", written, out_path)
    finally:
        client.close()


if __name__ == "__main__":
    main()
