import mimetypes

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from guide.api.routes import STATIC_DIR, router


class RevalidatingStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = "no-cache"
        return response


mimetypes.add_type("image/webp", ".webp")
app = FastAPI()
app.mount("/static", RevalidatingStaticFiles(directory=STATIC_DIR), name="static")
app.include_router(router)
