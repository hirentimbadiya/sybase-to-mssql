# Sybase -> MSSQL Sync POC

Proof-of-concept service that bootstraps a Sybase + MSSQL schema and syncs rows from Sybase `srcdb.dbo.items` into MSSQL `destdb.dbo.items`. Sync runs on a schedule and can also be triggered manually.

## Prerequisites
- Docker + Docker Compose
- Environment variables:
  - `MSSQL_SA_PASSWORD` (required, strong password)
  - `SYBASE_SA_PASSWORD` (optional, default: `myPassword`)

## Quick start
```bash
export MSSQL_SA_PASSWORD='Str0ng!Passw0rd_123'
export SYBASE_SA_PASSWORD='myPassword'

docker compose up -d --build sync-api
docker compose logs -f sync-api
```

## Health endpoint
```bash
curl -sS http://localhost:8080/healthz
```

Expected:
```json
{"ok":true,"bootstrap_ok":true,"bootstrap_error":null}
```

## Insert rows into Sybase
```bash
docker exec -i sync-api python - <<'PY'
import os, pyodbc
cs = (
    "DRIVER=FreeTDS;"
    f"SERVER={os.environ['SYBASE_HOST']};PORT={os.environ['SYBASE_PORT']};"
    "DATABASE=srcdb;"
    f"UID={os.environ['SYBASE_USER']};PWD={os.environ['SYBASE_PASSWORD']};"
    "TDS_Version=5.0;ClientCharset=UTF-8;"
)
conn = pyodbc.connect(cs, autocommit=True)
cur = conn.cursor()
cur.execute("insert into dbo.items(name, qty) values (?, ?)", ("apple", 10))
cur.execute("insert into dbo.items(name, qty) values (?, ?)", ("banana", 7))
conn.close()
print("Inserted rows into Sybase")
PY
```

Trigger sync:
```bash
curl -sS -X POST http://localhost:8080/sync/run
```

Verify MSSQL:
```bash
docker exec -it mssql /opt/mssql-tools18/bin/sqlcmd \
  -S localhost -U sa -P 'Str0ng!Passw0rd_123' -C -d destdb \
  -Q "SELECT * FROM dbo.items ORDER BY id"
```

## Update a row in Sybase (qty + name)
```bash
docker exec -i sync-api python - <<'PY'
import os, pyodbc, time
item_id = 1

cs = (
  "DRIVER=FreeTDS;"
  f"SERVER={os.environ['SYBASE_HOST']};PORT={os.environ['SYBASE_PORT']};"
  "DATABASE=srcdb;"
  f"UID={os.environ['SYBASE_USER']};PWD={os.environ['SYBASE_PASSWORD']};"
  "TDS_Version=5.0;ClientCharset=UTF-8;"
)
conn = pyodbc.connect(cs, autocommit=True)
cur = conn.cursor()

# Update (should fire trigger and bump last_modified)
cur.execute("update dbo.items set qty = qty + 5, name = ? where id = ?", ("apple-updated", item_id))

cur.execute("select id, name, qty, last_modified, is_deleted from dbo.items where id = ?", (item_id,))
print("Sybase row after update:", cur.fetchone())

conn.close()
PY
```

Trigger sync immediately:
```bash
curl -sS -X POST http://localhost:8080/sync/run
```

Verify MSSQL reflects the update:
```bash
docker exec -it mssql /opt/mssql-tools18/bin/sqlcmd \
  -S localhost -U sa -P 'Str0ng!Passw0rd_123' -C -d destdb \
  -Q "SELECT id, name, qty, last_modified, is_deleted FROM dbo.items WHERE id = 1"
```

Optional: test no-op sync (watermark works):
```bash
curl -sS -X POST http://localhost:8080/sync/run
```

## Test delete propagation (optional)
```bash
docker exec -i sync-api python - <<'PY'
import os, pyodbc
item_id = 2

cs = (
  "DRIVER=FreeTDS;"
  f"SERVER={os.environ['SYBASE_HOST']};PORT={os.environ['SYBASE_PORT']};"
  "DATABASE=srcdb;"
  f"UID={os.environ['SYBASE_USER']};PWD={os.environ['SYBASE_PASSWORD']};"
  "TDS_Version=5.0;ClientCharset=UTF-8;"
)
conn = pyodbc.connect(cs, autocommit=True)
cur = conn.cursor()

cur.execute("update dbo.items set is_deleted = 1 where id = ?", (item_id,))
cur.execute("select id, name, qty, last_modified, is_deleted from dbo.items where id = ?", (item_id,))
print("Sybase row after soft-delete:", cur.fetchone())

conn.close()
PY
```

Sync:
```bash
curl -sS -X POST http://localhost:8080/sync/run
```

Verify MSSQL row removed:
```bash
docker exec -it mssql /opt/mssql-tools18/bin/sqlcmd \
  -S localhost -U sa -P 'Str0ng!Passw0rd_123' -C -d destdb \
  -Q "SELECT * FROM dbo.items WHERE id = 2"
```

## Configuration
- `SYNC_INTERVAL_SECONDS`: background sync interval in seconds (default: `10`)
- `SYNC_BATCH_SIZE`: max rows per sync (default: `500`)
- `BOOTSTRAP_TIMEOUT_SECONDS`: startup bootstrap timeout (default: `420`)
- `SYBASE_*` and `MSSQL_*`: connection settings (see `docker-compose.yml`)

## Ports
- `sync-api`: `8080` (FastAPI)
- `mssql`: `1433`
- `sybase`: `5001` (optional host access)
