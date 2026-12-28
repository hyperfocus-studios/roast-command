#!/usr/bin/env python3
"""Docker smoke test: the first-run checks of the release check list (CONTRIBUTING.md), automated.

    python scripts/qa_docker.py                build the image from this checkout and test it (what CI does)
    python scripts/qa_docker.py IMAGE          test an image by name, for example a release candidate:
        python scripts/qa_docker.py ghcr.io/hyperfocus-studios/roast-command:0.2.2-rc.1

It needs docker and Python only. It uses its own container, volume and compose project names (roast-smoke-<pid>) and
free ports, and removes them (and the image it built) when it ends. It never touches the volume `roast-data`: the
compose file it tests is a copy with its own volume name, and the script stops if that name is still in the copy.
Checks: health and user, the pages, the host/origin/key refusals, a typed cook that survives a restart, export, a
volume backup, the demo, the compose file with ROAST_ALLOWED_HOSTS from .env, and a ./data folder owned for the
container user. The exit code is 0 only when every check passed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
P = f"roast-smoke-{os.getpid()}"
KEY = f"smoke-key-{os.getpid()}"
FAILS: list[str] = []
REAL_VOLUME = "roast-data"      # a person's cooks: never test against it


def docker(*args: str, check: bool = False, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    if check and result.returncode:
        raise SystemExit(f"docker {' '.join(args[:3])} failed: {result.stderr.strip()[-300:]}")
    return result


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(url: str, method: str = "GET", headers: dict[str, str] | None = None, body: object = None) -> tuple[int, str]:
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return 0, str(e)


def jget(text: str, path: str) -> object:
    try:
        value: object = json.loads(text)
        for part in path.split("."):
            value = value[part]  # type: ignore[index]
        return value
    except (ValueError, KeyError, TypeError):
        return None


def ok(what: str) -> None:
    print(f"  ok    {what}")


def bad(what: str) -> None:
    print(f"  FAIL  {what}")
    FAILS.append(what)


def expect(what: str, got: object, want: object) -> None:
    if got == want:
        ok(what)
    else:
        bad(f"{what} (wanted {want!r}, got {got!r})")


def wait_healthy(name: str, seconds: int = 90) -> bool:
    for _ in range(seconds):
        if docker("inspect", "-f", "{{.State.Health.Status}}", name).stdout.strip() == "healthy":
            return True
        time.sleep(1)
    return False


def compose_copy(image: str, port: int, volume: str) -> str:
    """compose.yaml as shipped, with only the host port, the image and the volume name changed. The volume is
    fixed as roast-data in the real file, which would be someone's real cooks. Stops if that name is left in it."""
    out = []
    for line in (ROOT / "compose.yaml").read_text(encoding="utf-8").splitlines():
        if not line.lstrip().startswith("#"):
            if re.match(r"\s*build:\s*\.\s*$", line):
                continue
            line = line.replace("127.0.0.1:8433:8433", f"127.0.0.1:{port}:8433").replace(REAL_VOLUME, volume)
            line = re.sub(r"^(\s*image:).*$", rf"\1 {image}", line)
        out.append(line)
    text = "\n".join(out) + "\n"
    if any(REAL_VOLUME in ln for ln in text.splitlines() if not ln.lstrip().startswith("#")):
        raise SystemExit(f"refusing to go on: the compose copy still names the volume {REAL_VOLUME} (someone's real cooks)")
    return text


