from __future__ import annotations

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=os.getenv("ECI_HOST", "127.0.0.1"),
        port=int(os.getenv("ECI_PORT", "8000")),
        reload=os.getenv("ECI_RELOAD", "0") == "1",
    )
