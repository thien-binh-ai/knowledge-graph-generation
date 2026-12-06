from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, create_engine

from kg.api import auth, chat, conversations, documents, graph, mapping, review
from kg.api import usage as usage_api
from kg.shared import usage
from kg.shared.errors import NotFound, Rejected
from kg.shared.settings import DATABASE_URL


def create_app(engine: Engine | None = None) -> FastAPI:
    app = FastAPI(title="kg")
    app.state.engine = engine or create_engine(DATABASE_URL)
    usage.configure(app.state.engine)  # token meter: the chat, verify and community calls this API makes
    for module in (auth, documents, review, mapping, graph, chat, conversations, usage_api):
        app.include_router(module.router)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.exception_handler(Rejected)
    async def rejected(_: Request, e: Rejected) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=404 if isinstance(e, NotFound) else 409)

    return app
