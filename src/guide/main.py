import mimetypes

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from guide.api.routes import STATIC_DIR, router


mimetypes.add_type("image/webp", ".webp")
app = FastAPI()
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(router)
