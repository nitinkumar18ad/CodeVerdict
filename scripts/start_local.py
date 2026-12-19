"""Run the local stack from a Windows terminal with Docker Desktop access."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import start_local_worker

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv/Scripts/python.exe"
URL = "http://127.0.0.1:3000"


def listening(port):
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def main():
    os.chdir(ROOT)
    if Path(sys.executable) != PY:
        return subprocess.call([str(PY), __file__])
    import httpx
    from dotenv import dotenv_values

    config = {**dotenv_values(ROOT / ".env"), **os.environ}
    app_id, secret = config.get("GITHUB_CLIENT_ID"), config.get("GITHUB_CLIENT_SECRET")
    if not app_id or not secret:
        sys.exit("Missing GitHub credentials in the project .env file")
    failed = False
    if subprocess.call(["docker", "version", "--format", "{{.Server.Version}}"]):
        print("Docker unavailable. Check Docker Desktop and run docker version here.")
        failed = True
    with httpx.Client(trust_env=False, timeout=10) as client:
        try:
            result = client.get("https://api.github.com/rate_limit", auth=(app_id, secret))
            if result.status_code == 401:
                sys.exit("GitHub rejected the OAuth client ID or secret. Check .env.")
            result.raise_for_status()
            quota = result.json()["resources"]["core"]
            print(f"GitHub REST requests remaining: {quota['remaining']} / {quota['limit']}")
            if not quota["remaining"]:
                reset = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(quota["reset"]))
                print(f"GitHub quota resets at {reset} local time. Retry reviews after that.")
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            print(f"GitHub quota check unavailable ({type(exc).__name__}).")
        if failed:
            return 1
        if "--check" in sys.argv:
            return 0
        if listening(3000) and "codeverdict" not in client.get(URL).text.lower():
            sys.exit("Another app is using port 3000.")
        if listening(8000):
            sys.exit("Port 8000 is occupied. Close the old API before retrying.")
        if start_local_worker.main(setup_only=True):
            return 1
        if not listening(3000):
            subprocess.run(
                ["node", "node_modules/next/dist/bin/next", "build", "--webpack"],
                cwd=ROOT / "frontend",
                check=True,
            )
        processes = []
        try:
            processes.append(
                subprocess.Popen(
                    [
                        str(PY),
                        "-m",
                        "uvicorn",
                        "codeverdict_api.main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "8000",
                        "--no-access-log",
                    ]
                )
            )
            if not listening(3000):
                processes.append(
                    subprocess.Popen(
                        [
                            "node",
                            "node_modules/next/dist/bin/next",
                            "start",
                            "--hostname",
                            "127.0.0.1",
                        ],
                        cwd=ROOT / "frontend",
                    )
                )
            for _ in range(60):
                if any(p.poll() is not None for p in processes):
                    sys.exit("Server exited during startup.")
                if listening(8000) and listening(3000):
                    response = client.get(URL + "/api/v1/ready")
                    if response.is_success and all(response.json().values()):
                        print(response.json())
                        break
                time.sleep(1)
            else:
                sys.exit("Check the API readiness endpoint and docker compose ps.")
            processes.append(subprocess.Popen([str(PY), "-m", "codeverdict_api.worker"]))
            print("Open", URL, "and sign in. Keep this terminal open.", flush=True)
            while all(p.poll() is None for p in processes):
                time.sleep(1)
            sys.exit("A service stopped. Check the output above.")
        finally:
            for p in reversed(processes):
                if p.poll() is None:
                    p.terminate()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
