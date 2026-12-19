"""Exercise an actual desktop sidecar with isolated data and no mail credentials."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urljoin
import urllib.error
import urllib.request


def smoke(program: list[str]) -> None:
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as directory:
        env = {k: v for k, v in os.environ.items() if k in {
            "PATH", "SystemRoot", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"
        }}
        env.update(HOME=directory, USERPROFILE=directory, INBOX_DATA_DIR=directory)
        result = subprocess.run(
            [*program, "--check-components"], cwd=root, env=env,
            text=True, stdout=subprocess.PIPE, timeout=120, check=True,
        )
        assert json.loads(result.stdout)["type"] == "verified"
        with subprocess.Popen(
            program, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env=env, text=True, encoding="utf-8",
        ) as proc, ThreadPoolExecutor(max_workers=1) as reader:
            def read_event(timeout=120):
                line = reader.submit(proc.stdout.readline).result(timeout=timeout)
                if not line:
                    raise RuntimeError("Desktop sidecar exited without responding")
                return json.loads(line)

            def fetch(url, **kwargs):
                req = urllib.request.Request(url, **kwargs)
                with client.open(req, timeout=10) as response:
                    return response.read()

            try:
                ready = read_event()
                assert ready["type"] == "ready"
                url = ready["url"]
                assert url.startswith("http://127.0.0.1:")
                cookies = CookieJar()
                client = urllib.request.build_opener(
                    urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(cookies)
                )
                accounts = urljoin(url, "/api/auth/accounts")
                try:
                    fetch(accounts)
                except urllib.error.HTTPError as error:
                    assert error.code == 403
                else:
                    raise AssertionError("Mail API accessible before desktop handoff")
                html = fetch(url).decode("utf-8")
                assert html == fetch(urljoin(url, "/")).decode("utf-8")
                assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
                assert assets and all(fetch(urljoin(url, path)) for path in assets)
                assert json.loads(fetch(urljoin(url, "/api/health")))["status"] == "ok"
                try:
                    fetch(accounts)
                except urllib.error.HTTPError as error:
                    assert error.code == 401
                else:
                    raise AssertionError("Desktop cookie must not replace account authentication")
                fetch(
                    urljoin(url, "/api/desktop/notify"),
                    data=b'{"title": "Test", "body": "Sample task"}',
                    headers={"Content-Type": "application/json"},
                )
                assert read_event(5)["type"] == "notify"
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise
            assert proc.returncode == 0
    print("Passed: launch, access guard, session, dashboard assets, account API, notification pipe, shutdown.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sidecar", type=Path, nargs="?", help="path to packaged backend")
    options = parser.parse_args()
    smoke([str(options.sidecar.resolve())] if options.sidecar else [sys.executable, "-m", "desktop.backend"])
