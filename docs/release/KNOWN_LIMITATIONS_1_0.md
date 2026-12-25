# Known limitations, to fix later

Engineering items that still hold in the 1.0 line. The ones a child or parent
notices come first.

## What a learner or parent notices

- **Bede can still praise a wrong answer in words.** The reply text is shown as
  the model writes it and isn't checked. Code checks only some arithmetic and
  controls some cards.
- **Many answers get no code check.** The check looks for one question in a few
  known shapes. "What is 3 groups of 4?" is checked; "Can you find 3 x 4?" or
  "What is three fours?" is not.
- **After a hint or another card there is usually no code check.** Only Bede's
  last message is read, and a hint often rewords the question.
- **One verdict covers the whole turn.** When code marks a math answer right or
  wrong, that verdict applies to every math skill recorded in that turn.
- **The record says little about how a child got there.** It can't tell a first
  try from a later one, count tries, or show retention, transfer to a new
  problem, or how long the child took to answer.
- **The first reply after a quiet spell is slow.** Bede doesn't ask the local
  model server to keep the model loaded, so with Ollama's default it unloads
  after about five idle minutes.
- **Four children starting at once can wait a long time.** With one model slot,
  some first replies can take more than 45 seconds. See
  [../CAPACITY.md](../CAPACITY.md).
- **An installed Mac can't be updated from the app.** The installer stops when
  it finds a different Bede build already installed.

## What an operator notices

- **Three settings in `.env` don't reach the packaged app.**
  `LOCAL_LESSON_REASONING`, `MAX_CHILDREN_AT_ONCE` and `LOCAL_MODEL_SLOTS`
  aren't passed through `docker-compose.yml`, so the built-in defaults apply.
