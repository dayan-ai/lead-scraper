"""Build the bundled Pakistan OSM SQLite snapshot from a Geofabrik .osm.pbf extract."""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import tempfile
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lead_scraper.models import LeadValidationError, lead_from_mapping
from lead_scraper.osm_data import DATABASE_SCHEMA, normalize_search_term

logger = logging.getLogger("lead_scraper.osm_build")
GEOFABRIK_URL = "https://download.geofabrik.de/asia/pakistan.html"
OSM_SOURCE_URL = "https://download.geofabrik.de/asia/pakistan-latest.osm.pbf"
BUSINESS_TAGS = ("amenity", "shop", "office", "craft", "healthcare", "tourism", "leisure")
AMENITY_BUSINESSES = frozenset(
    {
        "restaurant",
        "cafe",
        "fast_food",
        "food_court",
        "bar",
        "pub",
        "ice_cream",
        "dentist",
        "doctors",
        "clinic",
        "pharmacy",
        "hospital",
        "veterinary",
        "bank",
        "bureau_de_change",
        "fuel",
        "car_wash",
        "car_repair",
        "car_rental",
        "post_office",
    }
)
NON_BUSINESS_VALUES = frozenset({"", "no", "none", "vacant", "disused", "yes"})
NON_BUSINESS_OFFICES = frozenset(
    {
        "administrative",
        "association",
        "charity",
        "diplomatic",
        "educational_institution",
        "foundation",
        "government",
        "ngo",
        "political_party",
        "public",
        "religion",
    }
)
BUSINESS_TOURISM = frozenset(
    {"apartment", "camp_site", "caravan_site", "guest_house", "hostel", "hotel", "motel", "resort", "chalet"}
)
BUSINESS_LEISURE = frozenset(
    {"amusement_arcade", "bowling_alley", "dance", "escape_game", "fitness_centre", "golf_course", "sauna", "sports_centre"}
)
CITY_PLACE_VALUES = frozenset({"city", "town", "village", "municipality"})
CITY_ADMIN_LEVELS = frozenset({"6", "7", "8", "9", "10"})
ADDRESS_TAGS = (
    "addr:unit",
    "addr:housenumber",
    "addr:street",
    "addr:place",
    "addr:suburb",
    "addr:district",
    "addr:city",
    "addr:postcode",
    "addr:state",
    "addr:country",
)


def _tags(obj: Any) -> dict[str, str]:
    return {tag.k: tag.v for tag in obj.tags}


def _business_category(tags: dict[str, str]) -> str:
    for key in BUSINESS_TAGS:
        value = tags.get(key, "").strip()
        if value.casefold() in NON_BUSINESS_VALUES:
            continue
        if key == "amenity" and value.casefold() not in AMENITY_BUSINESSES:
            continue
        if key == "office" and value.casefold() in NON_BUSINESS_OFFICES:
            continue
        if key == "tourism" and value.casefold() not in BUSINESS_TOURISM:
            continue
        if key == "leisure" and value.casefold() not in BUSINESS_LEISURE:
            continue
        return f"{key}={value}"
    return ""


def _address(tags: dict[str, str]) -> str:
    parts: list[str] = []
    house = " ".join(part for part in (tags.get("addr:housenumber", ""), tags.get("addr:street", "")) if part)
    if house:
        parts.append(house)
    parts.extend(tags[key] for key in ADDRESS_TAGS if key not in {"addr:housenumber", "addr:street"} and tags.get(key))
    return ", ".join(dict.fromkeys(parts))


def _timestamp(obj: Any) -> str:
    timestamp = getattr(obj, "timestamp", None)
    if timestamp is None:
        return ""
    if hasattr(timestamp, "isoformat"):
        return timestamp.isoformat()
    return str(timestamp)


