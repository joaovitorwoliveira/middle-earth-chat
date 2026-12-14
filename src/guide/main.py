from fastapi import FastAPI

from guide.api.routes import router


app = FastAPI()
app.include_router(router)
