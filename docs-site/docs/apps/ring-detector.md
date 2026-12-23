---
sidebar_position: 4
---

# Ring Detector

OpenRingDetector is the household's camera event app. Indexed: every visit (a named person or
vehicle, which camera, when it arrived and left, and the visit's note) and every camera event
(camera, names, what was seen, alerts, the description and the time). That answers questions such as
"when was the housekeeper at the cabin?".

One moment is one result. An event whose named people and vehicles were all on a visit at its time
is part of that visit, not a result of its own: the visit carries its names, alerts, things seen and
description. Events without a name, or outside every visit, are results of their own.

## One-time setup

1. In the ring detector's `.env`, set `READ_TOKEN` to a long random value and restart it. This
   token can only read.
2. Copy the ring detector's read token into `secrets/ring_read_token`
   ([secrets](../getting-started/secrets.md)):

   ```bash
   (umask 077 && cat > secrets/ring_read_token)   # paste the token, press Enter, then Ctrl-D
   ```

3. Put the ring detector's API on the shared network, where it answers as `ring-detector-api`
   (its `docker-compose.openwebui.yml` does this). If it is elsewhere, set `OPENSUITE_RING_URL`;
   the host name must be one the ring detector allows (its `ALLOWED_HOSTS`).
4. Set `OPENSUITE_RING_PLACE` to what you call the place, such as `the cabin`. Without it only the
   camera names say where.
5. If `.env` has its own `OPENSUITE_ENABLED_PRODUCERS`, add `ring-detector` to it.
6. Recreate the containers: `docker compose up -d --build`.

While `secrets/ring_read_token` is missing the ring detector is not read, and nothing else is
affected.

## How it behaves

- **Open** goes to the visit's or event's page in the ring detector's web app, at the port of the
  `ring-detector` entry in the list of apps. That page must be reachable from your browser.
- Thumbnails are the event's picture, or for a visit that of its arrival, departure or first clip. There is no player in the
  preview: clips need the token, which a browser's player cannot send.
- Dates and times in the indexed words are on the ring detector's own clock (its time zone).
- Changing `OPENSUITE_RING_PLACE` indexes everything from the ring detector again.
- [Ask](../using/ask.md) is also told the place with each ring moment, so a question can name it
  even while the indexing is still catching up.
- Events the ring detector cleans up leave the index at the next pass.
- The cameras and their newest pictures are not indexed: they are read from the detector when a
  search or question asks for them, and passed on through OpenSuite. A picture is the newest there
  is (a clip's poster or the last snapshot); OpenSuite never asks a camera to take one.

## Settings

`OPENSUITE_RING_URL`, `OPENSUITE_RING_PLACE`, `OPENSUITE_RING_TIMEOUT_S`, `OPENSUITE_RING_MAX_RPS`
([reference](../reference/configuration.md)).
