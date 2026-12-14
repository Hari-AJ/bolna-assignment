import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api import router
from app.db import create_pool
from app.limits import BodySizeLimitMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Tests inject their own pool; only create (and later close) one when none is set.
    if getattr(app.state, "pool", None) is not None:
        yield
        return
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL is not set. Start the service with `python run.py`.")
    app.state.pool = await create_pool(dsn)
    try:
        yield
    finally:
        await app.state.pool.close()


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default handler echoes the offending input back. That crashes on values
    # JSON can't encode (NaN, Infinity), turning a 422 into a 500, and reflects
    # arbitrary payloads. Report where and why validation failed, not what was sent.
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


def create_app() -> FastAPI:
    app = FastAPI(title="Call Status Service", version="0.1.0", lifespan=lifespan)
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.include_router(router)
    return app


app = create_app()
