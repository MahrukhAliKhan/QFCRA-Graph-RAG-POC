"""
Start the QFC Graph-RAG application: backend + frontend.

1. Starts FastAPI backend in background
2. Waits for backend to be ready (/health)
3. Starts Streamlit frontend (blocks)

Usage (from project root, with venv activated):
    python start_app.py

Optional: run ingestion first, then start app:
    python ingest_data.py && python start_app.py
"""
#Import necessary libraries
import os
import subprocess
import sys
import time
from pathlib import Path

try:
    import httpx
except ImportError:
    print("Installing httpx...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "httpx", "-q"])
    import httpx

#PROJECT_ROOT: Is the root directory of the project
PROJECT_ROOT = Path(__file__).resolve().parent
BACKEND_PORT = 8000
API_BASE = f"http://localhost:{BACKEND_PORT}"

# wait_for_backend is used to wait for the backend to be ready
def wait_for_backend(timeout: float = 60.0, interval: float = 1.0) -> bool:
    """Poll /health until backend responds or timeout."""
    start = time.monotonic()
    while (time.monotonic() - start) < timeout:
        try:
            r = httpx.get(f"{API_BASE}/health", timeout=2)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(interval)
    return False

# main is used to start the application
def main():
    os.chdir(PROJECT_ROOT)
    sys.path.insert(0, str(PROJECT_ROOT))

    # Start backend
    backend_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", str(BACKEND_PORT)],
        cwd=PROJECT_ROOT,
        env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    try:
        print("Starting backend...")
        if not wait_for_backend():
            stderr = backend_proc.stderr.read().decode() if backend_proc.stderr else ""
            print(f"Backend failed to start. {stderr}")
            backend_proc.kill()
            return 1
        print("Backend ready.")

        # Start Streamlit (blocks)
        print("Starting Streamlit frontend...")
        subprocess.run(
            [sys.executable, "-m", "streamlit", "run", "frontend/app.py", "--server.headless", "true"],
            cwd=PROJECT_ROOT,
            env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
        )
    finally:
        backend_proc.terminate()
        backend_proc.wait(timeout=5)

    return 0


if __name__ == "__main__":
    sys.exit(main())
