#!/bin/sh
set -eu

mkdir -p /data/pgdata /data/media
chown -R postgres:postgres /data/pgdata

if [ ! -f /data/pgdata/PG_VERSION ]; then
  echo "Initializing PostgreSQL data directory in /data/pgdata ..."
  su postgres -c "/usr/lib/postgresql/16/bin/initdb -D /data/pgdata -U postgres --auth-local=trust --auth-host=trust"
fi

exec supervisord -c /app/supervisord.conf
