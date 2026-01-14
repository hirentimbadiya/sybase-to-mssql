import os
import time
import threading
from datetime import datetime
from typing import Any, Dict, List

import pyodbc
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException


app = FastAPI(title="Sybase -> MSSQL Sync POC", version="1.0")

_lock = threading.Lock()
_scheduler = BackgroundScheduler(daemon=True)
_bootstrap_ok = False
_bootstrap_error: str | None = None


def env(name: str, default: str | None = None) -> str:
    v = os.getenv(name, default)
    if v is None or v == "":
        raise RuntimeError(f"Missing required env var: {name}")
    return v


SYBASE = {
    "host": env("SYBASE_HOST"),
    "port": int(env("SYBASE_PORT", "5000")),
    "user": env("SYBASE_USER"),
    "password": env("SYBASE_PASSWORD"),
    "db": env("SYBASE_DB", "srcdb"),
}

MSSQL = {
    "host": env("MSSQL_HOST"),
    "port": int(env("MSSQL_PORT", "1433")),
    "user": env("MSSQL_USER"),
    "password": env("MSSQL_PASSWORD"),
    "db": env("MSSQL_DB", "destdb"),
}

SYNC_INTERVAL_SECONDS = int(env("SYNC_INTERVAL_SECONDS", "10"))
SYNC_BATCH_SIZE = int(env("SYNC_BATCH_SIZE", "500"))
BOOTSTRAP_TIMEOUT_SECONDS = int(env("BOOTSTRAP_TIMEOUT_SECONDS", "420"))


def log(msg: str) -> None:
    print(msg, flush=True)


def split_go_batches(sql_text: str) -> List[str]:
    lines = sql_text.splitlines()
    batches: List[str] = []
    buf: List[str] = []

    for line in lines:
        if line.strip().lower() == "go":
            chunk = "\n".join(buf).strip()
            if chunk:
                batches.append(chunk)
            buf = []
        else:
            buf.append(line)

    tail = "\n".join(buf).strip()
    if tail:
        batches.append(tail)

    return batches


def sybase_connect(database: str = "master") -> pyodbc.Connection:
    # Sybase via FreeTDS ODBC
    cs = (
        "DRIVER=FreeTDS;"
        f"SERVER={SYBASE['host']};PORT={SYBASE['port']};"
        f"DATABASE={database};UID={SYBASE['user']};PWD={SYBASE['password']};"
        "TDS_Version=5.0;"
        "ClientCharset=UTF-8;"
    )
    return pyodbc.connect(cs, autocommit=True)


def mssql_connect(database: str = "master") -> pyodbc.Connection:
    # SQL Server via Microsoft ODBC Driver 18
    cs = (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={MSSQL['host']},{MSSQL['port']};"
        f"DATABASE={database};UID={MSSQL['user']};PWD={MSSQL['password']};"
        "Encrypt=yes;"
        "TrustServerCertificate=yes;"
        "Connection Timeout=5;"
    )
    return pyodbc.connect(cs, autocommit=True)


def wait_for(fn, name: str, timeout_s: int) -> pyodbc.Connection:
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        try:
            conn = fn()
            cur = conn.cursor()
            cur.execute("SELECT 1")
            return conn
        except Exception as e:
            last_err = e
            time.sleep(2)
    raise RuntimeError(f"{name} not reachable within {timeout_s}s: {last_err}")


def apply_script(conn: pyodbc.Connection, path: str) -> None:
    with open(path, "r", encoding="utf-8") as f:
        sql = f.read()

    batches = split_go_batches(sql)

    for i, batch in enumerate(batches, 1):
        batch_sql = batch.strip()
        if not batch_sql:
            continue

        # Use a fresh cursor per batch to avoid leftover resultsets
        cur = conn.cursor()
        try:
            cur.execute(batch_sql)

            # Drain any result sets to prevent "Invalid cursor state"
            while True:
                try:
                    if cur.description is not None:
                        cur.fetchall()
                except pyodbc.ProgrammingError:
                    pass

                if not cur.nextset():
                    break

        except Exception as e:
            snippet = batch_sql[:1200]
            raise RuntimeError(f"Failed executing batch {i} from {path}: {e}\n---SQL---\n{snippet}") from e
        finally:
            try:
                cur.close()
            except Exception:
                pass

    log(f"[bootstrap] applied {len(batches)} batch(es) from {path}")



def bootstrap() -> None:
    global _bootstrap_ok, _bootstrap_error

    # pessimistic defaults
    _bootstrap_ok = False
    _bootstrap_error = None

    try:
        log("[bootstrap] waiting for MSSQL...")
        mconn = wait_for(lambda: mssql_connect("master"), "MSSQL", BOOTSTRAP_TIMEOUT_SECONDS)
        log("[bootstrap] MSSQL reachable.")

        log("[bootstrap] waiting for Sybase...")
        sconn = wait_for(lambda: sybase_connect("master"), "Sybase", BOOTSTRAP_TIMEOUT_SECONDS)
        log("[bootstrap] Sybase reachable.")

        # MSSQL schema
        mssql_script = "/init/mssql/01_schema.sql"
        log(f"[bootstrap] applying MSSQL script: {mssql_script}")
        apply_script(mconn, mssql_script)

        # Ensure srcdb exists (assumes you already added disk init logic earlier if needed)
        log("[bootstrap] ensuring Sybase DB srcdb exists...")
        scur = sconn.cursor()
        scur.execute("if not exists (select 1 from master..sysdatabases where name='srcdb') begin create database srcdb end")
        # If you’re using the device-based creation logic, keep that instead of the line above.

        # IMPORTANT: connect to srcdb before applying schema
        sconn.close()
        sconn = sybase_connect("srcdb")

        # Sybase schema
        sybase_script = "/init/sybase/01_schema.sql"
        log(f"[bootstrap] applying Sybase script: {sybase_script}")
        apply_script(sconn, sybase_script)

        mconn.close()
        sconn.close()

        _bootstrap_ok = True
        _bootstrap_error = None
        log("[bootstrap] OK")

    except Exception as e:
        _bootstrap_ok = False
        _bootstrap_error = str(e)
        log(f"[bootstrap] FAILED: {_bootstrap_error}")
        raise

