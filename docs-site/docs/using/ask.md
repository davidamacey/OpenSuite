---
sidebar_position: 3
---

# Ask

Ask a question in plain words. OpenSuite searches, gives the best moments with their surroundings to
the language model and streams the answer. Each claim carries a number such as `[1]`; tap it to open
the moment it comes from. The moments are listed under the answer as cards.

- The model is told to answer only from those moments and to say when they do not answer.
- Check the cited moment before you rely on an answer. A model can misread what it was given.
- Each question stands on its own: there is no follow-up conversation yet.
- Two questions can be answered at once. A third is asked to wait.

## "Glimmer is resting"

The model server is started and stopped elsewhere (on a Hearth server, from Hearth), never by
OpenSuite. While it is off, Ask still shows the moments that match and says so.

![An answer on a phone, with its numbered sources](../../../docs/screenshots/portal-ask-430.png)

When the model is resting, the moments that match still show:

![Ask while the model is resting](../../../docs/screenshots/portal-ask-resting-1440.png)
