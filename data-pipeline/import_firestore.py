"""Import deduplicated & enriched TravelXpert records into Firestore (and optionally SQLite).

Features:
- Deterministic document IDs (idempotent re-runs never duplicate records)
- Batch writes (<= 350 ops per Firestore batch) with exponential retry
- Checkpoint/resume support for large imports
- Updates `places`, `destinations`, `states`, `images`, `data_sources`, `import_jobs`
- Optional `--to-sqlite` sync into backend/data/catalog.sqlite (including FTS5 index)

Usage:
    python import_firestore.py --input output/enriched.ndjson --to-firestore --to-sqlite
"""

import argparse
import hashlib
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import BACKEND_ROOT, OUTPUT_DIR, load_checkpoint, save_checkpoint

sys.path.insert(0, str(BACKEND_ROOT))
from app.services import place_store  # noqa: E402
from app.services.geo import slug  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("import_firestore")


def _stable_hash(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:16]


def _init_firestore(creds_path: str | None = None):
    import firebase_admin
    from firebase_admin import credentials, firestore

    resolved = creds_path or os.getenv("FIREBASE_CREDENTIALS_PATH") or str(BACKEND_ROOT / "serviceAccountKey.json")
    if not Path(resolved).is_absolute():
        backend_candidate = BACKEND_ROOT / resolved
        if backend_candidate.exists():
            resolved = str(backend_candidate)
    if not os.path.exists(resolved):
        raise FileNotFoundError(
            f"Firebase service account key not found at '{resolved}'. "
            "Place serviceAccountKey.json in backend/ or pass --credentials."
        )
    if not firebase_admin._apps:
        cred = credentials.Certificate(resolved)
        firebase_admin.initialize_app(cred)
    return firestore.client()


def _commit_with_retry(batch, retries: int = 4) -> None:
    for attempt in range(retries):
        try:
            batch.commit()
            return
        except Exception as exc:
            if attempt == retries - 1:
                raise
            wait = 1.5 * (2**attempt)
            logger.warning("Firestore batch commit retry (%s); sleeping %.1fs", exc, wait)
            time.sleep(wait)


