# syntax=docker/dockerfile:1
# The suite's shared PostgreSQL server (platform/compose.yaml): PostgreSQL 18 with every extension an app of the suite
# needs. platform/VERSIONS states their versions; change both together.
#
# Provenance: copied from OpenPapers' docker/postgres/Dockerfile (2026-12-26), the superset of the apps' images; this
# header and the labels differ. docker/postgres here stays OpenSuite's own standalone image. Keep them in step when a
# base image or an extension is bumped.
#
# VectorChord (`vchordrq` indexes) is the maintained fork https://github.com/pgsty/vchord; its docs install the release
# .deb into your own image: https://vchord.pgsty.com/docs/vchord/getting-started/installation/
# The .deb depends on the distribution's postgresql-18-pgvector, which this base does not register (it builds pgvector
# from source), so only the library and extension files are unpacked and copied.
#
# pg_textsearch (BM25) is https://github.com/timescale/pg_textsearch, PostgreSQL licence; its release .deb is unpacked
# the same way: https://github.com/timescale/pg_textsearch/blob/v1.6.1/README.md
#
# vchord and pg_textsearch must be preloaded (the compose file sets it); the sample configuration is edited too, so a
# plain `docker run` preloads them.
# No USER line: the entrypoint starts as root to own the data folder and then drops to postgres with gosu.
ARG BASE=pgvector/pgvector:0.8.7-pg18-trixie@sha256:ab49524d18df7200b74ac9a475e1db6297fc1eb57da4c214c63d10ecc4b754fa

FROM ${BASE} AS vchord
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ADD --checksum=sha256:35f311f4015b82d8f375dbb93bbe6137c75618a69bb08bfcc019226c182ed99d \
    https://github.com/pgsty/vchord/releases/download/1.5.0/postgresql-18-vchord_1.5.0-1_amd64.deb /tmp/vchord.deb
RUN mkdir /out \
    && dpkg-deb -x /tmp/vchord.deb /out \
    && test -f /out/usr/lib/postgresql/18/lib/vchord.so \
    && test -f /out/usr/share/postgresql/18/extension/vchord.control

FROM ${BASE} AS textsearch
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ADD --checksum=sha256:752454dbdd822042320ed8476d40b1607ef5ec8b3c38dcb869828eee603a4994 \
    https://github.com/timescale/pg_textsearch/releases/download/v1.6.1/pg-textsearch-v1.6.1-pg18-amd64.zip /tmp/textsearch.zip
# unzip lives in this stage only, never in the image, so its version is left to the base.
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install -y --no-install-recommends unzip \
    && rm -rf /var/lib/apt/lists/* \
    && unzip -j /tmp/textsearch.zip pg-textsearch-postgresql-18_1.6.1-1_amd64.deb -d /tmp \
    && mkdir /out \
    && dpkg-deb -x /tmp/pg-textsearch-postgresql-18_1.6.1-1_amd64.deb /out \
    && test -f /out/usr/lib/postgresql/18/lib/pg_textsearch.so \
    && test -f /out/usr/share/postgresql/18/extension/pg_textsearch--1.6.1.sql

# The base ships a gosu built with an old Go toolchain that fails the CVE gate (CVE-2025-68121). Rebuild
# the pinned release tag with a current Go, using the flags of gosu's own Dockerfile.
FROM golang:1.26-alpine@sha256:4d2cf55d41880773be5cf6ad35fbdd53d3555d44e476a7892594482eac973bbe AS gosu
ENV CGO_ENABLED=0 GOTOOLCHAIN=local
WORKDIR /src
SHELL ["/bin/ash", "-o", "pipefail", "-c"]
ADD --checksum=sha256:207a2045e890d3ca3326027c5f585733085960b401a49dbc00e3bb628c054cf8 \
    https://github.com/tianon/gosu/archive/refs/tags/1.20.tar.gz /tmp/gosu.tar.gz
RUN tar -xzf /tmp/gosu.tar.gz --strip-components=1 \
    && go build -trimpath -ldflags '-d -w' -buildvcs=false -o /out/gosu . \
    && /out/gosu nobody true

FROM ${BASE}
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
# Debian security fixes the pinned base predates. Packages from the PostgreSQL apt repository are held, so
# the server VectorChord was built for is not replaced. GnuPG only verified the base's own apt setup and
# nothing runs it, so it goes (with what only it needed) instead of carrying its CVEs.
RUN dpkg-query -W -f='${Package} ${Version}\n' | awk '$2 ~ /pgdg/ {print $1}' | xargs -r apt-mark hold \
    && apt-mark showhold | grep -qx postgresql-18 \
    && apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get purge -y --auto-remove gnupg dirmngr gpg gpg-agent gpgsm gpgconf gnupg-l10n \
    && rm -rf /var/lib/apt/lists/*
COPY --from=gosu /out/gosu /usr/local/bin/gosu
COPY --from=vchord /out/usr/lib/postgresql/18/lib/ /usr/lib/postgresql/18/lib/
COPY --from=vchord /out/usr/share/postgresql/18/extension/ /usr/share/postgresql/18/extension/
COPY --from=textsearch /out/usr/lib/postgresql/18/lib/ /usr/lib/postgresql/18/lib/
COPY --from=textsearch /out/usr/share/postgresql/18/extension/ /usr/share/postgresql/18/extension/
# The PostgreSQL licence asks for its notice in every copy; the .deb carries none.
ADD --chmod=644 --checksum=sha256:d33de21a123ce25b41722a5d10750984cb9c844c4d9b01add9e1b31f3ff452e5 \
    https://raw.githubusercontent.com/timescale/pg_textsearch/v1.6.1/LICENSE /usr/share/doc/pg_textsearch/LICENSE
ADD --chmod=644 --checksum=sha256:ff70cf4336c579957368a71c6b6b66ee8954011deef2b3d2c7a11f931080851d \
    https://raw.githubusercontent.com/timescale/pg_textsearch/v1.6.1/NOTICE /usr/share/doc/pg_textsearch/NOTICE
RUN sed -i "s/^#shared_preload_libraries = ''/shared_preload_libraries = 'vchord,pg_textsearch'/" \
        /usr/share/postgresql/postgresql.conf.sample \
    && grep -q "^shared_preload_libraries = 'vchord,pg_textsearch'" /usr/share/postgresql/postgresql.conf.sample
# Scratch of the backup job's restore test (compose.yaml). It runs as the host's user, and a new named volume takes
# the mode of the folder it covers.
RUN install -d -m 1777 /verify
ARG VERSION=dev
LABEL org.opencontainers.image.title="opensuite-platform-postgres" \
      org.opencontainers.image.description="PostgreSQL 18 with pgvector 0.8.7, VectorChord 1.5.0 and pg_textsearch 1.6.1" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.source="https://github.com/davidamacey/OpenSuite" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
