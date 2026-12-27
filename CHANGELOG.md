# Changelog

All notable changes to this project are written here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- Ask failed before its first word when the moments found held an OpenPapers document: the model's block header had no name for it. Every producer now has one (tested), a document's block carries no time, and the rules name documents (prompt version 5).

### Added

- An optional shared database server for installs that run several apps of the suite
  (`platform/`): PostgreSQL 18 with VectorChord and pg_textsearch, its own compose project with no
  published port. `platform/suite-db.sh provision <app>` gives an app its own database and role,
  which can reach no other; `check` tests that, and the versions. Nothing changes for an install
  that does not use it.
- Backups of the shared database server. With `PLATFORM_BACKUP_DIR` set (there is no default), a job
  dumps every database each night, keeps 14 daily and 8 weekly sets and tests a restore each week.
  `platform/suite-db.sh` has `dump`, `restore`, `backup`, `verify` and `status`. A restore goes into
  a second database and replaces the live one only after its row counts match.
- `platform/gpu-lease/`: the tool that lets apps share GPUs by short leases, now with a public
  home. It needs `GPU_LEASE_DIR`; there is no built-in folder.
- OpenSoundRoom on the Home page (Media and AI, port 5773, not expected until it is installed), with a music icon.

- OpenPapers is a fifth producer: the documents the whole family may see are indexed from its suite
  feed (secret `papers_token`, `OPENSUITE_PAPERS_URL`), each passage with its page and its place on
  the page. Search and Ask find them under the new **Documents** chip (`kind=doc`), and **Open** goes
  to the document in OpenPapers' viewer. Documents that are deleted or stop being shared leave the
  index without counting against the delete guard. Migration `0004_openpapers_producer` is expand
  only; items saved before it keep their fingerprints and are not indexed again.

## [0.1.0] - 2026-12-23

### Added

- Ask tells its model the camera names and the time of each latest picture, when the page shows
  them.
- Ask and Search show a **Cameras now** strip for words about cameras or the latest: each camera's
  newest picture, and the newest camera events.
- The API lists the ring detector's cameras with their newest pictures and the five newest events,
  for a search about cameras or the latest, and passes each picture on.
- `OPENSUITE_TIMEZONE`: the household's time zone. Ask's model is told today's date and time in it,
  and the date and time of each moment. Without it the time is UTC.
- The ring detector as a fourth app: visits of named people and vehicles, and camera events, are
  searchable and can be asked about. It needs the secret file `ring_read_token`;
  `OPENSUITE_RING_PLACE` names the place. A migration adds it to the database. An `.env` with its
  own `OPENSUITE_ENABLED_PRODUCERS` needs `ring-detector` added.
- Ask shows the moments an answer cites first, as cards with their picture, date and time. A number
  in the answer jumps to its card.
- Running behind a home sign-in gate: `docker-compose.gate.yaml` (with `OPENSUITE_GATE_DOMAIN`),
  `open_url` and `health_url` per app in `config/apps.yaml`, and a "Sign out" link to the gate's
  sign-out page (`OPENSUITE_SIGNOUT_URL`). All are off by default. Behind the gate the web server
  answers only requests with the gate's secret (`OPENSUITE_GATE_SECRET_FILE`), and the API only
  the web server (secret `web_api_token`: run `scripts/make_secrets.sh` again) and the Open WebUI
  tool. The tool now sends its token when it lists the apps, so update it in Hearth.
- Home: one page for every app, with live status, an Open link for the visitor's host, painted
  backgrounds for each part of the day and a phone layout.
- Search across OpenTranscribe, OpenAudio and OpenProcessor: read-only synchronisation into a local
  index, full-text and meaning search on the CPU, results as moments with deep links.
- Ask: a streamed answer with numbered citations from a language model on the server.
- Household sign-in for search and Ask.
- Open WebUI tool with `search_archive` and `list_apps`.
- Compose stack with PostgreSQL 18 and VectorChord, Redis, a migration step, a worker and a
  scheduler; secrets as files.
- Throw-away stacks for database and browser tests, and a script that runs the test wave.
- Documentation site, with reference pages generated from the code.
- Docker Hub images and `docker-compose.prod.yml`, pinned with `IMAGE_TAG`, and a script that
  builds, scans and publishes them.
- CI: the hooks, tests, database tier, image builds with a Trivy gate, compose parsing and npm
  audit.

### Security

- The web app runs on SvelteKit 3.7 and adapter-node 6, which closes GHSA-pfhg-q3qv-9q6r,
  GHSA-27mw-82g8-phjj, GHSA-3r8g-jcqq-3p5j and GHSA-6cf5-gc4q-fm3x.
- The docs site builds with domutils 4.1.2 and parse5 8.1.1 (GHSA-42h4-gpjh-8xhf,
  GHSA-67qx-9g9r-35qr, GHSA-wp8c-jm64-5g84).
- Only the web server can listen beyond the server itself; containers are read-only, drop their
  capabilities and serve as ordinary users.
- Requests to the apps are limited to reads by the client itself.

### Changed

- A question to Ask about the latest, today, yesterday or this week gets the newest matching
  moments, not only the best matching ones.
- Behind the home gate, the web container joins this app's own network, `gate_opensuite`, not one
  shared by all apps.
- Every ring moment given to Ask names the place (`OPENSUITE_RING_PLACE`), and so does the note on a
  visit.
- Ask's model is told that the page shows what it cites, so it no longer says it cannot show images.
- Ask is answered by Claude Haiku through the Anthropic API unless `OPENSUITE_LLM_PROVIDER=openai`
  keeps it on a local model server. It needs the secret file `llm_api_key`, and questions and the
  matching moments are sent to Anthropic. Remove an `OPENSUITE_LLM_MODEL` line that names a local
  model from `.env` when you use Claude.

### Fixed

- A ring detector moment is one result, not two. An event whose named people and vehicles were all
  on a visit at its time is indexed as part of that visit, which says what each such event saw. The
  old event entries go at the next full pass. The newest moments beside **Cameras now** include
  visits.
- A search result's short text no longer stops inside a time or a word; a short sentence is shown
  whole.
- A moment without a picture now has a compact card with no empty picture frame.
- With sign-in turned off (`OPENSUITE_REQUIRE_SIGNIN=false`), the pages no longer show a "Sign out"
  button. The link to a gate's sign-out page stays.
- A photo, or a moment at the very start of a file such as a camera clip, no longer says "at 0:00".
- An answer from Ask shows its bold, italic and lists, not the Markdown marks. HTML, links and
  images in an answer stay plain words.

[Unreleased]: https://github.com/davidamacey/OpenSuite/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/davidamacey/OpenSuite/releases/tag/v0.1.0
