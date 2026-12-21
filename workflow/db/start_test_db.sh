#!/usr/bin/env bash
# Start a small PRIVATE PostgreSQL server for testing, in a folder you own. No administrator rights needed.
#   source db/start_test_db.sh /path/to/a/new/folder      (use 'source' so the connection settings stay in your shell)
# Stop it with:  pg_ctl -D /path/to/that/folder/data stop
# Needs the PostgreSQL programs (initdb, pg_ctl, psql) on PATH, e.g.  conda install -c conda-forge postgresql
_d="${1:?give a folder for the test database}"; mkdir -p "$_d"; _d="$(cd "$_d" && pwd)"
if ! command -v initdb >/dev/null; then echo "ERROR: initdb not found. Install PostgreSQL first (e.g. conda install -c conda-forge postgresql)"; return 1 2>/dev/null || exit 1; fi
if [ ! -s "$_d/data/PG_VERSION" ]; then initdb -D "$_d/data" -A trust -E UTF8 --locale=C >"$_d/initdb.log" || { echo "ERROR: see $_d/initdb.log"; return 1 2>/dev/null || exit 1; }; fi
export PGPORT="${PGPORT:-54329}" PGHOST="$_d" PGDATABASE=edna PGUSER="$(id -un)"
pg_ctl -D "$_d/data" status >/dev/null 2>&1 || pg_ctl -D "$_d/data" -l "$_d/server.log" -w -o "-k '$_d' -c listen_addresses='' -p $PGPORT" start >/dev/null \
    || { echo "ERROR: server did not start; see $_d/server.log"; return 1 2>/dev/null || exit 1; }
psql -X -q -d postgres -tc "SELECT 1 FROM pg_database WHERE datname = 'edna'" | grep -q 1 || createdb edna
echo "test database running: PGHOST=$PGHOST PGPORT=$PGPORT PGDATABASE=$PGDATABASE (only reachable from this machine, by you)"
