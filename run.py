"""Single entry point, used both locally and in Docker.

* DATABASE_URL set (Docker Compose does this): use that Postgres.
* DATABASE_URL not set: start an embedded Postgres (pgserver) with data in ./.pgdata,
  so the service runs with nothing installed except `pip install -r requirements-local.txt`.
"""

import logging
import os
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("pgserver").setLevel(logging.WARNING)  # very chatty at INFO

    if not os.environ.get("DATABASE_URL"):
        from app.embedded_pg import start_embedded_postgres

        print("DATABASE_URL not set: starting embedded PostgreSQL in ./.pgdata ...", flush=True)
        os.environ["DATABASE_URL"] = start_embedded_postgres(ROOT / ".pgdata")

    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    print(f"API docs: http://localhost:{port}/docs", flush=True)
    uvicorn.run("app.main:app", host=host, port=port)


if __name__ == "__main__":
    main()
