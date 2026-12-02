# 🌍 TravelXpert — India-Wide Dynamic Travel Discovery & Itinerary Platform

TravelXpert is a full-stack, India-wide travel discovery and itinerary planning platform powered by **OpenStreetMap**, **Wikidata**, **TravelType Open Data**, **Wikimedia Commons**, **Firebase (Auth + Firestore)**, **Google Places API** (transient live metadata), **Open-Meteo**, **Leaflet**, and **Google Gemini AI**.

Users can search practically any mapped city, town, village, monument, or natural landmark across India, explore hotels and restaurants, discover candidate hidden gems via explainable signals, view locations on interactive maps, and generate grounded day-by-day itineraries—without defaulting unknown destinations to Coorg.

---

## 🛠 Technology Stack

| Layer | Technology |
|-------|-----------|
| **Frontend** | React 19 + Vite + Tailwind CSS v3 + Framer Motion |
| **Maps** | Leaflet + OpenStreetMap Tiles (ODbL-1.0) |
| **Backend** | Python FastAPI |
| **AI** | Google Gemini API (grounded itinerary narration & chat) |
| **Auth & DB** | Firebase Auth + Cloud Firestore (with SQLite + FTS5 local catalog cache) |
| **Bulk Ingestion** | Python pipeline (`data-pipeline/`): Geofabrik OSM PBF (`osmium`), Wikidata SPARQL, TravelType Open Data, Wikimedia Commons |
| **Optional Full-Text Search** | Typesense or Algolia (with built-in SQLite FTS5 + Nominatim fallback) |
| **Live Business Metadata** | Google Places API (transient in-memory enrichment, never bulk-stored) |
| **Weather** | Open-Meteo (free, no key needed) |

---

## 📁 Updated Project Structure

```text
TravelXpert-MiniProject/
├── firebase.json                     # Firebase Firestore rules & indexes config
├── firestore.rules                   # Public read catalog rules + owner-only user/saved_trips rules
├── firestore.indexes.json            # Composite Firestore indexes
├── data-pipeline/                    # India-wide bulk ingestion & enrichment pipeline
│   ├── config.py
│   ├── extract_osm.py                # Geofabrik India/regional .osm.pbf extractor (PyOsmium)
│   ├── fetch_wikidata.py             # Wikidata SPARQL bulk enrichment & India heritage discovery
│   ├── fetch_traveltype.py           # TravelType Open Data API client (CC-BY 4.0, rate-limited)
│   ├── normalize.py                  # Unified TravelXpert schema normalizer
│   ├── deduplicate.py                # Cross-source OSM/Wikidata/TravelType deduplicator
│   ├── enrich_images.py              # Wikimedia Commons MediaWiki imageinfo metadata + cache
│   ├── import_firestore.py           # Idempotent Firestore batch importer + SQLite FTS5 loader
│   ├── run_pipeline.py               # End-to-end CLI orchestrator
│   ├── requirements.txt
│   └── README.md
├── backend/
│   ├── app/
│   │   ├── config.py
│   │   ├── main.py
│   │   ├── models/
│   │   │   ├── schemas.py
│   │   │   └── demo_data.py          # Development fallback samples only
│   │   ├── routes/
│   │   │   ├── destinations.py       # /destinations, /search, /suggest, /nearby, /states, /hidden-gems, /places
│   │   │   ├── stays.py              # /hotels, /restaurants (with live ratings, budget bands, filters, pagination)
│   │   │   ├── itinerary.py          # /generate-itinerary, /chat
│   │   │   ├── trips.py              # /save-trip, /my-trips, /my-trips/{id} (Firebase Auth + Firestore saved_trips)
│   │   │   └── weather.py
│   │   └── services/
│   │       ├── discovery.py          # Catalog-first + Nominatim/bounded Overpass + Wikidata + TravelType
│   │       ├── search_engine.py      # FTS5 / Firestore / optional Typesense & Algolia / nearby discovery
│   │       ├── hidden_gems_engine.py # Explainable 0-100 hidden-gem scoring & signals
│   │       ├── pricing_engine.py     # Separate verified vs estimated prices + live Google Places enrichment
│   │       ├── image_service.py      # Wikimedia Commons attribution resolver & cache
│   │       ├── itinerary_builder.py  # Spatially clustered, non-repeating day-by-day itinerary builder
│   │       ├── osm_normalize.py      # OSM tag classification & normalization
│   │       ├── place_store.py        # SQLite + FTS5 catalog & image cache
│   │       ├── firebase_service.py   # Firebase Auth verification + Firestore CRUD
│   │       ├── firestore_sync.py     # Admin SDK mirror to Firestore collections
│   │       ├── places_service.py     # Google Places Nearby/Details API wrapper
│   │       ├── gemini_service.py
│   │       └── geo.py                # Haversine, geohash, India bbox, slug helpers
│   ├── tests/
│   │   ├── test_travelxpert.py       # Automated unit & FastAPI endpoint test suite
│   │   └── live_india_verify.py      # Live India-wide integration verification script
│   ├── .env.example
│   └── requirements.txt
└── frontend/
    ├── src/
    │   ├── components/common/
    │   │   ├── Navbar.jsx
    │   │   ├── Footer.jsx
    │   │   ├── PlaceMap.jsx          # Leaflet map with category colors, filters & itinerary route polyline
    │   │   └── PlaceImage.jsx        # Lazy-loaded image with clean fallback on missing/broken URLs
    │   ├── contexts/AuthContext.jsx
    │   ├── pages/                    # HomePage, ExplorePage, TripPlannerPage, ItineraryPage, StaysAndFoodPage, MyTripsPage, LoginPage, SignupPage
    │   └── services/
    │       ├── api.js
    │       ├── placeService.js
    │       ├── searchService.js
    │       ├── destinationService.js
    │       ├── hotelService.js
    │       ├── restaurantService.js
    │       ├── imageService.js
    │       ├── itineraryService.js
    │       ├── firebase.js
    │       └── demoData.js           # Optional dev fallback
    ├── .env.example
    └── package.json
```