class DatasetBuilder:
    def __init__(self, pbf_path: Path, database_path: Path, *, coverage: str, source_url: str, source_region_page: str) -> None:
        try:
            import osmium
            from shapely import make_valid, wkb
            from shapely.geometry import LineString, Point, Polygon
            from shapely.strtree import STRtree
        except ImportError as exc:
            raise RuntimeError("Install the build dependencies with: pip install -e .[osm-build]") from exc

        self.osmium = osmium
        self.make_valid = make_valid
        self.wkb = wkb
        self.LineString = LineString
        self.Point = Point
        self.Polygon = Polygon
        self.STRtree = STRtree
        self.pbf_path = pbf_path
        self.database_path = database_path
        self.coverage = coverage
        self.source_url = source_url
        self.source_region_page = source_region_page
        self.connection = sqlite3.connect(database_path)
        self.connection.executescript(DATABASE_SCHEMA)
        self.boundaries: list[tuple[str, str, str, float, Any]] = []
        self.latest_object_timestamp = ""
        self.candidate_count = 0
        self.skipped_bad_location = 0
        self.skipped_bad_boundary = 0
        self.business_ids: set[tuple[str, int]] = set()

    def close(self) -> None:
        self.connection.close()

    def _record_timestamp(self, obj: Any) -> str:
        timestamp = _timestamp(obj)
        if timestamp and timestamp > self.latest_object_timestamp:
            self.latest_object_timestamp = timestamp
        return timestamp

    def _location(self, obj: Any) -> tuple[float, float] | None:
        if hasattr(obj, "location"):
            if not obj.location.valid():
                return None
            return (obj.location.lon, obj.location.lat)
        coordinates = [(node.location.lon, node.location.lat) for node in obj.nodes if node.location.valid()]
        if not coordinates:
            return None
        try:
            if len(coordinates) >= 4 and coordinates[0] == coordinates[-1]:
                shape = self.Polygon(coordinates)
            elif len(coordinates) >= 2:
                shape = self.LineString(coordinates)
            else:
                return coordinates[0]
            point = shape.representative_point()
            return (point.x, point.y)
        except (ValueError, TypeError):
            return None

    def _add_business(self, obj: Any, osm_type: str) -> None:
        business_tags = {tag.k: tag.v for tag in obj.tags if tag.k in BUSINESS_TAGS}
        category = _business_category(business_tags)
        if not category:
            return
        tags = _tags(obj)
        name = tags.get("name") or tags.get("name:en") or ""
        if not name:
            return
        self.candidate_count += 1
        location = self._location(obj)
        if location is None:
            self.skipped_bad_location += 1
            return
        source_ref = f"https://www.openstreetmap.org/{osm_type}/{obj.id}"
        try:
            lead = lead_from_mapping(
                {
                    "business_name": name,
                    "category": category,
                    "website": tags.get("contact:website") or tags.get("website") or "",
                    "phone": tags.get("contact:phone") or tags.get("phone") or tags.get("telephone") or "",
                    "address": _address(tags),
                },
                source="OpenStreetMap (Pakistan, ODbL)",
                source_ref=source_ref,
            )
        except LeadValidationError:
            self.skipped_bad_location += 1
            return
        object_id = (osm_type, int(obj.id))
        if object_id in self.business_ids:
            return
        self.business_ids.add(object_id)
        updated = self._record_timestamp(obj)
        self.connection.execute(
            "INSERT INTO businesses (osm_type, osm_id, name, category, category_key, website, phone, address, "
            "city, city_key, country, country_key, latitude, longitude, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                osm_type,
                int(obj.id),
                lead.business_name,
                lead.category,
                normalize_search_term(lead.category),
                lead.website,
                lead.phone,
                lead.address,
                tags.get("addr:city", ""),
                normalize_search_term(tags.get("addr:city", "")),
                tags.get("addr:country", ""),
                normalize_search_term(tags.get("addr:country", "")),
                location[1],
                location[0],
                updated,
            ),
        )

    def node(self, node: Any) -> None:
        self._add_business(node, "node")

    def way(self, way: Any) -> None:
        self._add_business(way, "way")

    def area(self, area: Any) -> None:
        tags = _tags(area)
        if tags.get("boundary") != "administrative":
            return
        name = tags.get("name:en") or tags.get("name") or ""
        if not name:
            return
        admin_level = tags.get("admin_level", "")
        place = tags.get("place", "").casefold()
        if admin_level != "2" and admin_level not in CITY_ADMIN_LEVELS and place not in CITY_PLACE_VALUES:
            return
        try:
            geometry_hex = self.osmium.geom.WKBFactory().create_multipolygon(area)
            geometry = self.wkb.loads(bytes.fromhex(geometry_hex))
            if geometry.is_empty:
                raise ValueError("empty boundary")
            if not geometry.is_valid:
                geometry = self.make_valid(geometry)
        except (RuntimeError, ValueError, TypeError) as exc:
            self.skipped_bad_boundary += 1
            logger.warning("Skipping unusable OSM boundary %r: %s", name, type(exc).__name__)
            return
        area_size = float(geometry.area)
        self.boundaries.append((name, admin_level, place, area_size, geometry))
        self._record_timestamp(area)

    def _assign_boundaries(self) -> None:
        countries = [item for item in self.boundaries if item[1] == "2"]
        cities = [item for item in self.boundaries if item[1] in CITY_ADMIN_LEVELS or item[2] in CITY_PLACE_VALUES]
        city_geometries = [item[4] for item in cities]
        tree = self.STRtree(city_geometries) if city_geometries else None
        rows = self.connection.execute(
            "SELECT id, latitude, longitude, city, country FROM businesses WHERE city = '' OR country = ''"
        ).fetchall()
        updates: list[tuple[str, str, str, str, int]] = []
        for row_id, latitude, longitude, city, country in rows:
            point = self.Point(longitude, latitude)
            country_matches = [item for item in countries if item[4].covers(point)]
            if country_matches:
                country = min(country_matches, key=lambda item: item[3])[0]
            if not city and tree is not None:
                matches = []
                for index in tree.query(point):
                    boundary = cities[int(index)]
                    if boundary[4].covers(point):
                        if boundary[2] in CITY_PLACE_VALUES:
                            rank = 0
                        else:
                            rank = {"8": 1, "7": 2, "6": 3, "9": 4, "10": 5}.get(boundary[1], 6)
                        matches.append((rank, boundary[3], boundary[0]))
                if matches:
                    city = min(matches)[2]
            updates.append((city, normalize_search_term(city), country, normalize_search_term(country), row_id))
            if len(updates) >= 1000:
                self.connection.executemany(
                    "UPDATE businesses SET city=?, city_key=?, country=?, country_key=? WHERE id=?",
                    updates,
                )
                updates.clear()
        if updates:
            self.connection.executemany(
                "UPDATE businesses SET city=?, city_key=?, country=?, country_key=? WHERE id=?",
                updates,
            )

    def build(self) -> dict[str, str]:
        builder = self

        class Handler(builder.osmium.SimpleHandler):
            def node(self, node: Any) -> None:
                builder.node(node)

            def way(self, way: Any) -> None:
                builder.way(way)

            def area(self, area: Any) -> None:
                builder.area(area)

        handler = Handler()
        handler.apply_file(str(self.pbf_path), locations=True, idx="sparse_mem_array")
        self._assign_boundaries()
        self.connection.execute(
            "INSERT INTO business_fts(rowid, name, category, address) SELECT id, name, category, address FROM businesses"
        )
        count, located, websites, phones = self.connection.execute(
            "SELECT COUNT(*), SUM(city != ''), SUM(website != ''), SUM(phone != '') FROM businesses"
        ).fetchone()
        built_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        metadata = {
            "schema_version": "1",
            "coverage": self.coverage,
            "source_name": "Geofabrik free OSM extract",
            "source_url": self.source_url,
            "source_region_page": self.source_region_page,
            "data_license": "Open Data Commons Open Database License (ODbL) 1.0",
            "data_license_url": "https://opendatacommons.org/licenses/odbl/1-0/",
            "attribution": "© OpenStreetMap contributors",
            "attribution_url": "https://www.openstreetmap.org/copyright",
            "built_at": built_at,
            "latest_object_timestamp": self.latest_object_timestamp or "unknown",
            "business_records": str(count or 0),
            "records_with_city": str(located or 0),
            "records_with_website": str(websites or 0),
            "records_with_phone": str(phones or 0),
            "administrative_boundaries": str(len(self.boundaries)),
            "candidate_records": str(self.candidate_count),
            "skipped_bad_location": str(self.skipped_bad_location),
            "skipped_bad_boundary": str(self.skipped_bad_boundary),
            "spatial_method": "OSM administrative area polygons from the same regional extract",
        }
        self.connection.executemany(
            "INSERT INTO metadata(key, value) VALUES (?, ?)",
            metadata.items(),
        )
        self.connection.commit()
        self.connection.execute("VACUUM")
        self.close()
        return metadata


