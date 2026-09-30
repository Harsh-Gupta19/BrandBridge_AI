from fastapi import FastAPI

from .router import router

app = FastAPI(title="BrandBridge AI Social OAuth POC")
app.include_router(router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
