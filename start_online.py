# Start command on Render: backend + website in one free service.
# The backend listens only inside the server, so only the website is public.
import os
import socket
import subprocess
import sys
import time

backend = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"]
)

# Open the website only when the backend is ready (it needs MongoDB to start)
while True:
    if backend.poll() is not None:
        sys.exit("Backend could not start. See the error above.")
    try:
        socket.create_connection(("127.0.0.1", 8000), timeout=1).close()
        break
    except OSError:
        time.sleep(1)

website = subprocess.Popen(
    [sys.executable, "-m", "streamlit", "run", "frontend/online.py",
     "--server.address", "0.0.0.0", "--server.port", os.getenv("PORT", "10000"),
     "--server.headless", "true", "--server.fileWatcherType", "none"]
)

# If one of the two stops, stop both so Render restarts the service
while backend.poll() is None and website.poll() is None:
    time.sleep(2)
backend.terminate()
website.terminate()
sys.exit(1)
