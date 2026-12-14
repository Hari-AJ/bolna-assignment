import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import router
from app.db import create_pool

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Tests inject their own pool; only create one when nothing is set.
    if getattr(app.state, "pool", None) is None:
        dsn = os.environ.get("DATABASE_URL")
        if not dsn:
            raise RuntimeError("DATABASE_URL is not set. Start the service with `python run.py`.")
        app.state.pool = await create_pool(dsn)
    yield
    await app.state.pool.close()


def create_app() -> FastAPI:
    app = FastAPI(title="Call Status Service", version="0.1.0", lifespan=lifespan)
    app.include_router(router)
    return app


app = create_app()