def build_database(
    pbf_path: Path,
    output_path: Path,
    *,
    coverage: str = "Pakistan (Geofabrik Asia/Pakistan regional extract)",
    source_url: str = OSM_SOURCE_URL,
    source_region_page: str = GEOFABRIK_URL,
) -> dict[str, str]:
    if not pbf_path.is_file():
        raise FileNotFoundError(f"OSM extract not found: {pbf_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if pbf_path.resolve() == output_path.resolve():
        raise ValueError("The output database must not overwrite the source PBF.")
    handle = tempfile.NamedTemporaryFile(prefix=".osm-build-", suffix=".sqlite", dir=output_path.parent, delete=False)
    temporary_path = Path(handle.name)
    handle.close()
    builder: DatasetBuilder | None = None
    try:
        builder = DatasetBuilder(
            pbf_path,
            temporary_path,
            coverage=coverage,
            source_url=source_url,
            source_region_page=source_region_page,
        )
        metadata = builder.build()
        os.replace(temporary_path, output_path)
        return metadata
    finally:
        if builder is not None:
            builder.close()
        if temporary_path.exists():
            temporary_path.unlink()


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Local Geofabrik .osm.pbf file")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("lead_scraper/data/osm_pakistan.sqlite"),
        help="Output SQLite file (default: packaged Pakistan dataset)",
    )
    parser.add_argument("--coverage", default="Pakistan (Geofabrik Asia/Pakistan regional extract)")
    parser.add_argument("--source-url", default=OSM_SOURCE_URL)
    parser.add_argument("--source-region-page", default=GEOFABRIK_URL)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    metadata = build_database(
        args.input,
        args.output,
        coverage=args.coverage,
        source_url=args.source_url,
        source_region_page=args.source_region_page,
    )
    size_mb = args.output.stat().st_size / (1024 * 1024)
    print(
        f"Built {metadata['business_records']} OSM business records; "
        f"{metadata['records_with_city']} have a city; {size_mb:.1f} MiB SQLite database."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
