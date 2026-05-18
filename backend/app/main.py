from fastapi import FastAPI

app = FastAPI(title="Coala API")


@app.get("/")
async def root():
    return {"message": "Coala API działa"}