def mssql_txn_conn() -> pyodbc.Connection:
    # For sync: use target DB with autocommit off
    cs = (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={MSSQL['host']},{MSSQL['port']};"
        f"DATABASE={MSSQL['db']};UID={MSSQL['user']};PWD={MSSQL['password']};"
        "Encrypt=yes;"
        "TrustServerCertificate=yes;"
        "Connection Timeout=5;"
    )
    return pyodbc.connect(cs, autocommit=False)


def sybase_src_conn() -> pyodbc.Connection:
    cs = (
        "DRIVER=FreeTDS;"
        f"SERVER={SYBASE['host']};PORT={SYBASE['port']};"
        f"DATABASE={SYBASE['db']};UID={SYBASE['user']};PWD={SYBASE['password']};"
        "TDS_Version=5.0;"
        "ClientCharset=UTF-8;"
    )
    return pyodbc.connect(cs, autocommit=True)


def utc_now_str() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


def run_sync_once() -> Dict[str, Any]:
    if not _bootstrap_ok:
        return {"status": "error", "error": f"bootstrap not OK: {_bootstrap_error}"}

    if not _lock.acquire(blocking=False):
        return {"status": "skipped", "reason": "sync already running"}

    try:
        with mssql_txn_conn() as mdb:
            mcur = mdb.cursor()

            # Ensure sync_state exists (safety)
            mcur.execute("""
            IF OBJECT_ID(N'dbo.sync_state', N'U') IS NULL
            BEGIN
              CREATE TABLE dbo.sync_state (
                dataset        NVARCHAR(128) NOT NULL PRIMARY KEY,
                last_ts        DATETIME2(0) NOT NULL,
                last_id        INT NOT NULL,
                updated_at_utc DATETIME2(0) NOT NULL
              );
              INSERT INTO dbo.sync_state(dataset, last_ts, last_id, updated_at_utc)
              VALUES (N'items', '1900-01-01', 0, SYSUTCDATETIME());
            END
            """)

            mcur.execute("SELECT last_ts, last_id FROM dbo.sync_state WHERE dataset = ?", ("items",))
            last_ts, last_id = mcur.fetchone()

            with sybase_src_conn() as sdb:
                scur = sdb.cursor()
                scur.execute(
                    f"""
                    SELECT TOP {SYNC_BATCH_SIZE}
                           id, name, qty, last_modified, is_deleted
                      FROM dbo.items
                     WHERE last_modified > ?
                        OR (last_modified = ? AND id > ?)
                     ORDER BY last_modified, id
                    """,
                    (last_ts, last_ts, last_id),
                )
                rows = scur.fetchall()

            applied = 0
            new_last_ts = last_ts
            new_last_id = int(last_id)

            for r in rows:
                item_id = int(r[0])
                name = str(r[1])
                qty = int(r[2])
                lm = r[3]
                is_deleted = bool(r[4])

                if is_deleted:
                    mcur.execute("DELETE FROM dbo.items WHERE id = ?", (item_id,))
                else:
                    mcur.execute(
                        "UPDATE dbo.items SET name=?, qty=?, last_modified=?, is_deleted=? WHERE id=?",
                        (name, qty, lm, is_deleted, item_id),
                    )
                    if mcur.rowcount == 0:
                        mcur.execute(
                            "INSERT INTO dbo.items (id, name, qty, last_modified, is_deleted) VALUES (?, ?, ?, ?, ?)",
                            (item_id, name, qty, lm, is_deleted),
                        )

                applied += 1
                new_last_ts = lm
                new_last_id = item_id

            if applied > 0:
                mcur.execute(
                    "UPDATE dbo.sync_state SET last_ts=?, last_id=?, updated_at_utc=SYSUTCDATETIME() WHERE dataset=?",
                    (new_last_ts, new_last_id, "items"),
                )

            mdb.commit()
            return {
                "status": "ok",
                "at": utc_now_str(),
                "applied": applied,
                "state_before": {"last_ts": str(last_ts), "last_id": int(last_id)},
                "state_after": {"last_ts": str(new_last_ts), "last_id": int(new_last_id)},
            }

    except Exception as e:
        return {"status": "error", "error": str(e), "at": utc_now_str()}
    finally:
        _lock.release()


@app.get("/healthz")
def healthz():
    return {"ok": True, "bootstrap_ok": _bootstrap_ok, "bootstrap_error": _bootstrap_error}


@app.post("/sync/run")
def sync_run():
    result = run_sync_once()
    if result["status"] == "error":
        raise HTTPException(status_code=500, detail=result)
    return result


@app.on_event("startup")
def startup():
    bootstrap()  # raises on failure

    _scheduler.add_job(run_sync_once, "interval", seconds=SYNC_INTERVAL_SECONDS, id="sync_job")
    _scheduler.start()
    log(f"[sync] scheduler started every {SYNC_INTERVAL_SECONDS}s")
