"""Embedded PostgreSQL for running without Docker or a local Postgres install.

pgserver bundles real PostgreSQL binaries in a pip wheel, so behaviour (ON CONFLICT,
row locking) is identical to the Dockerised database.
"""

from pathlib import Path

_servers: dict[str, object] = {}  # keep references so servers live as long as the process


def start_embedded_postgres(data_dir: Path) -> str:
    """Start (or reuse) a Postgres instance whose data lives in data_dir. Returns a DSN.

    The server is stopped automatically when this process exits (data is kept).
    """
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


def stop_embedded_postgres(data_dir: Path) -> None:
    """Stop a server started by start_embedded_postgres now, instead of at process exit."""
    server = _servers.pop(str(Path(data_dir).resolve()), None)
    if server is not None:
        # pgserver has no public stop() that keeps the data; leaving its context
        # manager is what runs its cleanup (here: stop the server).
        server.__exit__(None, None, None)