---

## 🔌 APIs & Data Sources Integrated

| Source | Purpose | Licensing / Terms |
|--------|---------|-------------------|
| **OpenStreetMap** (Geofabrik PBF + Nominatim + bounded Overpass) | Primary geospatial database (attractions, monuments, temples, waterfalls, parks, stays, restaurants) | © OpenStreetMap contributors (**ODbL-1.0**) |
| **Wikidata SPARQL** | Historical descriptions, UNESCO status, Wikipedia links, Wikimedia Commons images | **CC0-1.0** |
| **TravelType Open Data** (`/api/public/cities`, `/api/public/pois/search`) | Curated tags, categories, descriptions, cross-IDs (`wikidata_qid`, `osm_id`), images | **CC-BY 4.0** (concept/data credited to TravelType) |
| **Wikimedia Commons MediaWiki API** | Photographer/creator, license (`LicenseShortName`), and file attribution URLs | Per-file Commons license |
| **Google Places API** | Optional live ratings, open status (`open_now`), review counts (transiently merged, not bulk-stored) | Google Maps Platform Terms |
| **Open-Meteo** | 7-day weather forecasts | Open-Meteo Terms |
| **Google Gemini API** | Grounded itinerary narration and follow-up Q&A constrained to retrieved stops | Google AI Terms |

---

## ⚙️ Environment Variables

### Backend (`backend/.env`)
```env
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-flash-latest
FIREBASE_CREDENTIALS_PATH=./serviceAccountKey.json
GOOGLE_PLACES_API_KEY=your_google_places_key   # optional; used only for transient live business metadata
FOURSQUARE_API_KEY=                             # optional
TRAVELTYPE_API_BASE=https://traveltype.app
TRAVELTYPE_API_KEY=                             # optional
TYPESENSE_HOST=                                 # optional external full-text search
TYPESENSE_API_KEY=
ALGOLIA_APP_ID=                                 # optional external full-text search
ALGOLIA_API_KEY=
ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
```