def run(image_arg: str) -> None:
    work = Path(tempfile.mkdtemp(prefix=f"{P}-"))
    built = ""
    image = image_arg
    try:
        if image:
            if docker("pull", image).returncode:
                if docker("image", "inspect", image).returncode:
                    raise SystemExit(f"cannot pull {image} and there is no local copy")
                print(f"  note  cannot pull {image}; testing the copy on this machine")
        else:
            print("building the image from this checkout")
            built = f"roast-smoke:{os.getpid()}"
            if docker("build", "-q", "-t", built, str(ROOT)).returncode:
                raise SystemExit("the image does not build")
            image = built
        dinner = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=18, minute=30, second=0, microsecond=0)
        cook = {"roast": {"weight_lb": 9, "length_in": 9, "girth_in": 19, "ribs": 4, "start_temp_f": 38},
                "plan": {"dinner_time": dinner.isoformat()}, "label": "smoke"}
        keyed = {"X-Roast-Key": KEY, "Content-Type": "application/json"}

        print("1. starts, healthy, not root")
        port = free_port()
        url = f"http://127.0.0.1:{port}"
        docker("run", "-d", "--name", P, "-p", f"127.0.0.1:{port}:8433", "-v", f"{P}-data:/data", "-e", f"ROAST_KEY={KEY}",
               "-e", "TZ=UTC", image, check=True)
        if wait_healthy(P):
            ok("healthy within 90 s")
        else:
            bad("never became healthy")
            print(docker("logs", P).stdout[-1500:])
        expect("runs as user 10001", docker("exec", P, "id", "-u").stdout.strip(), "10001")
        logs = docker("logs", P)
        (ok if "<this machine's address>" in logs.stdout + logs.stderr else bad)("logs print the address placeholder")

        print("2. pages and refusals")
        for page in ("/", "/setup.html", "/cooks.html", "/faq.html", "/api/state"):
            expect(f"GET {page}", http(url + page)[0], 200)
        expect("the cooking stories are in the image", '"good_outcome"' in http(url + "/api/stories")[1], True)
        expect("an unknown Host gets 421", http(url + "/", headers={"Host": "evil.example.com"})[0], 421)
        expect("POST without the key gets 403", http(url + "/api/cook", "POST", {"Content-Type": "application/json"}, cook)[0], 403)
        expect("POST with a wrong key gets 403", http(url + "/api/cook", "POST", {**keyed, "X-Roast-Key": "wrong"}, cook)[0], 403)
        expect("a cross-origin POST with the right key gets 403",
               http(url + "/api/cook", "POST", {**keyed, "Origin": "http://evil.example.com"}, cook)[0], 403)

        print("3. a typed cook, a restart, resume, export, backup")
        cook_id = jget(http(url + "/api/cook", "POST", keyed, cook)[1], "cook_id")
        if cook_id:
            ok(f"cook started ({cook_id})")
        else:
            bad("cook did not start")
        reading = {"cmd": "reading", "args": {"probe": "m", "temp_f": 39}, "t": None}
        expect("a typed reading is accepted", jget(http(url + "/api/command", "POST", keyed, reading)[1], "ok"), True)
        docker("restart", P)
        (ok if wait_healthy(P) else bad)("healthy again after a restart")
        resumed = http(url + "/api/cook/resume", "POST", keyed, {"cook_id": cook_id})[1]
        expect("the cook resumes after the restart", jget(resumed, "ok"), True)
        active = jget(http(url + "/api/state")[1], "cook_id")
        expect("the cook is the active one", bool(cook_id) and active == cook_id, True)
        expect("export gives a file", http(f"{url}/api/cooks/{cook_id}/export", headers=keyed)[0], 200)
        docker("run", "--rm", "--user", "0", "--entrypoint", "tar", "-v", f"{P}-data:/data", "-v", f"{work}:/backup",
               image, "czf", "/backup/data.tgz", "-C", "/data", ".")
        try:
            with tarfile.open(work / "data.tgz") as tar:
                names = [n.lstrip("./") for n in tar.getnames()]
            (ok if any(n.startswith("cooks") for n in names) else bad)("a volume backup lists ./cooks/")
        except (OSError, tarfile.TarError):
            bad("the volume backup could not be read")
        docker("rm", "-f", "-v", P)

        print("4. the demo")
        dport = free_port()
        docker("run", "-d", "--name", f"{P}-demo", "-p", f"127.0.0.1:{dport}:8433", image, "--demo", "--loop", check=True)
        (ok if wait_healthy(f"{P}-demo") else bad)("demo is healthy")
        expect("demo state says demo mode", jget(http(f"http://127.0.0.1:{dport}/api/state")[1], "mode"), "demo")
        docker("rm", "-f", "-v", f"{P}-demo")

        print("5. the compose file, with ROAST_ALLOWED_HOSTS from .env")
        cport = free_port()
        (work / "compose.yaml").write_text(compose_copy(image, cport, f"{P}-compose-data"), encoding="utf-8")
        (work / ".env").write_text((ROOT / "example.env").read_text(encoding="utf-8")
                                   + f"\nROAST_KEY={KEY}\nTZ=UTC\nROAST_ALLOWED_HOSTS=smoke.example.com\n", encoding="utf-8")
        up = docker("compose", "-p", f"{P}-c", "up", "-d", cwd=work)
        (ok if up.returncode == 0 else bad)("docker compose up")
        cid = docker("compose", "-p", f"{P}-c", "ps", "-q", "roast", cwd=work).stdout.strip().splitlines()
        cid_one = cid[0] if cid else ""
        if cid_one and wait_healthy(cid_one):
            ok("compose service healthy")
        else:
            bad("compose service not healthy")
        expect("the compose container runs the image under test",
               docker("inspect", "-f", "{{.Config.Image}}", cid_one).stdout.strip() if cid_one else "", image)
        curl = f"http://127.0.0.1:{cport}"
        expect("a name from ROAST_ALLOWED_HOSTS is answered", http(curl + "/", headers={"Host": "smoke.example.com"})[0], 200)
        expect("a local .home name is answered", http(curl + "/", headers={"Host": "roast.home"})[0], 200)
        expect("another public name gets 421", http(curl + "/", headers={"Host": "other.example.com"})[0], 421)
        docker("compose", "-p", f"{P}-c", "down", "-v", cwd=work)

        print("6. a ./data folder, owned for the container user")
        folder = work / "data"
        folder.mkdir()
        docker("run", "--rm", "--user", "0", "--entrypoint", "chown", "-v", f"{folder}:/data", image, "10001:10001", "/data")
        fport = free_port()
        docker("run", "-d", "--name", f"{P}-folder", "-p", f"127.0.0.1:{fport}:8433", "-v", f"{folder}:/data",
               "-e", f"ROAST_KEY={KEY}", image, check=True)
        if wait_healthy(f"{P}-folder"):
            ok("healthy on a bind-mounted folder")
        else:
            bad("not healthy on a folder")
            print(docker("logs", f"{P}-folder").stdout[-600:])
        started = http(f"http://127.0.0.1:{fport}/api/cook", "POST", keyed, cook)[1]
        expect("a cook can be saved to the folder", jget(started, "ok"), True)
        docker("rm", "-f", "-v", f"{P}-folder")
    finally:
        for name in (P, f"{P}-demo", f"{P}-folder"):
            docker("rm", "-f", "-v", name)
        if (work / "compose.yaml").exists():
            docker("compose", "-p", f"{P}-c", "down", "-v", cwd=work)
        docker("volume", "rm", f"{P}-data", f"{P}-compose-data")
        if (work / "data").exists() and image:   # files owned by the container's user: remove them through the image, last
            docker("run", "--rm", "--user", "0", "--entrypoint", "rm", "-v", f"{work}:/w", image, "-rf", "/w/data")
        if built:
            docker("rmi", built)
        shutil.rmtree(work, ignore_errors=True)


def main(argv: list[str]) -> int:
    if len(argv) > 1 or (argv and argv[0].startswith("-")):
        print(__doc__)
        return 2
    if shutil.which("docker") is None:
        print("docker was not found")
        return 2
    try:
        run(argv[0] if argv else "")
    except SystemExit as e:
        print(e if isinstance(e.code, str) or e.code is None else f"stopped ({e.code})")
        return 1
    print()
    print("all checks passed" if not FAILS else f"{len(FAILS)} check(s) failed")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
