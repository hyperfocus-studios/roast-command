# Self-hosting Roast Command

Run it on a home server, a NAS or a spare PC so the dashboard is always there. Two ways: Docker, or plain
Python. Roast Command speaks plain HTTP and is meant for your home network, so keep it off the internet
(see "Network and TLS").

Docker is the easiest way to run it. Each release publishes an image to `ghcr.io/hyperfocus-studios/roast-command`
(amd64 and arm64), and checks it by pulling it with no login on a clean machine and running the checks listed at the
end. The image runs the dashboard with typed readings, and the demo. Live radio probes need the Python install
instead, because the image has no `rtl_433`; that is tested on Windows 11 only (see "The live radio"). The quickstart below runs the published image; the
checkout steps build from your folder instead.

## With Docker (compose)

**Quickest, from a release (no clone).** In an empty folder (the two files are attached to every
[release](https://github.com/hyperfocus-studios/roast-command/releases/latest)):

```
curl -LO https://github.com/hyperfocus-studios/roast-command/releases/latest/download/compose.yaml
curl -LO https://github.com/hyperfocus-studios/roast-command/releases/latest/download/example.env
cp example.env .env        # then edit ROAST_KEY and TZ in .env
docker compose up -d
```

In Windows PowerShell 5.1, `curl` is another command: use `curl.exe -LO ...`, or download both files from the release page.

Put the output of `openssl rand -hex 16` in `ROAST_KEY`. If you leave it empty, the key changes on every restart
and the bookmark on your phone stops working.

This runs the published image. Open <http://localhost:8433/> to watch. To
start a cook, open `http://localhost:8433/?key=<your ROAST_KEY>`: the plain address is view-only.

**From a checkout** (to run the code in the folder):

```
git clone https://github.com/hyperfocus-studios/roast-command.git
cd roast-command
cp example.env .env        # then edit ROAST_KEY and TZ in .env
docker compose up -d --build
```

`ROAST_KEY` is the control key (see below). `TZ` is your own time zone
([list](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones)). Set it: the container otherwise runs
on UTC, so alert times are announced in UTC (a 2:23 PM Pacific pull as 10:23 PM) and a dinner finished at
8 PM on Dec 25 is recorded under Dec 26.

This is the mode with no hardware: you type readings in. For a simulated cook
instead, swap in the `--demo` line that is commented out in `compose.yaml` (it saves nothing to your cooks).

By default `compose.yaml` publishes the port on `127.0.0.1`, so only the machine itself can reach it. To use it
from your phone or TV, change the port line to the machine's LAN address, for example
`"192.168.1.20:8433:8433"`. Phones must be on the same Wi-Fi. The server answers to IP addresses, `localhost`, names without dots and names ending in `.local`,
`.lan`, `.home`, `.home.arpa` or `.internal`. If you reach it by a public domain name instead (for example through
Tailscale's `*.ts.net` names), it needs `--allow-host` first: see "Network and TLS". Do not use plain `"8433:8433"`: on Linux, Docker
publishes it on every interface and bypasses the `ufw` firewall.

Without compose:

```
docker build -t roast-command .
docker run -d --name roast -p 127.0.0.1:8433:8433 -v roast-data:/data -e TZ=America/Los_Angeles roast-command \
    --data /data/cooks --allow-sleep --key "your-key"
docker run --rm -p 127.0.0.1:8433:8433 roast-command --demo       # demo only
```

The image is Python 3.14 (slim), runs as a non-root user, and has a health check on `/api/state`. Its
arguments are the server's own (`docs/SERVER.md`): what you pass after the image name replaces the default
`--data /data/cooks --allow-sleep`. Without compose, pass your time zone with `-e TZ=...` as above.

## With plain Python

```
python -m pip install -r requirements.txt
python -m roastcmd.server --open                 # typed readings; opens Home in your browser
python -m roastcmd.server --host 127.0.0.1       # this machine only
```

Python 3.14 is what it is developed and tested on. Cooks go in `data/cooks/` in the checkout.

## The control key

Anyone with the view link sees the cook; the control key lets you change it. The server makes a new random key
on every start, unless you pass `--key`. In a container that means:

* With no `ROAST_KEY`, every restart (and every `docker compose up` that recreates the container) gives a new
  key, and the bookmark on your phone stops working. Read the new link in `docker compose logs`
  (`control: http://<this machine's address>:8433/?key=...`). The server cannot know the host's address from
  inside the container, so replace `<this machine's address>` with your host's address and its published port, and
  keep the `?key=`. To have the logs print a working link, put `ROAST_PUBLIC_URL=http://roast.home:8433` in `.env` (use the
  address you open in the browser). `compose.yaml` already passes it on, so leave `environment:` alone.
* With `ROAST_KEY` set in `.env`, the key stays the same (spaces at either end are dropped, and a blank one counts as
  not set). The key is then visible to anyone who can run
  `docker inspect` on the host (it shows environment variables; reading the key from a file instead would be a
  follow-up), and `.env` is in `.gitignore` and `.dockerignore`, so it is not committed or put in the image.
* Pick something long and random (`openssl rand -hex 16`). It also travels in the clear over HTTP.

## Where your data lives

Everything is in the Docker volume `roast-data`, mounted at `/data`:

| Path in the container | What |
|---|---|
| `/data/cooks/` | one folder per cook (readings, plan, notes) |
| `/data/radio/` | the radio log and probe assignments (live radio only) |
| `/data/probes.json` | your probe map (live radio only) |

Where the volume is on disk is the host's business (`docker volume inspect`). Use `docker compose down`, never
`down -v`, because `-v` deletes the volume with your cooks.

Cooks survive a restart or an update. A restarted server does not carry on a cook by itself: open the past
cooks page (`/cooks.html`) and resume it there.

* **Resume straight after any restart.** Alerts stop until you do.
* **Do not update or restart during a cook** for the same reason.
* `--resume` resumes the latest cook at start-up, but it exits with an error when there are no cooks yet, and
  under `restart: unless-stopped` that would loop. So compose does not use it. Add it by hand (after your
  first cook is saved) only if you want the latest cook picked up automatically.

### A folder instead of the volume

By default cooks are kept in a Docker named volume, `roast-data`. It needs nothing from you. If you would rather have
a folder you can see (`./data`), the container runs as user 10001, not as root, so on a Linux host a folder you made
as yourself is read-only to it and the server stops with `PermissionError: /data/cooks`. Make the folder first and give
it to that user (`-R` covers cooks already in it; Docker Desktop on macOS and Windows does not need the `chown`):

```
mkdir -p data && sudo chown -R 10001:10001 data
```

then change the volume line in `compose.yaml` to `- ./data:/data`. A checkout may already have a `data/` folder
(plain Python keeps its cooks in `data/cooks/`): `chown` it only if you want the container to use it. Cooks already in
the volume do not move to the folder, and the other way round. Keep the folder out of a synced cloud drive while a cook
is running.

## Backup and restore

Copy a cook with the app's own export, which checks the file on the way back in
(`docs/SERVER.md`, "Copying a cook to another machine"):

```
docker compose exec roast python -m roastcmd.archive export COOK_ID --data /data/cooks -o /data/cook-COOK_ID.zip
docker compose cp roast:/data/cook-COOK_ID.zip .
docker compose cp cook-COOK_ID.zip roast:/data/
docker compose exec roast python -m roastcmd.archive import /data/cook-COOK_ID.zip --data /data/cooks
```

The zip leaves out the raw radio log unless you add `--raw`. An import never replaces a cook; a taken id gets
a new one. In the container the command line needs `--data /data/cooks`, as above, because its default is a
folder inside the image. To back up everything at once, archive the volume, or your `./data` folder if you use one. Stop the server first (`docker compose stop`).

```
# the named volume (it is called roast-data exactly, so this is the one compose uses)
docker run --rm -v roast-data:/data -v "$PWD":/backup alpine tar czf /backup/roast-data.tgz -C /data .
# a ./data folder
docker run --rm -v "$PWD/data":/data -v "$PWD":/backup alpine tar czf /backup/roast-data.tgz -C /data .
```

Check the archive before you rely on it: `tar tzf roast-data.tgz` should list `./cooks/` and your cook folders, and
end without an error. Then start the server again (`docker compose start`).

### Restore everything

**A restore can lose cooks.** It overwrites every file that has the same name in the backup, so a cook you went on with
after the backup loses what was added since. Do the steps in order, in the folder that holds `compose.yaml` and
`roast-data.tgz`. On a new machine, run `docker compose up -d` once first (with `--build` in a checkout). If you use a
`./data` folder, write `-v "$PWD/data":/data` in place of `-v roast-data:/data` in every command below.

1. Stop the server, and keep it stopped until the last step. A running server can write to the files while you replace them.

   ```
   docker compose stop
   ```

2. Check that the backup is whole and lists the cooks you want back.

   ```
   tar tzf roast-data.tgz
   ```

3. Save what is there now, under another name, so you can go back. (The backup command above would replace
   `roast-data.tgz`, the backup you are about to restore.) Check this file the same way.

   ```
   docker run --rm -v roast-data:/data -v "$PWD":/backup alpine tar czf /backup/before-restore.tgz -C /data .
   tar tzf before-restore.tgz
   ```

4. Only if you want the backup and nothing else, empty the volume or folder. **This deletes every cook in it**, so do not
   run it until steps 2 and 3 have worked. Skip this step to keep the cooks that are not in the backup.

   ```
   docker run --rm -v roast-data:/data alpine find /data -mindepth 1 -delete
   ```

5. Put the backup back.

   ```
   docker run --rm -v roast-data:/data -v "$PWD":/backup alpine tar xzf /backup/roast-data.tgz -C /data
   ```

6. Start the server and check that your cooks are listed under Past cooks.

   ```
   docker compose start
   ```

The files keep their owner (user 10001), so nothing else is needed. To undo a restore, do steps 1, 4, 5 and 6 with
`before-restore.tgz` in step 5.

## Updating

With the published image (the tag in `compose.yaml` follows one minor version, for example `0.3`):

```
docker compose pull
docker compose up -d
```

Which tag you follow is your choice:

- `:0.3` (what `compose.yaml` names) follows the newest patch of that minor version: fixes, no new features.
- `:0.3.1` is exactly that release and never changes. Use it to stay put.
- `:latest` is the newest stable release of any line.
- `:0.4.0-rc.1` is a release candidate, for anyone who wants to test before the release. It never moves `:0.4` or `:latest`.

A release that turns out bad is withdrawn, not deleted: its notes say so at the top, and `:latest` and `:0.3` go back to
the last good image. An image you pinned by its full number keeps working, but do not stay on it.

If `docker compose pull` prints an error, stop there: `up -d` would go on with the old image you already have.
Fix the problem (network, registry) and pull again, or update from a checkout with `--build` as below.

Or from a checkout:

```
git pull
docker compose up -d --build
```

In a checkout, always add `--build`. Once an image is published, plain `docker compose up -d` runs the published
image named in `compose.yaml`, not the code in your folder.

Do not update during a cook. After an update, reload every open page (TV, laptop and phone): a page from before the update may
leave out notes and warnings, food-safety ones included.

The volume stays. After the update the key stays the same only if `ROAST_KEY` is set.

## Network and TLS

* Do not publish the port to the internet. There is no login, only the control key, and everything is plain
  HTTP.
* For access from outside the house, use a VPN or a mesh network (WireGuard, Tailscale) to your home
  network rather than opening a port.
* If you want HTTPS inside the house, put a reverse proxy that terminates TLS in front, and keep the container
  on `127.0.0.1` or a private Docker network so only the proxy can reach it. The proxy must forward WebSocket
  connections (the dashboard uses one) and must not cache `/api/` responses. Both are standard options in
  Caddy, nginx and Traefik; this repo ships no proxy configuration, and none was tested.
* The server checks the `Host` header of every request (`docs/SERVER.md`, "What the server refuses"). A proxy that
  you reach as `https://roast.example.com` must pass `Host` through unchanged (`proxy_set_header Host $http_host;` in
  nginx), and the server must be told the name, or it answers 421 with "Roast Command does not answer to the name
  'roast.example.com'" and the fix. Start it with `--allow-host roast.example.com` (repeatable, and `*.example.com`
  matches any name under that domain) or set `ROAST_ALLOWED_HOSTS=roast.example.com` (comma separated). In compose,
  put `ROAST_ALLOWED_HOSTS=roast.example.com` in `.env`: `compose.yaml` already passes it to the container, so do
  not add it under `environment:` again (a repeated key is an error). Use `$http_host`, not `$host`, in nginx: `$host` drops the
  port, so on any port other than 443 commands and live updates get a 403. A browser request or WebSocket whose `Origin` is not the
  same as its `Host` is refused with 403, which a proxy that rewrites `Host` can cause. Names a proxy reaches the
  container by inside Docker (the service name `roast`) have no dots, so pages load; but if the proxy sends
  `Host: roast`, commands and live updates get a 403 (the `Origin` is the public name), so pass the public name through.

## The live radio

Reading the probes needs an RTL-SDR dongle and `rtl_433` (`docs/RADIO_SETUP.md`).

* On a Linux host, the container can use the dongle through `devices:` (commented out in `compose.yaml`), but
  the image does not contain `rtl_433`: you would add it to the image yourself. This is not tested.
* On Windows and macOS, Docker Desktop cannot pass USB devices to a container. Run the server on the host with
  plain Python for live cooks, as the README describes.

## What is and is not tested

Every release is checked by Release verify before anyone is told to use it: it pulls the published image with no login on a
clean runner, checks that both platforms and the right tags are there, scans it, and runs the list below (health check and
non-root user, the pages, the refusals, a cook that survives a restart, export, a volume backup, the demo, the compose file
and a `./data` folder). That runs the amd64 image only. By hand, earlier: the image builds, starts as a non-root user, passes its health check, serves the pages, runs the demo,
and keeps cooks across a container restart (done with Docker 29 on macOS). The published v0.2.2 image on a Linux
server (amd64): start-up, typed cooks, restart and resume, export, the volume backup, the compose file with
`ROAST_ALLOWED_HOSTS`, a bind-mounted data folder, and the first-run steps above as written. An upgrade from a volume
made by 0.2.0 (built from its tag) or by 0.2.1 keeps the cook and can save to it. From another machine over
Tailscale, a `*.ts.net` name gets 421 until `ROAST_ALLOWED_HOSTS` names it, then 200. Not tested: the live radio in a
container, a reverse proxy, arm64 hardware, and the phone view on a home Wi-Fi network. Docker Desktop on Windows 11 (amd64) passed
`scripts/qa_docker.py` against the published `0.3` image. Live cooks
with real probes were tested on Windows 11 only.
