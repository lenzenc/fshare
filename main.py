"""Root-level convenience launcher.

    uv run main.py            # start the dev server
    uv run uvicorn app.main:app --reload   # equivalent

The FastAPI app lives in app/main.py.
"""
import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