def import_to_firestore(
    records: list[dict[str, Any]],
    *,
    creds_path: str | None = None,
    resume: bool = True,
    batch_ops_limit: int = 350,
) -> dict[str, int]:
    db = _init_firestore(creds_path)
    ckpt = load_checkpoint("import_firestore") if resume else {}
    start_idx = int(ckpt.get("last_index") or 0)
    now = datetime.now(timezone.utc).isoformat()
    job_id = f"bulk-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"

    db.collection("import_jobs").document(job_id).set(
        {
            "id": job_id,
            "source": "data-pipeline",
            "status": "running",
            "startedAt": now,
            "totalRecords": len(records),
            "resumeFrom": start_idx,
        },
        merge=True,
    )

    states_seen: dict[str, dict[str, Any]] = {}
    destinations_seen: dict[str, dict[str, Any]] = {}
    sources_seen: set[str] = set()

    batch = db.batch()
    ops = 0
    written = 0

    for idx in range(start_idx, len(records)):
        rec = records[idx]
        doc_id = str(rec["id"]).replace("/", "_")
        batch.set(db.collection("places").document(doc_id), rec, merge=True)
        ops += 1
        written += 1

        for img in rec.get("images") or []:
            url = img.get("url") or ""
            if not url:
                continue
            img_id = f"{doc_id}-{_stable_hash(url)}"
            batch.set(
                db.collection("images").document(img_id),
                {"id": img_id, "placeId": doc_id, **img, "cachedAt": now},
                merge=True,
            )
            ops += 1

        loc = rec.get("location") or {}
        state_name = (loc.get("state") or "").strip()
        if state_name:
            sid = slug(state_name)
            states_seen[sid] = {"id": sid, "name": state_name, "country": "India", "lastSyncedAt": now}

        city_name = (loc.get("city") or "").strip()
        if city_name and rec.get("destinationKey"):
            dkey = rec["destinationKey"]
            entry = destinations_seen.setdefault(
                dkey,
                {
                    "key": dkey,
                    "name": city_name,
                    "nameLower": city_name.lower(),
                    "state": state_name,
                    "district": loc.get("district") or "",
                    "latitude": loc["coordinates"]["latitude"],
                    "longitude": loc["coordinates"]["longitude"],
                    "placeCount": 0,
                    "syncedAt": now,
                },
            )
            entry["placeCount"] += 1

        prov = (rec.get("source") or {}).get("provider")
        if prov:
            sources_seen.add(prov)

        if ops >= batch_ops_limit:
            _commit_with_retry(batch)
            batch = db.batch()
            ops = 0
            save_checkpoint("import_firestore", {"last_index": idx + 1, "job_id": job_id})

    if ops > 0:
        _commit_with_retry(batch)

    # Flush states, destinations, and data_sources metadata
    meta_batch = db.batch()
    meta_ops = 0
    for sid, sdoc in states_seen.items():
        meta_batch.set(db.collection("states").document(sid), sdoc, merge=True)
        meta_ops += 1
        if meta_ops >= batch_ops_limit:
            _commit_with_retry(meta_batch)
            meta_batch = db.batch()
            meta_ops = 0
    for dkey, ddoc in destinations_seen.items():
        meta_batch.set(db.collection("destinations").document(dkey), ddoc, merge=True)
        meta_ops += 1
        if meta_ops >= batch_ops_limit:
            _commit_with_retry(meta_batch)
            meta_batch = db.batch()
            meta_ops = 0

    source_meta = {
        "OpenStreetMap": ("ODbL-1.0", "© OpenStreetMap contributors"),
        "Wikidata": ("CC0-1.0", "Wikidata contributors"),
        "TravelType": ("CC-BY-4.0", "TravelType Points of Interest (CC-BY 4.0)"),
    }
    for prov in sources_seen:
        lic, attr = source_meta.get(prov, ("See provider", prov))
        meta_batch.set(
            db.collection("data_sources").document(slug(prov)),
            {"id": slug(prov), "provider": prov, "license": lic, "attribution": attr, "lastSyncedAt": now},
            merge=True,
        )
        meta_ops += 1
    if meta_ops > 0:
        _commit_with_retry(meta_batch)

    db.collection("import_jobs").document(job_id).set(
        {
            "status": "completed",
            "finishedAt": datetime.now(timezone.utc).isoformat(),
            "recordCount": written,
            "statesCount": len(states_seen),
            "destinationsCount": len(destinations_seen),
        },
        merge=True,
    )
    save_checkpoint("import_firestore", {"last_index": len(records), "job_id": job_id, "completed": True})
    return {"places_written": written, "states": len(states_seen), "destinations": len(destinations_seen)}


def import_to_sqlite(records: list[dict[str, Any]]) -> int:
    return place_store.upsert_places(records)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import normalized places into Firestore and/or local SQLite catalog.")
    parser.add_argument("--input", type=Path, default=OUTPUT_DIR / "enriched.ndjson")
    parser.add_argument("--to-firestore", action="store_true", help="Upload records to Firebase Firestore")
    parser.add_argument("--to-sqlite", action="store_true", help="Sync records into backend/data/catalog.sqlite")
    parser.add_argument("--credentials", type=str, default=None, help="Path to Firebase serviceAccountKey.json")
    parser.add_argument("--no-resume", action="store_true", help="Start from record 0 instead of checkpoint")
    args = parser.parse_args()

    if not args.input.exists():
        raise SystemExit(f"Input file not found: {args.input}")

    records = [json.loads(line) for line in open(args.input, encoding="utf-8") if line.strip()]
    logger.info("Loaded %d records from %s", len(records), args.input)

    if args.to_sqlite:
        n = import_to_sqlite(records)
        logger.info("Upserted %d records into local SQLite catalog.", n)

    if args.to_firestore:
        stats = import_to_firestore(records, creds_path=args.credentials, resume=not args.no_resume)
        logger.info("Firestore import complete: %s", stats)

    if not args.to_sqlite and not args.to_firestore:
        logger.info("Dry check only (neither --to-firestore nor --to-sqlite specified).")


if __name__ == "__main__":
    main()