### Frontend (`frontend/.env`)
```env
VITE_APP_NAME=TravelXpert
VITE_API_BASE_URL=http://localhost:8000/api
VITE_FIREBASE_API_KEY=...
VITE_FIREBASE_AUTH_DOMAIN=...
VITE_FIREBASE_PROJECT_ID=...
VITE_FIREBASE_STORAGE_BUCKET=...
VITE_FIREBASE_MESSAGING_SENDER_ID=...
VITE_FIREBASE_APP_ID=...
VITE_FIREBASE_MEASUREMENT_ID=...
VITE_GOOGLE_MAPS_API_KEY=...
```

> **Security**: Never commit `.env` or `serviceAccountKey.json` to GitHub. Both are excluded in `.gitignore`.

---

## 🔥 Firebase Setup, Security Rules & Indexes

1. Download your Firebase service account private key from **Firebase Console → Project Settings → Service Accounts → Generate new private key** and save it as `backend/serviceAccountKey.json`.
2. Deploy Firestore security rules and composite indexes using Firebase CLI:
   ```bash
   firebase deploy --only firestore:rules,firestore:indexes
   ```
3. **Collections used**:
   - `places` (public read, Admin SDK write only)
   - `destinations` (public read, Admin SDK write only)
   - `states` (public read, Admin SDK write only)
   - `images` (public read, Admin SDK write only)
   - `price_snapshots` (public read, Admin SDK write only)
   - `data_sources` (public read, Admin SDK write only)
   - `import_jobs` (Admin SDK only; blocked from clients)
   - `users` (owner read/write only)
   - `saved_trips` (owner read/write only, indexed on `user_id` + `created_at DESC`)

---

## 📥 Bulk Data Import Instructions (`data-pipeline/`)

```bash
cd data-pipeline
pip install -r requirements.txt

# Recommended: start with a bounded regional extract + Wikidata + TravelType
python run_pipeline.py --region south --osm-limit 20000 --discover-wikidata --traveltype-cities 25 --to-sqlite --to-firestore
```

See [data-pipeline/README.md](data-pipeline/README.md) for stage-by-stage commands (`extract_osm.py`, `fetch_wikidata.py`, `fetch_traveltype.py`, `normalize.py`, `deduplicate.py`, `enrich_images.py`, `import_firestore.py`).

---

## 🚀 Running Locally & Testing

### Start Backend
```bash
cd backend
venv\Scripts\uvicorn app.main:app --reload --port 8000
```

### Start Frontend
```bash
cd frontend
npm install
npm run dev
```

### Run Tests
```bash
# Unit & API tests
backend\venv\Scripts\python.exe -m unittest discover -s backend/tests -v

# Live India-wide verification (Coorg, Ooty, Hampi, Jaipur, Mumbai, Delhi, Gokarna, Mawlynnong)
backend\venv\Scripts\python.exe backend/tests/live_india_verify.py

# Frontend lint & build
cd frontend
npm run lint
npm run build
```

---

## ⚠️ Known Limitations & Honest Notes

- **OSM coverage varies by region**: Major cities and popular towns have rich OpenStreetMap coverage, while remote villages (e.g., Mawlynnong or rural hamlets) may have fewer mapped hotels or restaurants. When no records exist, TravelXpert displays an explicit empty-coverage message rather than substituting Coorg or fabricating stops.
- **No fabricated prices or live room inventory**: Unless a live provider returns verified rates or OSM maps an explicit entry `fee`/`charge`, listings display `"Price unavailable"`. Budget breakdowns in itineraries represent splits of the user's entered budget, clearly marked as estimates.
- **Firestore credentials**: Until `backend/serviceAccountKey.json` is placed locally, the backend uses `backend/data/catalog.sqlite` (with FTS5) and in-memory trip storage fallback, and automatically mirrors/reads Firestore once credentials are added.
- **Routing times**: The itinerary map draws a dashed spatial sequence polyline between day stops; road travel times and turn-by-turn routes are not fabricated.
