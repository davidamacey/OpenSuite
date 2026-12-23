---
slug: /
sidebar_position: 1
---

# What OpenSuite is

OpenSuite ties together the media apps you run on your own server:

- **Home**: one page that lists every app, shows whether it answers and opens it, also from a phone.
- **Search**: one box that finds a moment across your recordings, sounds, photos and videos, and
  opens the right app at the right second.
- **Ask**: a question in plain words, answered by Claude or by a model on your server, with numbered
  citations that point at the moments it used.
- **A Hearth tool**: the same search from inside Open WebUI.

It reads from four apps:

| App | What becomes searchable |
| --- | --- |
| [OpenTranscribe](apps/opentranscribe.md) | What was said, by whom, summaries and titles |
| [OpenAudio](apps/openaudio.md) | Sound events, labels, emotion, transcripts and captions |
| [OpenProcessor](apps/openprocessor.md) | Faces, objects, text in pictures, captions and people |
| [Ring Detector](apps/ring-detector.md) | Visits of named people and vehicles, and camera events |

## What it does not do

- It never writes to those apps and never reads their databases.
- It does not copy your media. It keeps a search index of text and links.
- It does not start or stop a language model.
- It has no per-person permissions yet: everybody who signs in sees everything the reader
  credentials can see. Read [security](architecture/security.md) before you connect an app.

It is meant for a home network. Do not publish it on the internet.

Start with [install](getting-started/install.md).
