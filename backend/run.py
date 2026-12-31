"""Run the API: python run.py  (no auto-reload: MCP stdio servers are spawned as subprocesses).

HOST / PORT environment variables override the defaults (127.0.0.1:8000). If you change the port, also update
GOOGLE_REDIRECT_URI and VITE_BACKEND_URL accordingly.
"""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:get_app", factory=True, host=os.getenv("HOST", "127.0.0.1"),
                port=int(os.getenv("PORT", "8000")), log_config=None)
