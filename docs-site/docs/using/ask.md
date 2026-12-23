---
sidebar_position: 3
---

# Ask

Ask a question in plain words. OpenSuite searches, gives the best moments with their surroundings to
the language model and streams the answer. Each claim carries a number such as `[1]`; tap it to jump
to the card with that number.

Under the answer, the moments it cites come first, in the order it names them, each with its picture
where there is one, the app, the title, and the date and time. Tap a card to open the moment. The
other moments that matched follow under **Also matched**.

- The model is told to answer only from those moments and to say when they do not answer. It is
  told that the page shows what it cites, so it points you to a picture by its number.
- Check the cited moment before you rely on an answer. A model can misread what it was given.
- A question about the **latest**, **last**, **most recent**, **today**, **yesterday** or **this
  week** also gets the newest matching moments, not only the best matching ones. If it names a
  picture, photo or video, those are looked for among photos and videos. English only.
- The model is told today's date and time, so it can read "yesterday" or "this week". Set
  `OPENSUITE_TIMEZONE` to your time zone, such as `America/New_York`; without it the time is UTC.
- Each question stands on its own: there is no follow-up conversation yet.
- Two questions can be answered at once. A third is asked to wait.
- A model can decline a question. Ask then says so and shows the moments.

## Cameras now

With the [ring detector](../apps/ring-detector.md) connected, a question about a camera, a picture,
photo, video or snapshot, or about the latest (today, now, last, yesterday and the like) shows a
**Cameras now** strip above the answer: each camera's newest picture with its name, place and time,
and the five newest camera moments (events and visits). Tap a picture to see it in full. Search shows the same strip for
such words. A filter on another app hides it.

The model is told the cameras' names and the time of each latest picture, so it can point to them.
It does not see the pictures.

## Who answers

Ask uses Claude Haiku by default: put an Anthropic API key in `secrets/llm_api_key` (create it in
the Claude Console, [platform.claude.com](https://platform.claude.com)). To use a local model instead
set `OPENSUITE_LLM_PROVIDER=openai` and `OPENSUITE_LLM_URL`/`OPENSUITE_LLM_MODEL`.

With Claude, each question and the text of the matching moments are sent to Anthropic. See
[security](../architecture/security.md#what-leaves-your-server).

## "The answering model is not available right now"

Ask says this when no model can answer: no API key, a key the API refuses, no connection, or a local
model server that is off (OpenSuite never starts or stops one). The moments that match still show.

![An answer on a phone, with its numbered sources](../../../docs/screenshots/portal-ask-430.png)

Ask while no model answers:

![Ask while the model is not available](../../../docs/screenshots/portal-ask-resting-1440.png)
