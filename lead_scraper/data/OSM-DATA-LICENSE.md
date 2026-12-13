# OpenStreetMap dataset license

The packaged `osm_pakistan.sqlite` database is a derived database of OpenStreetMap business
features sourced from the free [Geofabrik Pakistan regional extract](https://download.geofabrik.de/asia/pakistan.html).
It is not covered by the repository's MIT application-code license.

The database and its OSM-derived contents are available under the
[Open Data Commons Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
When redistributing this database or a derivative database, keep the attribution and license
information with it and make the derivative database available under ODbL terms. Attribution:
**© OpenStreetMap contributors**. See
[OpenStreetMap's attribution and license guidance](https://www.openstreetmap.org/copyright) for
details.

The database contains named business map features, business-level website/phone tags where present,
address tags, OSM object identifiers, and city/country values derived from administrative polygons
in the same extract. It does not contain OpenStreetMap contributor usernames, user IDs, changeset
IDs, personal email addresses, or reviewer identities. Missing business fields are left empty.

Dataset build time, latest included OSM object timestamp, coverage, and record counts are stored in
the database `metadata` table. Refresh the database only by rebuilding it from a permitted regional
extract with `tools/build_osm_dataset.py`, then review the resulting size and metadata before
publishing it. The Geofabrik `latest` extract changes over time; retain the exact downloaded PBF
outside the repository and record its published checksum when an identical rebuild is required.
