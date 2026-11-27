from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, create_engine

from kg.api import chat, documents, graph, mapping, review
from kg.shared.errors import NotFound, Rejected
from kg.shared.settings import DATABASE_URL


def create_app(engine: Engine | None = None) -> FastAPI:
    app = FastAPI(title="kg")
    app.state.engine = engine or create_engine(DATABASE_URL)
    for module in (documents, review, mapping, graph, chat):
        app.include_router(module.router)

    @app.exception_handler(Rejected)
    async def rejected(_: Request, e: Rejected) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=404 if isinstance(e, NotFound) else 409)

    return app
