# Known limitations, to fix later

Engineering items that still hold in the 1.0 line. The ones a child or parent
notices come first.

## What a learner or parent notices

- **Bede can still praise a wrong answer in words.** The reply text is shown as
  the model writes it and isn't checked. Code checks only some arithmetic and
  controls some cards.
- **Code rarely says an answer is wrong.** It does so only when Bede's whole
  turn is a bare sum ("What is 3 groups of 4?") and the child's whole answer is
  a number. A wrong answer to a word problem, or one said with a unit or a
  reason ("11 apples"), is left to the model, which may miss it.
- **Code can still call the wrong thing right.** Where a question asks for more
  than the sum in it ("How many tens are in 3 x 10?"), code may say "Yes, 30 is
  right." That praise doesn't change what the model recorded.
- **An older instruction isn't seen.** If Bede said "add 2 to every number
  today" before the child last answered with just a number, a later bare sum is
  still checked as written, even when Bede asks the same sum again. A right
  answer under that instruction can then be marked wrong.
- **A hint can count for longer than it should.** After a hint, a right answer
  isn't recorded as the child's own until the child has given a number. If they
  answered in words only, a later question's answer can be recorded as helped.
- **After a hint or another card there is usually no code check.** A hint often
  rewords the question.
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

- **Where a lesson stopped isn't always saved.** Closing or reloading the tab,
  a lost connection or an expired sign-in saves nothing. So does a visit too
  long to send (more than 400 messages in one subject). A save that fails isn't
  tried again later.
- **The saved place can be a question already answered.** It is only Bede's
  last lesson question, not what came after it. If the child leaves while a
  reply is still arriving, it is the question before.
- **The prayer filter on the saved place matches words.** Outside the faith
  subjects, talk of prayer that uses none of those words isn't recognised.

## What an operator notices

- **Three settings in `.env` don't reach the packaged app.**
  `LOCAL_LESSON_REASONING`, `MAX_CHILDREN_AT_ONCE` and `LOCAL_MODEL_SLOTS`
  aren't passed through `docker-compose.yml`, so the built-in defaults apply.
