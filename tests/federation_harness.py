"""Two real Auralith instances on loopback, for federation end-to-end tests.

Federation has to be proven between two servers, not two ``TestClient`` objects
sharing one database, so this starts two uvicorn processes with their own data
directory, SQLite database, storage, media secret and instance identity. Nothing
leaves the machine and no deployment bandwidth is used.

The instances run with ``AURALITH_ENV=development`` and the loopback test flags,
which is the only configuration where plain HTTP to ``127.0.0.1:<port>`` is
accepted; their URLs are listed host by host, so nothing else becomes reachable.
"""

import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OWNER_USERNAME = "owner"
OWNER_PASSWORD = "FederationLive12345!"
START_TIMEOUT_SECONDS = 45
LOG_TAIL_CHARS = 4000
# Low enough that a test can fill the table with a handful of fake instances.
MAX_INSTANCES = 3
# Long enough that a revocation test never races the expiry, short enough that
# the expiry test can wait it out.
AUDIO_GRANT_TTL_SECONDS = 10


class HarnessError(RuntimeError):
    """One of the two test instances did not start or did not answer."""


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _log_tail(path: Path) -> str:
    try:
        return path.read_text(errors="replace")[-LOG_TAIL_CHARS:]
    except OSError:
        return "(no server log)"


def _apply_schema(env: dict[str, str]) -> None:
    """Create this instance's database with the real migrations."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(PROJECT_ROOT / "alembic.ini"),
            "upgrade",
            "head",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise HarnessError(
            "Could not migrate the test instance database:\n"
            + (result.stderr or result.stdout)[-LOG_TAIL_CHARS:]
        )


def _wait_for_health(instance: "Instance") -> None:
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if instance.process.poll() is not None:
            raise HarnessError(
                f"{instance.name} exited with code {instance.process.returncode}:\n"
                + _log_tail(instance.log_path)
            )
        try:
            response = httpx.get(instance.base_url + "/api/health", timeout=1.0)
        except httpx.HTTPError:
            time.sleep(0.2)
            continue
        if response.status_code == 200:
            return
        time.sleep(0.2)
    raise HarnessError(
        f"{instance.name} did not become healthy in {START_TIMEOUT_SECONDS}s:\n"
        + _log_tail(instance.log_path)
    )


class StrangerServer:
    """A fake federation instance that can claim any id, for abuse tests.

    Discovery is served from ``/<id>/.well-known/auralith`` and the requested id is
    echoed back, so one process can impersonate as many instances as a test needs.
    Its verify endpoint answers 200, which is all the receiving instance checks, so
    the fake rows even look verified: the table ceiling must hold anyway.
    """

    def __init__(self):
        self.port = free_port()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), self._handler())
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def url(self, instance_id: str) -> str:
        return f"http://127.0.0.1:{self.port}/{instance_id}"

    def pair_payload(self, instance_id: str, secret: str | None = None) -> dict:
        from apps.api.infrastructure.federation import signing

        shared = secret or ("s" * 40)
        timestamp = int(time.time())
        nonce = secrets.token_urlsafe(18)
        base_url = self.url(instance_id)
        return {
            "instance_id": instance_id,
            "base_url": base_url,
            "name": "Stranger",
            "secret": shared,
            "timestamp": timestamp,
            "nonce": nonce,
            "proof": signing.pairing_proof(
                shared, instance_id, base_url, timestamp, nonce
            ),
        }

    def _handler(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def _send(self, status: int, payload: dict | None = None) -> None:
                body = json.dumps(payload or {}).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                parts = [part for part in self.path.split("/") if part]
                if len(parts) >= 3 and parts[-2:] == [".well-known", "auralith"]:
                    self._send(
                        200,
                        {
                            "protocol": 2,
                            "instance_id": parts[0],
                            "name": "Stranger",
                            "federation": True,
                            "features": ["signed-requests"],
                        },
                    )
                    return
                self._send(404, {"detail": "Not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                self._send(200, {"ok": True})

        return Handler

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


@dataclass
class Instance:
    """One running Auralith server plus a client already signed in as its owner."""

    name: str
    port: int
    base_url: str
    data_dir: Path
    log_path: Path
    process: subprocess.Popen | None
    client: httpx.Client
    token: str = ""

    @property
    def api(self) -> httpx.Client:
        return self.client

    def get(self, path: str, **kwargs) -> httpx.Response:
        return self.client.get(path, **kwargs)

    def post(self, path: str, **kwargs) -> httpx.Response:
        return self.client.post(path, **kwargs)

    def delete(self, path: str, **kwargs) -> httpx.Response:
        return self.client.delete(path, **kwargs)

    @property
    def instance_id(self) -> str:
        return str(self.get("/api/federation").json()["instance_id"])

    def remote_secret(self, instance_id: str) -> str:
        """The shared secret this instance stored for a peer, read from its own DB."""
        database = self.data_dir / "instance.db"
        with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
            row = connection.execute(
                "SELECT secret FROM remote_instances WHERE instance_id = ?",
                (instance_id,),
            ).fetchone()
        if not row or not row[0]:
            raise HarnessError(f"{self.name} has no secret for instance {instance_id}")
        return str(row[0])


class Cluster:
    """Two instances that can discover and pair with each other."""

    def __init__(self, root: Path):
        self.root = root
        self.instances: list[Instance] = []
        self.stranger: StrangerServer | None = None
        self.hosts = ""

    def __enter__(self) -> "Cluster":
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.stop()

    def start(self) -> None:
        first, second = free_port(), free_port()
        while second == first:
            second = free_port()
        ports = {"alpha": first, "bravo": second}
        self.stranger = StrangerServer()
        self.hosts = ",".join(
            [f"127.0.0.1:{port}" for port in ports.values()]
            + [f"127.0.0.1:{self.stranger.port}"]
        )
        for name, port in ports.items():
            self.instances.append(self._start_instance(name, port, self.hosts))

    def _environment(self, name: str, port: int, hosts: str) -> tuple[dict, Path, Path]:
        data_dir = self.root / name
        data_dir.mkdir(parents=True, exist_ok=True)
        base_url = f"http://127.0.0.1:{port}"
        env = os.environ.copy()
        for stale in ("AURALITH_STORAGE_PROVIDERS", "AURALITH_DB_STANDBY_URL"):
            env.pop(stale, None)
        env.update(
            {
                "AURALITH_ENV": "development",
                "AURALITH_DATA_DIR": str(data_dir),
                "AURALITH_STORAGE_DIR": str(data_dir / "music"),
                "AURALITH_DB_URL": f"sqlite:///{data_dir / 'instance.db'}",
                "AURALITH_DB_MIRROR_INTERVAL_SECONDS": "0",
                # Retry a lost federation delivery quickly, so a test need not wait
                # for the production interval.
                "AURALITH_FEDERATION_OUTBOX_INTERVAL_SECONDS": "1",
                "AURALITH_STORAGE_PROVIDER": "local",
                "AURALITH_OWNER_USERNAME": OWNER_USERNAME,
                "AURALITH_OWNER_PASSWORD": OWNER_PASSWORD,
                "AURALITH_RESET_OWNER_PASSWORD": "false",
                "AURALITH_FEDERATION_ENABLED": "true",
                "AURALITH_FEDERATION_TEST_LOOPBACK": "true",
                "AURALITH_FEDERATION_TEST_HOSTS": hosts,
                "AURALITH_FEDERATION_MAX_INSTANCES": str(MAX_INSTANCES),
                # Every test talks from 127.0.0.1, so the production ceiling of 10
                # pairing requests per minute would be shared by the whole module.
                "AURALITH_FEDERATION_PAIR_LIMIT_PER_MINUTE": "1000",
                # The abuse test churns fake requests from the same loopback
                # address as the real instances; keep the queue from replacing the
                # legitimate request while the test floods it.
                "AURALITH_FEDERATION_MAX_PENDING": "200",
                "AURALITH_FEDERATION_MAX_PENDING_PER_ADDRESS": "200",
                # Audio grants must be short here so expiry is testable; the
                # rate limit is raised so the whole module shares one window.
                "AURALITH_FEDERATION_AUDIO_GRANT_TTL_SECONDS": str(
                    AUDIO_GRANT_TTL_SECONDS
                ),
                "AURALITH_FEDERATION_AUDIO_GRANT_LIMIT_PER_MINUTE": "1000",
                # Every test talks from 127.0.0.1, so the per-address API ceiling
                # would otherwise be shared by the whole module.
                "AURALITH_RATE_LIMIT_PER_MINUTE": "100000",
                # Signed calls are also limited per peer; the module makes many.
                "AURALITH_FEDERATION_REQUEST_LIMIT_PER_MINUTE": "100000",
                "AURALITH_PUBLIC_URL": base_url,
                "AURALITH_INSTANCE_NAME": f"Auralith {name}",
                "AURALITH_MEDIA_SECRET": secrets.token_urlsafe(48),
                "AURALITH_COOKIE_SECURE": "false",
                "AURALITH_ALLOW_INSECURE_COOKIES": "true",
                "AURALITH_COOKIE_SAMESITE": "lax",
                "AURALITH_ALLOW_VERCEL_ORIGINS": "false",
                "AURALITH_CORS_ORIGINS": base_url,
            }
        )
        return env, data_dir, data_dir / "server.log"

    def _start_instance(self, name: str, port: int, hosts: str) -> Instance:
        env, data_dir, log_path = self._environment(name, port, hosts)
        _apply_schema(env)
        instance = Instance(
            name=name,
            port=port,
            base_url=f"http://127.0.0.1:{port}",
            data_dir=data_dir,
            log_path=log_path,
            process=None,
            client=httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                timeout=10.0,
                follow_redirects=False,
            ),
        )
        self._spawn(instance)
        return instance

    def _instance(self, name: str) -> Instance:
        return next(instance for instance in self.instances if instance.name == name)

    def _spawn(self, instance: Instance) -> None:
        """Start (or restart) one instance over its existing data directory."""
        env, _, _ = self._environment(instance.name, instance.port, self.hosts)
        instance.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "apps.api.app:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(instance.port),
                "--log-level",
                "warning",
            ],
            cwd=PROJECT_ROOT,
            env=env,
            stdout=instance.log_path.open("a"),
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        instance.client = httpx.Client(
            base_url=instance.base_url,
            timeout=10.0,
            follow_redirects=False,
        )
        try:
            _wait_for_health(instance)
            self._login(instance)
        except Exception:
            self._stop_process(instance)
            raise

    def stop_instance(self, name: str) -> None:
        """Stop one instance, as an outage would, keeping its data on disk."""
        self._stop_process(self._instance(name))

    def restart(self, name: str) -> None:
        """Bring a previously stopped instance back on the same port and data."""
        self._spawn(self._instance(name))

    @staticmethod
    def _login(instance: Instance) -> None:
        response = instance.client.post(
            "/api/auth/login",
            json={"username": OWNER_USERNAME, "password": OWNER_PASSWORD},
        )
        if response.status_code != 200:
            raise HarnessError(
                f"Could not sign in to {instance.name}: HTTP {response.status_code} "
                f"{response.text[:500]}"
            )
        instance.token = str(response.json()["token"])
        instance.client.headers["Authorization"] = f"Bearer {instance.token}"

    def reset(self) -> None:
        """Federated mode and no peers, whatever a previous test left behind."""
        for instance in self.instances:
            self._clear_outbox(instance)
            try:
                instance.post("/api/federation/settings", json={"mode": "federated"})
                for _ in range(MAX_INSTANCES + 5):
                    peers = instance.get("/api/federation").json()["instances"]
                    if not peers:
                        break
                    instance.delete(
                        f"/api/federation/instances/{peers[0]['instance_id']}"
                    )
                for _ in range(200):
                    pending = instance.get("/api/federation/requests").json()["requests"]
                    if not pending:
                        break
                    instance.delete(
                        f"/api/federation/requests/{pending[0]['instance_id']}"
                    )
            except (httpx.HTTPError, KeyError, ValueError):
                # A test that stopped an instance on purpose: nothing to clean.
                continue

    @staticmethod
    def _clear_outbox(instance: Instance) -> None:
        """Drop deliveries a previous test left behind, even if it stopped the peer."""
        try:
            with sqlite3.connect(instance.data_dir / "instance.db", timeout=10) as db:
                db.execute("DELETE FROM federation_outbox")
        except sqlite3.Error:
            # An older schema without the table has nothing to clear.
            pass

    @staticmethod
    def _stop_process(instance: Instance) -> None:
        if instance.process is not None and instance.process.poll() is None:
            instance.process.terminate()
            try:
                instance.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                instance.process.kill()
                instance.process.wait(timeout=10)
        instance.process = None
        instance.client.close()

    def stop(self) -> None:
        for instance in self.instances:
            self._stop_process(instance)
        self.instances.clear()
        if self.stranger is not None:
            self.stranger.stop()
            self.stranger = None


def signed_post(
    instance: Instance,
    path: str,
    secret: str,
    sender_id: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    """POST to an instance with federation headers, as a peer would."""
    from apps.api.infrastructure.federation import signing

    body = json.dumps(payload or {}).encode("utf-8")
    if headers is None:
        headers = signing.signature_headers(secret, sender_id, "POST", path, body)
    return instance.client.post(
        path,
        content=body,
        headers={**headers, "Content-Type": "application/json"},
    )
