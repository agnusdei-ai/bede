# Known limitations, to fix later

Engineering items that still hold in the 1.0 line. The ones a child or parent
notices come first.

## What a learner or parent notices

- **Bede can praise a wrong answer, or doubt a right one.** Code checks one
  thing only: a plain sum, asked alone ("What is 84 divided by 4, and how did
  you get it?", "¿Cuánto es 3 más 4?"), answered with a plain number.
- **Every other answer is judged by the local model, which can be wrong.**
  Before replying, Bede asks the same model once for a verdict alone, then says
  right or not yet from it. A wrong verdict is said to the child. An opinion or
  a favourite should never be marked, but the model has marked some right. The
  reply that follows is the model's own words and may not fit the verdict.
- **A hint or a reply can still miss.** It can be off the point, give the
  answer away or say the child did something they didn't. Code drops a
  celebration card after a bare answer, but doesn't check the words of a reply
  or a longer answer's card. When the model sends nothing to show, Bede asks it
  once more and then uses a stock line.
- **The verdict makes replies start later.** It is one more model call on most
  turns. How much later has not been measured on the family computer. If it
  takes too long Bede replies without it. `ANSWER_JUDGE_ENABLED=false`
  switches it off.
- **A drawing or photo gets no verdict.** The reply judges it.
- **The campus tutor's verdict is made without the question**, because that
  route receives no earlier turns. Bede says no right or wrong line there.
- **A stray letter is usually the model's call.** Unless the question is a
  plain sum, code can't tell whether one letter answers it ("a", "I", "B").
  Bede shows no celebration card for it, but the model may take a stray letter
  as an answer, say it is right or wrong, and record it.
- **An older instruction isn't seen.** If Bede said "add 2 to every number
  today" before the child last answered with just a number, a later plain sum is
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
