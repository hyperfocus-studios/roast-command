# Roast Command in a container. See docs/SELF_HOSTING.md.
# Python 3.14 is what the project is developed and tested on.
FROM python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0

ENV ROAST_IN_CONTAINER=1 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1

WORKDIR /app

# Runtime packages only: pytest, pytest-xdist and httpx are for the tests. requirements.txt stays the one list CI pins.
COPY requirements.txt .
RUN grep -viE '^(pytest|pytest-xdist|httpx)==' requirements.txt > /tmp/runtime.txt \
    && python -m pip install -r /tmp/runtime.txt \
    && rm /tmp/runtime.txt

COPY roastcmd ./roastcmd
COPY web ./web
COPY assets ./assets
# The simulations on the setup page read the stories.
COPY scenarios/stories ./scenarios/stories
COPY LICENSE THIRD-PARTY-NOTICES.md ./

# The commit this image is built from and, for a build made by hand, a tag (both empty for a build that is not a release).
# The release workflow sets only the commit: a release is the image of its candidate, so the image cannot know which tag
# it will end up with, but it always knows its commit. The "Source and license" link in Settings opens the tag if there
# is one, else the commit; without either it opens SOURCE_URL as written.
ARG ROAST_SOURCE_TAG=""
ARG ROAST_SOURCE_COMMIT=""
ENV ROAST_SOURCE_TAG=$ROAST_SOURCE_TAG ROAST_SOURCE_COMMIT=$ROAST_SOURCE_COMMIT

# Cooks live in /data/cooks (the radio log and probe map sit next to it in /data). Mount a volume there.
RUN useradd --system --uid 10001 --home-dir /app roast \
    && mkdir -p /data/cooks && chown -R roast /data
USER roast
VOLUME /data

EXPOSE 8433
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8433/api/state', timeout=4)"]

# Typed readings, no hardware. For a simulated cook add --demo (replacing the default argument below keeps
# the demo out of /data). The server listens on all interfaces inside the container; publish the port on a
# narrower address if you want to (see compose.yaml).
ENTRYPOINT ["python", "-m", "roastcmd.server"]
CMD ["--data", "/data/cooks", "--allow-sleep"]
