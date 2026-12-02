# TravelXpert India Data Ingestion Pipeline

This pipeline builds and synchronizes TravelXpert's India-wide geospatial travel catalog from:

1. **OpenStreetMap** (Primary geographical database via Geofabrik India/regional `.osm.pbf` extracts, ODbL-1.0)
2. **Wikidata** (Historical descriptions, UNESCO status, Wikipedia links, Commons images via SPARQL, CC0-1.0)
3. **TravelType Open Data** (Curated POI tags, categories, descriptions, cross-IDs via `https://traveltype.app/api/public`, CC-BY 4.0)
4. **Wikimedia Commons** (Verified photographer/creator & license attribution via MediaWiki `imageinfo` API)

## Setup

```bash
cd data-pipeline
pip install -r requirements.txt
```

> Note: On Windows, `osmium` installs prebuilt wheels for Python 3.10–3.13. Place your Firebase Admin private key at `backend/serviceAccountKey.json` (never commit it to git).

## Run Stages Individually

```bash
# 1. Extract POIs from Geofabrik PBF (example: southern India extract, capped at 25,000 POIs for testing)
python extract_osm.py --region south --limit 25000

# 2. Enrich OSM Wikidata QIDs + bulk-discover Indian UNESCO/heritage/nature sites
python fetch_wikidata.py --discover-india --limit 400

# 3. Fetch Indian cities & POIs from TravelType Open Data (respects 60 req/min limit)
python fetch_traveltype.py --max-cities 40 --poi-limit 50

# 4. Normalize all sources to unified TravelXpert schema
python normalize.py

# 5. Deduplicate across OSM IDs, Wikidata QIDs, and geographic proximity
python deduplicate.py

# 6. Enrich Wikimedia Commons creator & license metadata
python enrich_images.py --limit 300

# 7. Import to Firestore and/or local SQLite catalog
python import_firestore.py --to-sqlite --to-firestore
```

## Or Run End-to-End

```bash
python run_pipeline.py --region south --osm-limit 20000 --discover-wikidata --traveltype-cities 25 --to-sqlite --to-firestore
```

## Idempotency & Cost Safety

- All documents use deterministic IDs (`osm_node_<id>`, `wd_<qid>`, `tt_<uuid>`) and `merge=True` upserts.
- `import_firestore.py` checkpoints every batch so interrupted runs resume cleanly with `--to-firestore`.
- Use `--osm-limit` or regional Geofabrik extracts (`north`, `south`, `east`, `west`, `central`, `northeast`) before importing full-country `india-latest.osm.pbf` so you stay within your Firestore quota/budget.
