"""Embedded PostgreSQL for running without Docker or a local Postgres install.

pgserver bundles real PostgreSQL binaries in a pip wheel, so behaviour (ON CONFLICT,
row locking) is identical to the Dockerised database.
"""

from pathlib import Path

_servers: dict[str, object] = {}  # keep references so servers live as long as the process


def start_embedded_postgres(data_dir: Path) -> str:
    """Start (or reuse) a Postgres instance whose data lives in data_dir. Returns a DSN."""
    try:
        import pgserver
    except ImportError as exc:
        raise SystemExit(
            "DATABASE_URL is not set and pgserver is not installed.\n"
            "Either run `pip install -r requirements-local.txt`, "
            "set DATABASE_URL to an existing Postgres, or use `docker compose up`."
        ) from exc

    data_dir = Path(data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    # cleanup_mode="stop": stop the server when this process exits, but keep the data.
    server = pgserver.get_server(data_dir, cleanup_mode="stop")
    _servers[str(data_dir)] = server
    return server.get_uri()
