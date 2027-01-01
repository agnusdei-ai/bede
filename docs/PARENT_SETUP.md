# Setting Up Bede: A Guide for Parents & Tutors

> **New here?** Read [MASTERY.md](MASTERY.md) first — ten minutes on what Bede
> measures, what it deliberately refuses to, and how to tell whether it is
> working. This guide is the field-by-field walkthrough; that one is the why.

This walks through everything from "nothing installed" to "my child is having their
first lesson," including the parts that matter for keeping it secure once you hand
it off. No terminal or typed commands required: steps 2 and 3 below are answering
a form in your browser. The whole setup takes under 20 minutes either way.

## 1. What you'll need

- A computer, mini-PC, NAS, or Raspberry Pi to act as the "server". It runs all the
  time your family uses Bede, and everyone's tablets connect to it over your home Wi-Fi.
  Any of these is genuinely fine; see "Choosing your server machine" below if you're
  buying something for this or wondering whether what you already own is enough.
- [Docker](https://docs.docker.com/get-docker/) installed on that machine.
- An AI provider for Bede's actual tutoring conversation. Pick whichever
  fits your family, `make setup` asks and there's no default forced on you:
  an [Anthropic](https://console.anthropic.com/), [OpenAI](https://platform.openai.com/api-keys),
  or [Mistral](https://console.mistral.ai/) account (cloud, pay-as-you-go),
  or a self-hosted open-weight model on your own GPU server (no account,
  no per-message cost: see `docs/PROVIDER_ADAPTERS.md`).
- A database: `make setup` asks which you want:
  - **Local Postgres (recommended)**: nothing to sign up for. It runs
    alongside Bede in Docker on your own machine; nothing leaves your house.
    You're responsible for backing it up yourself: use **Back up Bede** ([how](PROTECTING_YOUR_BEDE.md)), or `make db-backup` on a source copy.
  - **Managed Postgres**: [Neon](https://neon.tech) or [Supabase](https://supabase.com)
    both have generous free tiers. An extra account, but automatic backups.
- Bede's spoken voice comes with Bede and runs on your computer, with no
  account and nothing to set up: see section 7 and `docs/VOICE_SETUP.md`.

### Choosing your server machine

Bede's server does less heavy lifting than you might expect. For most of a
lesson it's relaying the conversation to whichever AI provider you picked and
storing your child's work encrypted, not doing the thinking itself. That's why
a modest always-on machine, including a Raspberry Pi, is a perfectly reasonable
choice, and why you don't need a powerful or expensive computer to run this well.

Two things genuinely depend on how strong that machine is, and one that doesn't:

- **The AI provider you can choose.** The self-hosted open-weight model option
  (the one with no account and no per-message cost) needs a dedicated NVIDIA
  GPU on Linux. A Raspberry Pi, a NAS, a Mac, or an ordinary laptop **cannot**
  run it. That's not a limitation of Bede. It's what that class of model
  requires. On those machines, pick one of the cloud providers (Anthropic,
  OpenAI, or Mistral) instead; everything else about Bede works identically.
  Full hardware tiers are in `docs/PROVIDER_ADAPTERS.md`.
- **How fast the microphone feels.** When your child speaks, your server's own
  processor turns that recording into text. This is always done on your own
  machine. There is no cloud option for it, by design, so your child's voice
  never leaves your house. On a low-power machine like a Pi, expect each spoken
  answer to take noticeably longer to come back than it would on a modern
  desktop. It works; it's just slower per turn, and typing an answer instead is
  always available if a child would rather not wait. (An OpenAI key does not
  change this: an installed Bede never sends your child's voice, or its own
  spoken lines, to an online service. See `docs/VOICE_SETUP.md`.)
- **Encryption is not something you need to worry about here.** Protecting your
  child's data costs almost nothing per lesson: the actual encrypting and
  decrypting of saved work is far too fast to notice on any machine on this
  list. There is one deliberately slow step: deriving the key that protects
  everything else, but it runs *once, when Bede starts up*, not during
  lessons, and it's intentionally slow because that's what makes your master
  secret hard to crack. On a Pi that means a few extra seconds at boot and
  nothing more. You never trade security for speed by choosing modest hardware.

### How much disk space and memory this actually needs

**Disk.** Docker downloads/builds a handful of images (the app itself, plus
Postgres if you picked local storage), and each grows a little over time as
your family's lessons accumulate. Budget **at least 5GB free** as a
comfortable floor for the app images plus room to grow; add the AI model's
own size on top if you're running AI locally (table below). That's the one
genuinely large download here. For the exact current size of each image
this build actually produces, see the "Report built image sizes" step's
summary on any recent run of `production-regression.yml` in this repo's
GitHub Actions tab: deliberately not hand-typed here as a fixed number,
since dependency updates shift it over time and a stale number in a doc is
worse than no number.

**Memory.** A comfortable floor is **4GB RAM** for the app stack itself
(FastAPI, nginx, Caddy, and Postgres if running locally). This is not a
hard technical minimum measured on real hardware, it's a reasonable
planning floor for a multi-container stack doing real work (encryption,
audio processing) alongside a database. If you're running AI locally, add
that model's own RAM/VRAM requirement on top (see the Local AI table
below). That's almost always the larger number by far, and effectively
sets your machine's real floor once local AI is in the picture.

**If you're running AI locally**, the model itself is the number that
actually matters, both for download size and for RAM/VRAM while it runs:
see `docs/UNIX_INSTALLER.md`'s and `docs/WINDOWS_INSTALLER.md`'s "Local AI
(Ollama)" tables for which model tier your hardware lands in. Roughly, as
of this writing (Ollama's library can update these: the installers pull
whatever the model's tag currently resolves to, not a pinned snapshot):

| Model tier | Approximate download |
|---|---|
| `granite3.3:2b` (weakest tier — e.g. a Pi with under 16GB RAM) | ~1.5GB |
| `ministral-3:3b` (a computer with 16GB or more and no graphics card) | ~3.0GB |
| `granite3.3:8b` | ~4.9GB |
| `ministral-3:14b` | ~9.1GB |
| `gpt-oss:20b` (a 24 GB or larger Apple silicon Mac, or a 20 GB+ graphics card) | ~14GB |

These come from OpenAI, Mistral AI (France) and IBM (US) under the Apache-2.0
licence; OpenAI also asks users of `gpt-oss` to follow its usage policy. If
Bede already runs a local model on your computer, running the installer again
keeps that model: nothing is re-downloaded, switched or deleted.

On a Mac with Apple silicon, the installer now picks the model by how much
memory the Mac has, because the Mac's memory is also its graphics memory:
a 16 GB Mac still gets `ministral-3:3b`, and a Mac with 24 GB or more gets
`gpt-oss:20b`.

You may notice a second entry such as `ministral-3:3b-bede-ctx32k` in
`ollama list`. That is not a second download. Bede's instructions are longer
than Ollama lets a model read by default, so Bede makes a copy of your model
that reads more at once (it uses the same files) and uses that copy. If you
remove it, Bede makes it again the next time it starts.

If Setup says **Ollama needs an update**, the copy of Ollama on Bede's computer
is older than 0.35.0, which fixes security problems. Lessons keep working. When
you have a minute, download the current version from ollama.com/download and
open it on that computer. Your models stay, and the notice goes away within an
hour.

A cloud AI provider (Anthropic, OpenAI, Mistral) skips this download and
this RAM/VRAM cost entirely: the model runs on their servers, not yours.
That's the real tradeoff behind the installer's one question: no account
and no per-message cost, in exchange for a real download and a real chunk
of your machine's memory while Bede is running; or an account and a small
per-message cost, in exchange for needing none of that.

### One server, or a server plus a separate display?

Two different things can both reasonably be called "the machine Bede runs
on," and it's worth being clear about which one you're choosing hardware
for:

1. **The always-on server**: runs Docker, holds the encrypted database,
   answers every tablet's requests. This is the machine this whole page is
   about, and it never needs a monitor or keyboard attached at all once
   it's set up; a Raspberry Pi tucked behind a router is a completely normal
   way to run this role.
2. **The device your child actually sits at**: a tablet, laptop, or
   desktop browser that connects to the server over your home Wi-Fi (see
   `docs/CHILD_GUIDE.md` and the "child session URL flow" families use to
   hand a tablet to a child). This is a *separate* device from the server in
   Bede's normal design. That's the whole point of "self-hosted, LAN-deployed":
   one server, many tablets, none of which need to be powerful themselves.

**Where families sometimes get this wrong**: wanting the SAME low-power box
(a Raspberry Pi, or a mini PC built around a Celeron-class chip) to be
*both* the Docker server *and* something with a monitor plugged directly
into it for a child to use, especially while also running AI locally on
that same box. Each of those three things (serving Docker containers,
running a full browser well enough for a child's actual lesson, and running
a local LLM) is individually fine on modest hardware; stacking all three
onto one Raspberry-Pi-or-Celeron-class board at once is the combination
that will actually feel slow. If you want one physical box to do everything,
meaning server, local AI, *and* a screen attached to it, that is the point where
"modest hardware is fine" stops applying, and something closer to a Mac
Mini or a mid-range mini PC (more RAM, a real CPU, ideally a discrete or
capable integrated GPU if local AI is part of the plan) is the honest
recommendation. Splitting the roles: a Raspberry Pi as the headless
server, a separate tablet or laptop as the screen a child actually uses.
Is both the cheaper path and the one this app was actually designed around.

## 2. Get the files onto your server machine

On GitHub, click the green **Code** button → **Download ZIP**, then unzip it
wherever you'd like on the server machine (no terminal needed for this part).

*(If you're comfortable with `git`, `git clone <this repository>` works too,
same result.)*

**Prefer one command instead?** A native installer exists for each platform
that also installs Docker for you if it's missing, and can optionally set
up a local AI model with no account needed: see
[docs/WINDOWS_INSTALLER.md](WINDOWS_INSTALLER.md) or
[docs/UNIX_INSTALLER.md](UNIX_INSTALLER.md) (Linux: Ubuntu, Debian, Arch,
x86_64 or arm64/Raspberry Pi, and macOS). If you use one of these, skip
ahead to step 4 below; the installer already did steps 2 and 3 for you.

## 3. First-time setup

Open the unzipped folder and:

- **macOS**: double-click `setup-gui.command`.
- **Windows**: run the **Bede Setup** installer (`BedeSetup.exe`); everything happens in its window.

A browser tab opens with a short form: fill in the items from step 1
above, click the button, and everything else happens automatically. When
it says Bede is running, open `https://localhost` on the same computer to
confirm.

One question on that form is worth a moment's thought, because
changing it later means running setup again or editing a file by hand.

**"Should Bede remember what your child has mastered between sessions?"**

- **Yes (recommended)** keeps an encrypted estimate on your own machine, so
  Bede's sense of where your child is gets steadier week by week and the
  Progress page can show a whole term.
- **No** runs exactly the same assessment and still reports what Bede saw
  at the end of each session, but keeps no lasting estimate of your child
  anywhere at all.

The trade is real and worth understanding before you pick. Judgements get
steadier with evidence, and one sitting produces only a handful, so with
**No** you will see "still getting to know your learner" more often and the
Progress page will not show a term's picture. Your record of the work your
child actually completed is kept either way; what stops being stored is
Bede's opinion about them.

Either way, nothing goes to us. On your own machine, on your own hardware,
this is a choice about what exists in your house, not about what anyone
else can see.

Two more choices sit together under **Optional features**:

- **Practice Coach: On (recommended).** Photograph a graded quiz and Bede
  suggests practice. You approve everything before your child sees it, and
  each upload asks before any photo goes to an online AI service. Choose
  **Off** to hide it; nothing you saved is deleted.
- **Curriculum Intelligence: Off (recommended).** Bede's newer curriculum
  tools, still in testing. Turning it on approves no content by itself.

One more question comes after those: **"Keep everything on this computer?"**

- **Yes** means Bede's server talks only to its own parts: the AI model,
  the database, and Bede's voice. It does not send a lesson, a child's voice
  or anything else to an online service. The AI model can run on this
  computer, which is what the Windows and Mac installers set up when you
  choose "run AI on this computer" (that is why the answer starts as
  **Yes** for you then), or on another computer in your home, such as a
  separate computer with a graphics card. Either way, nothing leaves your
  home network. The database and Bede's voice always stay on this computer.
- **No** is needed if you chose an online AI provider (Anthropic, OpenAI or
  Mistral's online service).

Two things still go out with **Yes**, on purpose:

- **Email alerts**, if you set them up (a security alert, say). These go
  through the email service Resend, and nothing else does.
  If you never set up email, nothing goes out for it. Emailing session notes
  is paused (see below).
- **Lesson pictures.** Picture study and some quiz pictures are loaded by
  your child's tablet, straight from Wikimedia (the free picture library
  behind Wikipedia). That request comes from the tablet's browser, not from
  Bede's server, and sends only the name of the picture.

With **Yes**, Bede will not start if something in its settings would reach
an online service (an online AI key, for example), and the message it gives
names that setting. Practice Coach then reads photos only with the model on
this computer.

If you run setup again, the form starts from what you chose last time.

*(Prefer a terminal? `make setup` or `bash setup.sh` asks the same
questions as typed prompts instead: see `docs/PRODUCTION_SETUP.md`.)*

> This browser-based setup is tested automatically on a regular schedule:
> the form, the file it produces, and Bede actually starting and answering
> requests from it are all checked end-to-end, not just by hand once. The
> one thing that check can't see is the literal double-click on your own
> macOS/Windows machine. If that ever behaves differently than described
> here, `make setup` / `bash setup.sh` is the terminal equivalent as a
> fallback.

### Newer versions of Bede

There is no update button today. The Bede Installer app for Mac, the Windows
release installer and the Linux package cannot update a Bede that is already
set up: a different version stops and changes nothing. Keep using the Bede you
have, and do not delete its folder. If you used the one-command installer or
`git clone`, whoever set Bede up can update it; see `docs/PRODUCTION_SETUP.md`.

## 4. Understanding the security model. Read this before you hand anything to your child

Bede uses **three separate layers**, and it matters which one you tell your child about:

| Credential | Who knows it | What it does |
|---|---|---|
| **Parent sign-in** | You only — never the child | Full administrative access: configure students, view progress reports and transcripts, approve a session if voice check fails. There is no password to invent: after setup a page opens where you choose a PIN and set up your fingerprint, face or authenticator app. If you cannot sign in, go to the computer that runs Bede, on Windows open the Start menu and choose **Help me sign in to Bede**; on a Mac open **Bede Installer** and choose **Help me sign in**; on Linux open the app menu and choose **Help me sign in to Bede**. If Bede was set up from a folder, open that folder and double-click **bede-sign-in-help**. (An older install may still use a parent password.) |
| **Child PIN** | Every child in the household (it's shared, not per-child) | Gets to the "child" login screen — a low-stakes shared secret, like a house key. Must be 6+ digits and not an easily-guessable pattern — no sequential run (`123456`), repeated block (`111111`, `123123`), or palindrome (`669966`); repeated digits are otherwise fine. Both installers offer you a freshly generated PIN if you'd rather not think one up, and neither prints a fixed example, because a PIN printed in Bede's own instructions would be public. The app refuses to start in production mode with a weak one, or with any PIN published in this repository. |
| **A child's own PIN** *(optional)* | That one child | Signs that child in as themselves. Once a child has their own PIN, the shared child PIN no longer opens their lessons or records, from any tablet. Same strength rules as the shared PIN. Set it in **Setup** (see §5, "Give a child their own PIN"). |
| **Voice passphrase** | Each child, for their own profile | The actual identity check — after entering the PIN, the child says *"I am ready to learn today!"* and Bede matches their voice against their enrolled profile. This is what personalizes their session, not the PIN. |

The PIN alone does **not** grant access to a specific child's lesson plan or history:
voice verification does. If the voice check fails, there is no hidden bypass:
sign in as parent, then in **Setup** enroll the child's voice, or turn voice
verification off for that child and save. On an older install that still has a
parent password, you can also type it on the voice screen to approve one session.

**Emailing session notes is paused.** At the end of a session Bede writes notes
on what your child worked on, and you can read them on the summary screen.
Since December 28, 2026, Bede does not email them, even if your `.env` has
`SESSION_NOTES_EMAIL_ENABLED=true`: they are written from the whole
conversation, so they could repeat something your child said in confidence.
The security alerts below are not affected.

**If a child expresses distress or danger**, Bede stops tutoring immediately:
regardless of subject or grade. It says it is glad they spoke up, suggests a
trusted adult who isn't part of the problem, and gives support lines. This is a
deterministic keyword/pattern check that runs before anything reaches Claude, not a judgment call by the AI, and it works the same way
whether your child is typing in English or Spanish (if you've enabled the
Spanish toggle: see below), including the safety message itself, which
arrives in whichever language they're using. The encrypted audit log records
that it happened, without your child's words.

**Bede does not email you or tell you when this happens**, and no person at
Agnus Dei watches lessons or is told. Do not rely on Bede to let you know that
something is wrong. What your child wrote can still appear in saved
conversations, essays, summaries and exports. A concern never locks your account or changes your license.

**`PARENT_EMAIL` is for security alerts.** If you set it in your `.env` (see
`.env.example`) and Bede notices a pattern like several failed login attempts, or a blocked attempt to pull
data out through the API, in a short window from one address, it emails
you once per pattern, so you'll hear about a real attempt
without your inbox filling up if it keeps happening. Every occurrence is
still recorded in the encrypted audit log regardless of whether
`PARENT_EMAIL` is set. See `docs/SECURITY.md` for the exact thresholds.

**Every message your child sends is also screened before Bede sees it.**
Beyond the distress/danger check above, a second, broader check looks for
content categories a fixed keyword list can't catch: things like violence
or content that isn't appropriate for the grade you've set. If something
trips this, your child sees a gentle redirect back to the lesson (not the
"find a trusted adult" message. That's reserved for the distress check),
and it's recorded in the audit log. It is never emailed to you, however often
it happens, because it may be a child telling Bede about harm. This runs on
every single message (not just flagged ones), which means a small, real
cost per message with your chosen AI provider (free if you're running the
self-hosted local model) and a brief pause (well under a second,
typically) before Bede's reply starts. There's no setting to turn it off,
the same way the distress check isn't optional either.

**Protecting your parent password, and what to do if you lose it.** Your
parent password can now be changed from inside the app: log in as
parent, then on the "Plan Today's Pod" screen open **Security keys &
authenticator app**, which also has a Change password option, rather
than editing `.env` on the server and restarting. Changing it (or
recovering access, below) immediately signs out every other device that
was logged in as parent, so a stolen session doesn't linger alongside
your new one.

For extra protection, the same Security panel lets you add a hardware
security key or an authenticator app (TOTP) as a second login factor, and
set up a recovery option. For the authenticator app, scan the QR code with your
phone; if you can't scan, tap **Can't scan it? Type a key instead**. Pick a **recovery PIN** (a PIN you choose
yourself, same idea as your child's PIN: 6 digits by default, or use up to
12 for extra security) or, if you'd rather have something longer and
don't mind storing it, generate a **recovery code** instead (a one-time
random code, shown once). You can only have one active at a time:
setting up the PIN replaces a code and vice versa. Either way, write it
down somewhere safe as a backup, even the PIN: the app will remind you
to before letting you move on. Where and how you store that backup is
entirely your call; an encrypted password manager is recommended over a
plain note or file. If you ever forget
your password *and* lose access to your second factor, the login screen's
"Forgot password?" link lets you back in by proving **any two** of: your
recovery PIN/code, your authenticator app, or your security key, never
just one. This only works if you've enrolled at least two of those three
ahead of time, so it's worth setting up now, before you actually need it,
not after. Ten wrong password attempts in a
row locks parent login for 15 minutes (you'll get a warning email well
before that point): the recovery flow above is the way back in if that's
because you've genuinely forgotten, not just mistyped once.

**Want to test or explore how Bede responds, without a real tutoring session?**
Set `SANDBOX_PIN` in your `.env` and a **Sandbox** button appears on your Pod
Dashboard. It's a direct-answer chat just for you: Bede answers plainly
instead of Socratically, you can switch topics freely, and you can even try
your own draft lesson instructions to see how Bede would run with them.
Bede speaks its answers here too, the same voice your child would hear: a
speaker icon in the header mutes it if you'd rather read silently. Nothing
said there is ever saved: no transcript, no student record. Leave
`SANDBOX_PIN` unset to skip this entirely (default).

## 5. Setting up each student

1. Log in with the **parent password** → you land on **Setup**.
2. Add each student: name, then pick their grade from the list (Kindergarten
   through Grade 12). Choosing a grade also selects the matching *stage* button
   (K–2 / 3–5 / 6–12), which sets Bede's tone; you can still change the stage by
   hand. The grade itself determines which curriculum content (books, composer
   and artist study) Bede draws from. Grades 9–12 are accepted everywhere.
   Math, reading, Science, Nature Study and Geography are measured for grades 9–12 (History too, unless it has been turned off)
   against their own high-school areas, taken from the year's courses (see
   [Grades 9-12 on the Progress page](#grades-9-12-on-the-progress-page)).
3. Choose **how you'd like to start with Bede**. This is a starting point, not
   a lock, and every part of it stays editable afterward:
   - **Book Companion**: the lightest touch. Bede joins whatever books your
     family is already reading together, with nothing new to plan. Meant for
     families new to homeschooling, or easing into AI deliberately and
     cautiously, who want Bede anchored on their own physical books rather
     than driving the day.
   - **A Bit More Structure**: book-based discussion plus a few core
     subjects, a middle ground between the two.
   - **Full Daily Plan**: Bede covers the full Mater Amabilis subject
     rotation (the previous, and still the default, behavior).

   Picking one fills in a sensible subject list and session length below.
   You can still add, remove, or adjust either afterward using their own
   controls. This doesn't limit *which* subjects are available to pick from,
   only what's pre-selected to start.

   Note that "Full Daily Plan" means the full Mater Amabilis **core**
   rotation. The three electives, Latin, Greek, and Logic, are never
   pre-selected by any preset, so you always add them on purpose rather
   than discovering them already in your child's day. (Logic additionally
   doesn't appear at all for a K–2 student; see below.)

   **Mathematics is in every preset, including the lightest one.** It is
   foundational, and it is also the only subject carrying Bede's full
   diagnostic engine: a plan without math gives you no real mastery signal
   at all. You can still remove it, but no preset will ever leave it out
   for you.
4. **For a K-2 student, pick their handwriting style.** Under **Handwriting
   style for Letter Time (K-2)**, choose the letter shapes your family already
   teaches, so Bede shows your child the same ones:
   - **Pre-cursive** (the default): italic-style print, slightly slanted, with a
     small flick at the end of letters like a, d and t that leads into cursive.
   - **Ball-and-stick**: round letters and straight sticks, with the pencil
     lifted between the ball and the stick.
   - **Continuous stroke**: the same round letters, written without lifting the
     pencil where a letter allows (down, back up, and around).

   You can change it any time; the next Letter Time round uses the new style.
   See [Letter Time](#letter-time-handwriting-kindergarten-to-grade-2) for what
   the round does.

### Bede's full-year courses (grade 8, and grades 9-12)

For a student in grade 8, or in grades 9 through 12, the student's card has a
**Grade 8 curriculum** (or **Grade N curriculum**) box. Tick **Use the
adult-selected Bede year**, then choose the week, and if you like one specific
lesson. Bede teaches that week's lesson in each subject you have turned on for
the student. A grade 8 student also chooses a math pathway (foundations or
Algebra I).

These are Bede's own courses, written with AI assistance and checked in
independent AI review passes. The box says so in one line whenever it is shown.
Bede does not describe a course as accredited, credit-bearing, or reviewed or
approved by a person, and finishing a week does not by itself mean the student
has mastered it or moves them on automatically: you choose the week.

### What Bede calls each child (preferred name)

Each child card has an optional **Preferred name** under the child's name. Leave it empty and Bede uses the name above. Fill it in only if you want Bede to use a different spelling or a nickname. Bede then uses that name in greetings, lessons, feedback and the notes it writes for you, and your screens show it too.

It only changes what is *said and shown*. Bede still saves this child's records under the name above, so setting or changing the preferred name does not move, copy or lose anything, and nothing else about the child's record changes. Two children who share a first name need two different names in the first box (for example "Sam" and "Sam R."), and each can still be addressed as "Sam" through the preferred name.

Bede only asks for a first name. It never needs a surname or full legal name, and it does not read a name off a worksheet photo to decide whose work it is: you choose the child when you upload.

Bede sends a child's name to its AI provider only where the lesson or your notes need it. The summary Bede writes for you is addressed by name. The learner profile it builds from past work is not, because it does not need one. Email subject lines never contain a child's name, so it does not appear in a lock-screen preview.

### How Bede's voice says each child's name (optional)

Bede's voice already knows how to say many names, including common Spanish and Latin American names such as Joaquín, Ximena and Guadalupe. If it still says your child's name wrong, fill in **How to say this name** under the preferred name.

**How long Bede thinks before answering.** When Bede runs on this computer, it
can think a little or a bit more before each reply. Under the name, choose:

- **Let Bede choose** (recommended): Bede thinks longer about answers, mistakes
  and questions, and answers greetings and "next please" quickly.
- **Quicker**: every reply starts sooner, with a little less thought.
- **Deeper**: Bede thinks longer about every reply, so replies take longer to start.

Bede never goes beyond its middle setting, whatever anyone picks. If replies
start running slow, Bede thinks less on its own until they are quick again, then
goes back to your choice.

**Let your child choose during a lesson** (on unless you turn it off) adds
*Answer faster / Let Bede choose / Think longer* to the lesson's **More** menu.
Your child's pick lasts for that sitting only and wins over yours while it lasts,
so they can ask for quicker replies when waiting is hard, or for more thought
when a question is a hard one. Turn it off to keep your choice for every lesson.
None of this changes anything when Bede uses an online AI service.

Write the name the way it sounds, with a hyphen between syllables and the loud syllable in capitals:

- Johnny: `JAH-nee`
- Sofía: `soh-FEE-uh`
- Ximena: `hee-MAY-nah`

If you use Bede in Spanish, write it the Spanish way, for example `su-SA-na`. Leave the box empty if the voice already says the name right.

Bede uses this only when its voice says your child's name aloud. It is saved with your child's plan, it is not shown to your child, and it is never sent to the AI that writes Bede's lessons. If you change the preferred name, check that the spelling here still matches.

### What Bede calls you (optional)

Near the top of Parent Setup there is a small card, **What should Bede call you?**. Type a first name, or just a nickname, and your screens will say "Welcome back, Kristian." Leave it empty and nothing changes: Bede never needs it.

It is used only to greet you on your own screens. It is not your account name, it does not identify you to Bede or log you in, Bede never sends it to the AI, and it never appears in an email subject, a log or anything your child sees. It is kept encrypted on your own server. Use **Remove my name** (or save the box empty) to delete it. Do not enter a surname or legal name; Bede does not need one.

### What Bede calls each child (preferred name)

Each child card has an optional **Preferred name** under the child's name. Leave it empty and Bede uses the name above. Fill it in only if you want Bede to use a different spelling or a nickname. Bede then uses that name in greetings, lessons, feedback and the notes it writes for you, and your screens show it too.

It only changes what is *said and shown*. Bede still saves this child's records under the name above, so setting or changing the preferred name does not move, copy or lose anything, and nothing else about the child's record changes. Two children who share a first name need two different names in the first box (for example "Sam" and "Sam R."), and each can still be addressed as "Sam" through the preferred name.

Bede only asks for a first name. It never needs a surname or full legal name, and it does not read a name off a worksheet photo to decide whose work it is: you choose the child when you upload.

Bede sends a child's name to its AI provider where the lesson or your notes need it. The summary Bede writes for you is addressed by name. The learner profile it builds from past work is not, because it does not need one. Generic session-summary and safeguarding email subjects reduce exposure, but the email bodies still contain learner information. Device notification previews may show body text, including a learner's name.

### If Setup is open in two places

Setup saves every child on the page at once. If another parent, another tab,
or another device saved a plan after you opened Setup (or your child changed a
setting during a lesson, such as turning Bede's voice off), Bede does not let
your save quietly put the older version back. Instead nothing is saved, a
yellow note names the children whose plans changed, and everything you typed
stays on the page. Press **Reload the latest plan** to see what is saved now,
then make your change again and save. Reloading replaces what you changed on
the page, so copy anything you want to keep before you press it.

### Give a child their own PIN

By default every child signs in with the one shared child PIN, and the
tablet you assigned decides which child it is. That is easy, but anyone who
knows the shared PIN could sign in as another child. If you want each child
to sign in as themselves, give them their own PIN:

1. Save the student first (their PIN control appears once Bede has their
   plan).
2. In that student's card, tap **Set a PIN for this child**, type 6 to 12
   digits, and tap **Save PIN**. Bede will ask for your password first.
3. Tell only that child. At the login screen they tap **Student**, type
   their name (or open their tablet link, which fills it in) and their PIN.

What changes once a child has their own PIN:

- **The shared child PIN stops working for that child**, on every tablet.
  Children without their own PIN keep using the shared one exactly as before,
  so you can move one child at a time.
- **Each child needs a different PIN**, and it cannot be the shared child
  PIN, your parent password, or one of the published example PINs. Bede tells
  you which rule a PIN broke and never shows a PIN back.
- **Changing or removing a PIN signs that child out** everywhere, and only
  that child. **Remove PIN** puts them back on the shared PIN.
- **Too many wrong tries locks that child's PIN for 15 minutes.** Brothers
  and sisters are not affected. The login screen gives the same "that didn't
  work" message for a wrong PIN, an unknown name, or a locked PIN, so it never
  tells anyone which names have a PIN. The card shows the lock, and setting
  the PIN again unlocks it straight away.
- On a hosted deployment, the tablet still has to be one you approved: the
  child's PIN works only from an approved tablet.

### How often you get an honest read: the mastery cycle

Under the term topics you'll see one checkbox: **"We travel, so our weeks
aren't always regular."** Most families never need to touch it. Here is what
it changes, and why it exists at all.

Your term topics are scored over a whole term, nine to twelve weeks. That's
a long time to wait to find out whether something is working, and the
learner's guarantee is written in thirty days, so the Progress page also
reports **movement over the last four actual weeks**. Not four weeks of
school: four weeks of calendar, whatever happened in them.

Against that window each topic reads one of three ways:

- **Moved**. There is real evidence your child advanced on it recently.
- **(no mark)**: worked on, no visible movement yet. This is normal and it
  is not a warning. Plenty of real learning looks like this for weeks.
- **"had no notes in the last 4 weeks"**: nothing was recorded at all.
  **This is a note about the plan, not about your child.** It almost always
  means the subject isn't coming up often enough for that topic to surface,
  and the fix is in your schedule rather than in anything they need to do.

**What this deliberately is not.** There is no deadline attached to the
window, no target, and nothing your child has to finish inside it. It bounds
*how far back we look*, never how fast anyone has to be, and your child
never sees it. Nothing resets when four weeks are up; it simply rolls, the
way the last four weeks always does.

**So what is travel mode for?** If your family is away often, four calendar
weeks may not hold enough lessons for anything to show, and you'd see "no
notes" for topics that are genuinely fine. Ticking it reveals a second
control, **"Report movement over"**, where you choose three, four, five, or
six weeks so the same evidence has room to accumulate. It changes nothing whatsoever about how your child is taught:
only how far back the Progress page looks. Turn it off when you're home and
the window returns to four weeks on its own; you don't have to remember what
it was.

### The stated time commitment, and what it is meant to buy

This is deliberate and worth reading before you commit a term to it. A
mastery-based outcome is a claim about *consistency over time*, so the time
has to be named rather than left to whatever fits.

| Preset | Instruction | Session length | Breaks |
|---|---|---|---|
| Book Companion | 65 min | 75 min | 10 min |
| A Bit More Structure | 100 min | 110 min | 10 min |
| **Full Daily Plan** | **185 min** | **215 min** | **30 min** |

**Bede now watches the clock so your child isn't cut off mid-task.** Near the
end of a subject's block it stops starting anything your child couldn't
finish — no request to tell a passage back, no invitation to write or draw —
and winds up whatever they're already working on instead. Before this, Bede
had no idea how much time was left and could open a five-minute narration
with one minute on the timer, which then stopped the child mid-sentence.
Bede never mentions the clock to your child and never tells them to hurry;
the pacing is its job to manage quietly, not something they should feel. It
uses whichever limit comes first, so a child two minutes from the end of the
whole session is treated as having two minutes, not a full subject block.

Session length is wall-clock and includes the mandatory 10-minute break
after every hour. That's why it always exceeds the instruction figure.
Each preset's session length is now **derived from its own subject list**,
so what you're scheduled to teach and what the day can actually hold are
the same number by construction. (Before this they were set independently
and had drifted: the Full Daily Plan asked for 185 minutes of subjects
inside a 120-minute session, so roughly 75 minutes of it were never
reachable and the day simply stopped mid-subject.)

The setup page now shows both figures together, `185 min / 185 min`, and
warns you if your subject choices exceed what your session length allows,
telling you exactly how much longer the session would need to be.

**What 185 minutes a day is intended to produce.** Run consistently, five
days a week:

- **Mathematics**: real, evidenced per-skill mastery. This is the one
  subject where "mastery-based" is literally true rather than a manner of
  speaking. Expect a first honest read within about a week of daily work,
  and a meaningful picture within a term.
- **Written composition**: a real rubric rollup from narration
  assessment, and the fastest to calibrate of anything Bede measures.
- **Phonics** (K–2 only): real but opportunistic; it accumulates slowly
  because it is woven into Language Arts rather than drilled.
- **Latin and Greek** (when your child takes them, any grade): a real
  record of the language itself, shown as its own row on the Progress page.
  What is recorded grows with the grade: saying the words, what they mean
  and (in Greek) the letters from kindergarten; English words from the
  roots, the endings and (in Greek) writing words in our letters from
  grade 3; translating a known line from grade 6; parsing a sentence and
  comparing translations from grade 9. Never anything about faith. The record
  fills from Bede's own in-lesson check-ins and from the practice rounds
  below. To stop the check-ins (the rounds still count), set
  `NEW_EVIDENCE_ENGINES_ENABLED=false` in your `.env` and restart. In those lessons Bede may also offer a short **Latin Practice** or **Greek
  Practice** round (Watch, Together, Your turn) built only from the fixed
  Latin and Greek texts; the same practice setting that governs Sound Time
  governs it, and a round records at most three answers per sign-in.
- **Other language exposure**: a *readiness* signal, deliberately coarse.
  It tells you whether a child picks up and retains a word met in History,
  Saints or Art & Music, not whether they are proficient.
- **Everything else**: history, science, nature study, art & music,
  saints, scripture, living books, and logic. Is measured the Charlotte
  Mason way: by whether your child can narrate back what they met. That is
  your judgment, not a number, and it is not a gap in the software.

**Two honest caveats.**

First, Bede's calibration thresholds are not yet tuned against real
family outcomes: the code says so. Treat early mastery figures as
directional rather than precise.

Second, **185 minutes is a grades 6–8 figure.** Mater Amabilis is explicit
that young children get short lessons, and a Kindergartener should not be
sitting three hours of instruction. For K–2, shorten the day deliberately:
pick fewer subjects, or lower the session length and let the preset warning
tell you what won't fit. The app enforces a 4-hour structural ceiling and a
break every hour for every child, but it will not tell you that your
5-year-old's day is too long. That judgment stays yours.

   Whichever you pick, Bede is a partner in your family's teaching, not a
   replacement for it: see **[docs/SOCRATIC_METHOD.md](SOCRATIC_METHOD.md)**
   for what "Socratic" actually means in practice and how to ask the same
   kind of question yourself, alongside Bede.

   **Faith content is two separate, optional subjects. Pick whichever fits
   your own church.** Morning Time always includes Bible reading, hymns, and
   prayer for every family. Beyond that, the subject list offers **Scripture
   & Bible Study** (Bible heroes, memory verses, and doctrine in Bede's own
   denomination-neutral voice: Bede teaches Scripture itself and the moral
   law it plainly teaches, without asserting one church's specific doctrine
   as settled fact) and **Saints & Catechism** (hagiography and the Catholic
   Church's teaching, drawing on the Ignatius Press *Faith and Life* series).
   Enable either one, both, or neither: whichever matches how your own
   family and church already teach the faith.

   **St. Thomas Aquinas in Saints & Catechism.** Bede can tell his life as a
   story (the quiet student called "the dumb ox" who became one of the
   Church's great teachers) and his big idea, that the world points back to
   God, at your child's level: wonder at the chain of seeds and trees for
   K–2, a line of falling dominoes that needs a first push for 3–5, and his
   five ways, one line each, from 6th grade up. Bede leads with his story in
   the week of his feast, 28 January, unless your note for that day points
   elsewhere, and otherwise tells it when your lesson or your child brings
   him up. The explanation of his argument is Bede's simplified retelling,
   not a quotation; it comes from the *Summa Theologiae*, First Part,
   Question 2, Article 3, if you would like to read the original. Bede never treats either
   module as a substitute for your own pastor, priest, or church's teaching.

   **Latin & Christian Foundations is a third, separate optional subject,
   and it's for every Christian family, whatever your tradition.** It
   teaches real Latin K–8, built around the vocabulary all Christians hold
   in common: *Fides* (faith), *Spes* (hope), *Caritas* (love), *Sapientia*
   (wisdom), *Veritas* (truth), and *Ora et Labora* (prayer and work): all
   hanging on Christ's own summary of the whole law, in the Latin of the
   Vulgate:

   > *Diliges Dominum Deum tuum ex toto corde tuo...*
   > *Diliges proximum tuum sicut teipsum.*
   >
   > "Thou shalt love the Lord thy God with thy whole heart...
   > Thou shalt love thy neighbour as thyself."

   Nothing specific to one tradition is taught in this subject: no
   devotion to the saints or to Mary, no sacramental theology, no prayers
   for the dead, no particular church's structure or authority. A family
   that doesn't hold those can run this subject start to finish and never
   meet them; a family that wants them has Saints & Catechism available as
   its own separate subject. If your child asks Bede a doctrinal question
   that divides Christian traditions, Bede answers the *language* part if
   there is one and sends the rest to you and your own pastor, priest, or
   minister: same rule as every other faith content in Bede.

   How much Latin your child actually does depends on their stage, and it
   is deliberately unhurried:

   - **K–2**: ear only. Your child hears a word, says it back, and learns
     what it means in one short sentence. Nothing is written, spelled,
     parsed, or translated, and there's no grammar at all. Two or three
     words is a full lesson.
   - **3–5**: words and roots. The same spoken habit, plus what the word
     means and which English words grew out of it (*veritas* → verify,
     verdict; *fides* → fidelity, confide). Short Latin copywork by hand
     starts here.
   - **6–8**: sentences. Your child meets a whole Vulgate verse, works out
     who's doing what to whom from the word endings, and translates it into
     their own English before comparing with a printed translation.

   The lesson block is 10 minutes: the shortest in the curriculum on
   purpose. A few words met properly beats six words drilled.

   Two things worth knowing:

   - **Bede never improvises Latin.** Every Latin word, phrase, and verse
     Bede shows your child is quoted from a fixed, pre-reviewed catalog
     checked against published Vulgate editions, never recalled from
     memory. In an inflected language a single wrong ending changes the
     grammar, and a child can't catch the error. If your child asks for
     Latin Bede wasn't given, Bede says honestly that it would want to
     check rather than guess.
   - **Pronunciation is Ecclesiastical (Church) Latin**: the pronunciation
     used with sung and prayed Latin, and the one most Christian-classical
     programs teach. If your family uses a program teaching Classical
     (restored) pronunciation, Bede will not correct your child for saying a
     word the other way; your own program is the authority.

   **Greek & New Testament Foundations is the companion subject to Latin,
   and for some families it's the more compelling of the two.** Where the
   Vulgate is a *translation*, Koine Greek is the language the New
   Testament was actually written in. If reading Scripture in its own words
   matters to your family, that's the whole argument. It's also the one
   classical language that serves Orthodox families, who aren't served by
   Saints & Catechism (Catholic in scope) or by Latin.

   It teaches the same six virtues as Latin, in the original: **πίστις**
   (faith), **ἐλπίς** (hope), **ἀγάπη** (love), **σοφία** (wisdom),
   **ἀλήθεια** (truth), and **λόγος** (word, reason), and four of them use
   the *same anchor verse* Latin does. A child taking both subjects meets
   one verse in two languages and can see for themselves that Latin's
   *caritas* is translating Greek's *ἀγάπη*. That's the payoff of running
   them together, and it's built in deliberately.

   The stages differ from Latin's in one important way, because Greek has
   its own alphabet:

   - **K–2**: **the alphabet is the whole subject**, and that's a feature.
     Two or three letters a session: their names, sounds, and shapes,
     traced in the air or on paper. The payoff lands immediately: the word
     *alphabet* is alpha plus beta, and Christ calls himself the first
     letter and the last (Revelation 22:13). Concrete and delightful in a
     way abstract vocabulary isn't at that age.
   - **3–5**: reading and transliterating. Your child turns λόγος into
     "logos" and back. Then the roots: a child who owns *logos* owns every
     *-ology* word they'll ever meet.
   - **6–8**: reading short New Testament phrases, the definite article,
     and translating the Great Commandment from Matthew's own Greek.

   Also 10 minutes, like Latin. A family running both gets 20 minutes of
   classical language a day: already more than most K–8 homeschool days
   give it.

   Three things worth knowing:

   - **Bede never shows bare Greek.** The transliteration and the English
     always appear beside it, so a child who can't yet read the alphabet is
     never handed a wall of letters with no way in.
   - **Bede takes no side on Greek manuscripts.** The Textus Receptus
     (behind the KJV) and the modern critical text (behind the ESV and NIV)
     differ in places, and Christians differ about which to prefer. Every
     Greek text in this subject was chosen because *both traditions read it
     identically*, so the question never has to come up in front of your
     child. If your student raises it, Bede says Christians differ and
     sends them to you and your pastor.
   - **Pronunciation is Erasmian, and Bede is honest that it's a
     convention**: the system classical schools and Memoria Press use,
     not a reconstruction of how Greek actually sounded. If your child says
     these words the way your own parish or program says them (Modern or
     Byzantine pronunciation, as an Orthodox or Greek-heritage family
     would), Bede will not correct them.

   **Logic is the second art of the trivium, taught directly, and it is
   deliberately not offered before 3rd grade.** Clear thinking is what the
   subject gives your child, not part of its name. Formal
   reasoning at K–2 is exactly the premature abstraction classical
   education warns against: a Grammar-stage child is gathering the world,
   not auditing it. The card simply doesn't appear for a K–2 student, and
   if one somehow reaches the server it's dropped.

   - **3–5**: informal and entirely spoken. No fallacy names, no
     syllogisms, no technical vocabulary. Just a handful of questions your
     child learns to ask out loud: *"Is that true always, or just
     sometimes?"* *"How do you know?"* *"Did it happen because of that, or
     just after it?"* One of them comes from St. Thomas Aquinas: *"What's
     the best reason someone might disagree?"*, the habit his great book
     is built on, practised on everyday things. If your child starts asking
     "how do you know?" unprompted, the stage has done its whole job.
   - **6–8**: formal. Premises and conclusions, the two safe argument
     forms and the two classic mistakes, and the named fallacies (ad
     hominem, straw man, false dilemma, circular reasoning, and the rest).
     The idea Bede returns to most: **valid and true are not the same
     thing.** An argument can be built perfectly and still reach a false
     conclusion, because a premise was false. Your student also meets the
     *Summa Theologiae* once in the rotation: the five-part shape of one of
     its articles (the question, the strongest objections, the reply from
     authority, the answer, and a reply to each objection), on Aquinas's
     own question "Whether God exists?". Bede teaches how the article is
     built and how Aquinas answers every objection fairly, and then why
     his argument holds: for example, that he means a chain where each
     thing moves only while something moves it, which no length of chain
     can explain without a first mover. Bede explains rather than
     persuades: it helps your child, and you, reach your own conclusion,
     never pressures, and leaves what your family believes about God with
     you and your church.

   15 minutes: longer than the language blocks, because a single argument
   judged properly needs your child to reason out loud, be wrong, and be
   walked back through it.

   **Three things this subject is built to protect**, and you should know
   about them because they're the real risk of teaching a child logic:

   - **Logic is for finding what's true *with* someone, never for winning
     against them.** A child newly able to say "that's a straw man" has
     been handed a weapon. Bede says this often and means it.
   - **Bede will not coach your child in arguing against you.** If your
     student starts turning these tools on your instructions or your
     church, Bede redirects, warmly, but firmly, and points out that the
     first person to test an argument on is yourself. A disagreement at
     home belongs to your family, not to a logic lesson.
   - **Bede takes no side on contested political, moral, or religious
     disputes**, however logically the question is dressed up. It teaches
     the *form* using deliberately dull examples (weather, animals,
     chores; the one Summa article above is the single exception) and sends the substance back to you and your own pastor,
     priest, or minister. Your student also learns something worth
     knowing here: naming a fallacy in someone's argument does not show
     their conclusion is false.

   Bede also never invents arguments for this subject: every syllogism and
   fallacy example is fixed and worked out in advance. An invalid argument
   can look perfectly sound, and catching that is precisely what your child
   is still learning to do.

   **What Logic records.** The Progress page has a **Logic** row for
   grades 3–12 (never K–2). It shows what your child knows and can do in
   reasoning: at 3–5 the moves above (telling a reason from a claim said
   again, always or just sometimes, after versus because, spotting a
   contradiction, how we could check a claim, stating the other side
   fairly); from 6th grade the formal material (all-and-some arguments,
   if-then arguments, valid versus true, the named fallacies, and the parts
   of a disputed question). It never records whether your child agrees with
   any conclusion, whether an argument convinced them, anything about their
   faith, or how kind or humble they are. The row fills in slowly, since
   Logic is one short block, and says so while it is still forming. It
   fills from two places: Bede's own notes during Logic lessons, and
   Reasoning Practice below, whose answers are checked by code. To turn
   Bede's in-lesson notes off, set `NEW_EVIDENCE_ENGINES_ENABLED=false` in
   your `.env`; Reasoning Practice keeps recording either way.

   **Reasoning Practice** 🧩. In a Logic lesson, Bede may offer a short
   round at most once a session: your child watches one worked question,
   does one together, then three on their own by tapping. Every question is
   one of the fixed examples above, and every answer is checked by Bede's
   own code, never by the AI (whether an argument holds is worked out from
   its shape). The questions ask only how an argument is built or what a
   reasoning move does, never what your child believes. A question right on
   the first try counts a little toward the Logic row, right on the second
   try half as much, and one where the answer had to be shown counts for
   nothing; only the first round each time your child signs in counts, and
   nothing they tap is kept beyond that. There is nothing to turn on: it
   comes with Logic.

   Once you enable Scripture & Bible Study or Saints & Catechism, a
   **Church Tradition** field appears under that student's "session context"
   panel (the same collapsible section as Current Unit and Faith/Virtue
   Focus): a dropdown with Catholic, Orthodox, Protestant, and
   Non-denominational Christian, or "Prefer not to say". If you typed a
   tradition there before the dropdown existed (say, "Baptist"), it is kept
   and shown as its own choice. It doesn't change which subjects are taught; it
   just helps Bede avoid assuming devotional practices or doctrine outside
   your own tradition (e.g. not assuming Marian devotion or a specific
   catechism's structure for a family that hasn't enabled Saints &
   Catechism). Choose "Prefer not to say" and Bede simply won't assume any particular
   tradition beyond what your subject choices already signal.

   **If you choose Catholic and Saints & Catechism is in the child's plan**
   (both are needed; choosing Catholic alone does nothing, and neither does
   having Saints & Catechism with another tradition), Bede adds a few
   traditional devotions to Morning Time and Saints & Catechism, and only there. Using your child's own device
   clock, the day's opening prayer is a Marian prayer for that hour (the
   Angelus around 6:00, 12:00 and 6:00 in the evening, another in the morning
   and afternoon), and the closing prayer is the Hail Holy Queen. If the
   device sends no hour, Bede uses its usual daily prayer. From June (the nine days before the Sacred Heart) it may offer the Favorite Novena to the Sacred Heart, and from December 25 to January 2 the Novena to the Holy Name of Jesus. In January, May and
   June it may offer the Litany of the Holy Name, the Litany of Loreto or the
   Litany of the Sacred Heart, and from December 16 to 24 the Novena in
   Preparation for Christmas. It may also offer the Divine Mercy Chaplet, and from Good Friday
   through the Saturday before Divine Mercy Sunday the "Divine Mercy Novena — daily intentions with the Chaplet": each day
   names that day's intention in Bede's own words, then the Chaplet (it is not the
   Diary's own daily prayers). Catholics ask Mary to pray for us, and Bede
   teaches it that way: it never says a prayer will bring a result, never tells
   a child they must pray, never counts prayers or days, and sends questions
   about belief to your priest or deacon. The prayers are quoted word for word
   from the old prayer books and the 1958 leaflet named in docs/CONTENT_CONTRIBUTING.md.
   **Asking is different from being invited.** Whatever church tradition you
   chose, or none, Bede has the exact words of the Divine Mercy Chaplet, every
   novena it holds (Christmas, Sacred Heart, Holy Name, Divine Mercy and the Holy
   Face of Jesus, on any day, not only in their nine days) and the Rosary's prayers
   in Morning Time, Scripture & Bible Study and Saints & Catechism, so if your
   child (or you) asks to pray or learn one, Bede answers from its own judgement
   and its constitution, using those exact words. A novena is prayed one day at a
   time: the Sign of the Cross, the opening prayer, then that day's part, and Bede
   waits until you are ready for the next. It is prayer, not a lesson. Bede never
   names or starts a novena it doesn't hold.
   **Evening prayers, in any subject.** If your child (or you) asks to pray at
   night, Bede can pray a short Night Prayer, the prayer to the Guardian Angel,
   or an evening examination with them, in any lesson, at any grade, whatever
   your tradition. Every word comes from two old prayer books (Gahan's *Complete
   Manual of Catholic Piety*, 1844, and Lings's *Our Monthly Devotions*, 1899).
   The examination keeps the book's steps with quiet pauses: what was good
   today, where did I fall short, thank God. Bede never asks your child to say
   what they did wrong, never comments on it, and keeps nothing. Afterwards it
   goes back to the lesson only if your child wants to. English only; in Spanish
   Bede prays the Spanish Our Father, Hail Mary and Glory Be and points to your
   family's prayer book for the rest.
   **These new prayers are in English only.** In a Spanish session Bede uses
   the Spanish Hail Mary and Memorare it already has, or its usual Spanish
   daily prayer, and tells the child the other prayers are in your family's own
   prayer book, because no Spanish wording could be checked. The novena, the
   litanies and the Angelus are therefore not available in Spanish yet. Choose
   anything else, or "Prefer not to say", and nothing changes.

   One boundary on that field: Bede teaches Scripture, saints, and faith
   content from the historic Christian faith shared across the Catholic,
   Orthodox, and Protestant traditions. It won't adapt its own teaching to
   a group built on a modern individual's claimed revelation alongside or
   in place of the Bible, such as Jehovah's Witnesses or Mormonism/the
   Book of Mormon. If you type one of those into the field, Bede simply
   keeps teaching from that shared historic ground, the same as if you'd
   left the field blank. It never says anything about this to your child,
   and it is not a judgment on your family's own beliefs. It is only a
   decision about what Bede itself teaches from.

   The same panel also offers a **Primary Bible Translation** dropdown
   (KJV, NKJV, ESV, NIV, NASB, NLT, CSB, RSV-CE, NABRE, NRSV-CE, or
   Douay-Rheims) whenever Morning Time, Scripture & Bible Study, Saints
   & Catechism, Latin & Christian Foundations, or Greek & New Testament
   Foundations is enabled. (Latin and Greek are included because they show
   the English alongside their own text; neither is included in the Church
   Tradition field above, since their content is the shared Christian
   inheritance and never needs a denominational label.)
   This is narrower than Church Tradition. It
   doesn't say what your family believes, just which translation's wording
   Bede should favor when it quotes or paraphrases a Bible passage, so it
   sounds like the same Bible your child already reads at home. Leave it
   on "No preference" and Bede quotes Scripture from its own knowledge
   without favoring any particular translation's phrasing.

   The panel also has a **What Helps This Child** field: always available,
   not tied to any subject. Type in (or tap a chip for) anything you
   already know makes a lesson go better for this particular child. The
   chips cover six kinds of thing, and you can add your own wording for
   anything they miss:

   - **Pace and how a lesson comes across** — more time to answer, shorter
     passages, answering out loud instead of writing, having a passage read
     aloud, one step at a time, frequent short breaks, instructions
     repeated before starting, numbers and letters said one at a time.
   - **Knowing what's coming** — Bede says what's next before starting, and
     keeps the same routine each session. For a child who spends part of
     themselves bracing for a surprise, this gives that part back.
   - **Knowing what's being asked** — one direct question rather than an
     open one, and saying what a good answer would include. Bede's whole
     method is open Socratic questioning, which is also the hardest shape
     to answer if you're not sure what's wanted.
   - **Time to think** — the question first, then quiet. Different from
     "more time to answer," which is about how long your child may take
     once they've started.
   - **Moving** — a movement break partway through.
   - **Holding onto it** — a recap of what was just covered before being
     asked about it, and being allowed to look back at the book while
     telling it back.

   You can list up to ten. It's deliberately not more: Bede is told to
   *follow* these, and a list long enough to dilute each one is worse than
   a short list it actually holds.

   **Bede teaches the same material to the same standard.** This changes
   *how* a lesson is delivered, never *what* is taught and never how the
   work is judged. Removing an obstacle between your child and the
   material is help; removing the material is not, and Bede is told so
   explicitly. A child given more time is still expected to do real work,
   and what they produce is still measured against what the task actually
   asked for.

   **Bede never mentions it to your child, and never guesses at a reason
   for it.** Your child experiences a lesson that fits them, not a lesson
   they can tell has been adjusted. "Let's take this one step at a time"
   is something Bede will say. "Because reading is hard for you" is
   something it will not, ever. And Bede will not name, guess at, or imply
   a diagnosis — to your child or to you. You have told it what helps; you
   have not told it why, that isn't its question to answer, and it isn't
   qualified to answer it.

   **Telling it back has more than one route.** Narration — your child
   saying back in their own words what they just learned — is the heart of
   this method, and it's also the hardest thing to do: recalling freely,
   out loud, with nothing in front of you. If that's out of reach on a
   given day, Bede doesn't drop it and doesn't settle for less. It takes
   another way in: telling it back with the book open, telling just one
   part, answering two or three specific questions instead, drawing it
   first and then talking about the drawing, or Bede starting the retelling
   and handing it over mid-sentence. Each of those still ends with your
   child telling it back, and what they give is judged against what Bede
   actually asked for — a child asked for one part who gives one part well
   has done the work, and is told so exactly as any other child would be.

   **What this is not.** Bede is a tutor. It is not special education, not
   therapy, and not a reading intervention — it doesn't replace a
   structured literacy program, speech therapy, or occupational therapy,
   and it shouldn't be chosen instead of one. What it offers a child who
   learns differently is patience that doesn't run out, a pace set by them,
   and accommodations held quietly enough that the lesson simply fits.

   You don't need a diagnosis to use this. If you have one, you don't need
   to share it — describe what helps and that is enough. If you suspect
   something and don't know, that is a conversation for your pediatrician
   or an educational specialist, and this field works perfectly well in the
   meantime.

   Below that is a **Reading and Breaks** panel, which is the other half of
   the same idea. "What Helps This Child" changes what Bede *says*. These
   three settings change what the screen *looks like* and how often it
   offers a pause — because for a child whose obstacle is reading the
   screen rather than understanding the lesson, no amount of careful
   wording helps. They are per-student, so they follow your child to
   whatever tablet they sit at, and every one of them starts off.

   **They are not equally well supported, and the panel says so on each
   one** — because "letter spacing has real evidence behind it, line spacing
   is general guidance" is exactly the thing you have no way to know, and
   identical-looking controls would imply equal promises.

   **Text size is not in this panel, deliberately.** You already have it, and
   in a better form: the small **text-size button** (a **T** icon) in the top-right corner
   of every screen. It scales the whole app (87.5% up to 200%), it is one tap from
   wherever your child is, and your child can reach it themselves. A
   per-student copy of it briefly existed here and was removed rather than
   left as a second, weaker control for the same thing. The evidence is written up in
   `docs/ACCESSIBILITY_RESEARCH.md` if you want to check it yourself.

   - **Space between letters** (Normal / Wide / Wider). **The one with real
     evidence behind it.** In a study of dyslexic children aged 8-14, extra
     letter spacing doubled reading accuracy and made reading more than 20%
     faster, and the result held across two different languages. It widens
     the space between words at the same time, deliberately: pushing
     letters apart without pushing words apart makes it harder to see where
     one word ends. If you try one thing on this panel, try this.

     **Your child can adjust this one on their own tablet, too.** What you
     set here is where they start, and it is what every device shows until
     someone changes it. If your child finds a wider setting easier while
     they are reading, they can change it themselves from the reading
     button in the corner of the screen — on that tablet only, and without
     touching what you set. Two things follow from that, both deliberate:
     their change never comes back and edits your setting, and **the moment
     you change this setting yourself, yours takes over again** on every
     device. You always have the last word; they just don't have to come
     and find you mid-page.
   - **Space between lines** (Normal / Relaxed / Loose). Helps some readers
     keep their place when their eye travels back to the start of the next
     line. Honestly, this one rests on general readability guidance rather
     than on a study of children like yours. Worth trying, not worth
     promising. Your child can adjust this one
     themselves as well, on the same terms as above.
   - **Offer a break every 20 minutes** (a checkbox). Bede already offers
     younger children an optional pause at the 20- and 40-minute marks,
     dismissible, never forced. That offer used to be available only to
     grades K-3, which meant a twelve-year-old who does better stopping
     every twenty minutes couldn't have it at all. This checkbox makes it
     available at any grade. It is not a claim that more breaks improve
     attention — it removes an age limit on a choice that is yours to make.
     It cannot shorten, skip, delay, or extend past the mandatory ten-minute
     break every hour, which stays exactly as it is for everyone.
   - **Learning sprint length** (a dropdown: Usual, 20 minutes, 30 minutes,
     1 hour). A learning sprint is one focused stretch of work before Bede
     offers a pause. Pick the length that suits this learner. With 20 or 30
     minutes, Bede offers a short pause at the end of each sprint, at any
     grade; the child can take it or keep going. With 1 hour, Bede offers
     no pause and the sprint runs to the required hourly break. **Usual**
     leaves things as they were: an offer every 20 minutes for grades K-3
     (or any grade with the checkbox above), none otherwise. The required
     ten-minute break every hour does not change, and Bede never tells the
     child a sprint is ending or hurries them to finish.

   **There is deliberately no dyslexia font, and no "dyslexia mode."** The
   special fonts sold for this — OpenDyslexic and similar — have been
   tested, and they don't improve reading rate or accuracy; sometimes
   children read slightly *worse* with them than with ordinary Arial. The
   International Dyslexia Association's own position is that no reliable
   evidence supports them. Bede won't ship you something that doesn't work
   just because it is the thing everyone asks for. And no setting here is
   named after a condition, because naming one would mean this software
   was holding a diagnosis — which is yours and your doctor's, never a
   tutoring app's.

   **Your child is never told any of this is on.** Same rule as the field
   above: the lesson simply fits, and there is nothing on screen announcing
   that it was adjusted for them.

   **For a fuller walkthrough** — which settings to reach for first, what to
   try for a child who reads slowly, loses their place, can't get started,
   or runs out of attention, and what Bede honestly cannot do — see
   **[docs/SPECIAL_NEEDS.md](SPECIAL_NEEDS.md)**.

   The panel also has a **Curriculum Resources You Already Use** field:
   always available, not tied to any one subject, since a family's
   curriculum choices span math, writing, phonics, and more, not just
   faith content. Type in (or click a quick-pick chip for) any publisher
   or program your family already uses: Memoria Press, Classical Academic
   Press, Well-Trained Mind Press, Institute for Excellence in Writing,
   RightStart Mathematics, Logic of English, or your own entry for
   anything else. Bede will lean into familiar terms and general approach
   where they naturally overlap with how that resource teaches something
   (for instance, RightStart's abacus-based math, or Logic of English's
   phonogram approach), but it never claims to know or reproduce that
   publisher's actual lesson content, since Bede was never given their
   materials to draw from.

   Right below it is a **Character Virtues Your School Emphasizes** field:
   also always available, also not tied to any one subject. If your
   family belongs to a school, co-op, or program with its own named
   character-formation framework, type in (or click a quick-pick chip for)
   the virtues it emphasizes — Courage, Humility, Wonder, Attentiveness,
   Honesty, Gratitude, Perseverance, Kindness are offered as a starting
   point, but this is not a closed list; type your own if your program
   names different ones. Bede will occasionally connect what's already
   being studied to one of these — a historical figure's Courage, the
   Wonder a discovery invites — the way it already does for faith
   connections, when a lesson genuinely offers a natural opening. It is a
   lens for talking about the material, never a rating of your child:
   Bede does not score, track, or tell your child whether they personally
   showed one of these virtues in a given moment, and this list is
   entirely separate from Bede's own constitution (the theological virtues
   and gifts of the Holy Spirit that govern Bede's own conduct — see
   `docs/CONSTITUTION.md`).
4. Toggle **voice required** off only for a student who can't do voice verification
   (e.g. a very young or non-verbal child). This makes their login PIN-only.
5. If you chose **English and Spanish (Español)** when you set up Bede (the
   question "Which languages will your family use with Bede?"), a **Sex** field
   appears for each student: Male or Female. This isn't optional once the toggle is
   enabled: Spanish, Italian, and Polish all require it to address your
   child correctly (the difference between "bienvenido" and "bienvenida,"
   for instance), and any student could be logged into in that language on
   any given day, not just the ones you expect to use it, so setup won't
   let you save a student without it set. On an English-only deployment
   (the default, no toggle offered at all), you'll never see this field at
   all.
6. Set the **session length** if the starting point you chose doesn't quite
   suit. Every session ends on its own when this time is up. The overall
   ceiling is four hours. That's built in and cannot be raised, whichever
   starting point you picked.
7. Decide whether to **lock chat appearance**. The lesson's **More** menu (top
   right of every lesson) has a **Background theme** row where a learner can
   pick a background theme and the color of their own speech bubbles. If
   choices like that pull your child away from the lesson (children with
   attention challenges especially), turn the lock on: that row disappears
   from their sessions entirely. You can still open a session
   yourself as the parent, set a look you both like, and leave it locked.
8. Fill in **Pick up where we left off** for any lesson that got interrupted:
   see the section below. Skip it for a subject that's starting fresh.
9. Save, then from the **Pod Dashboard**, enroll each child's voice: they'll record
   the passphrase three times. This only needs to happen once per child.

**Setup opens on the plan you saved last time.** You don't rebuild the pod from a
blank page every morning. When you log in as a parent, Setup loads each student
exactly as you last saved them: subjects, term topics, session length, notes and
all, so a normal school day is a matter of adjusting the one or two things that
changed and saving again.

**Picking up an interrupted lesson: "meet me where I am."** Life interrupts
lessons. A chapter ends halfway, a math page gets abandoned when a sibling needs
something, a day just runs out. Without being told, Bede would open that subject
the next morning as though it were brand new: introducing it, then spending your
child's first few minutes asking where they got to and what they remember. That's
the seam this removes.

On each student's card there's a **Pick up where we left off** panel. Add a note
for each subject that needs one:

- **Subject**: chosen from the subjects you've selected for that student, and
  nothing else. There's deliberately no free-text topic box: a resume note can
  only ever point at one of the subjects Bede teaches, so it can't be used to
  introduce material that isn't already part of the curriculum. (If you pick a
  subject and later remove it from the student's list, the panel warns you and the
  note is simply not used.)
- **Where we stopped**: the one thing Bede genuinely needs. Write it the way
  you'd tell a tutor stepping in for you: *"We read to the end of chapter 4:
  Christian has just reached the Palace Beautiful."* Be specific; a vague note
  produces a vague opening.
- **Take it up here** *(optional)*: what you want done next, if you have
  something particular in mind: *"Chapter 5, then a written narration."* Leave it
  blank and Bede chooses the next step himself.
- **What was hard** *(optional)*: where your child struggled last time: *"Kept
  mixing up Christian and Faithful."* Bede will slow down there instead of
  rediscovering the difficulty from scratch.
- **Date** *(optional)*: the day of the lesson you're resuming, so Bede can tell
  a thread picked up this morning from one dropped three weeks ago.

You can add one note per subject. Once saved, that subject opens mid-thread: Bede
names where you left off in a sentence and goes straight to his first real
question. He won't ask your child what they were reading or how far they got.
You've already told him. (If Bede has also quietly noticed its own resume point
from a past session: see "Where a subject left off" later in
this guide: your own note always wins; Bede follows yours instead.)

Three things worth knowing about how Bede treats these notes:

- **He's honest about where the note came from.** If it comes up, Bede will say
  plainly that you told him where they stopped. He won't pretend to remember the
  lesson himself. Apart from the short reminder described under "Where a subject
  left off", he keeps no memory of past lessons.
- **Your child's own account wins.** If your child says they already finished that
  chapter, or never got that far, Bede believes them, adjusts, and carries on from
  where they actually are, without arguing and without putting your child in the
  middle of a disagreement with you.
- **A note is context, not a command.** Your notes shape the lesson. You're the
  curriculum director, but they can't change how Bede teaches. Anything in a note
  that reads as an instruction to set a rule aside, hand over answers, or be
  someone other than Bede is ignored, and the lesson goes on. Nothing you type
  here can override Bede's constitution.

Notes stay saved until you change them, so it's worth clearing or updating one
when the lesson actually moves on: otherwise Bede will keep resuming from the
same place.

**The language choice lives on the login screen, not on a student's profile.**
Once you've chosen English and Spanish during family setup (step 5 above), everyone
who logs in, you or any of your children, sees an English/Español toggle right on the login screen
itself, chosen fresh every time. It isn't tied to which child is logging in:
the same child can be in English one day and Spanish the next, and a
bilingual household doesn't need separate profiles for each language.
Whichever is picked, Bede's own conversation (and the weekly prayer, see
below) switches immediately, in that language, for that login. The rest of
the screens, Setup, Dashboard, Progress, are still in English regardless
of the toggle for now; only the login screen and Bede's own words to your
child are translated so far.

**Sessions have a built-in rhythm of work and rest.** After every hour of
learning, a mandatory ten-minute break appears: the screen pauses and invites
your child to step away: be with nature, rest their eyes, or spend a quiet
moment with God, with a small suggestion each time. Nobody can skip it, and
the session picks up where it left off when the break ends. Grades K-3 also
pace each subject in twenty-minute blocks, which suits shorter attention
spans; grades 4-8 work in the hour-long stretches between breaks. You'll see
a countdown in the header shortly before each transition. On top of all
this, you can still set a stricter total screen-time cap per student, with a
longer eye-rest break, from the student's settings.

**Younger children are also *offered* a break every twenty minutes, but
never forced to take one.** A younger child's attention is shorter, but it
isn't uniformly shorter: some six-year-olds genuinely settle into a good
forty-minute stretch, and stopping them dead at twenty wastes the best part
of their morning. So for grades K-3, a small banner appears at the twenty-
and forty-minute marks asking whether they'd like a quick break. Two
choices, one tap each:

- **"Yes, let's pause"**: a full break screen with an off-screen activity
  suggestion, which your child ends themselves when they're ready. There's
  no countdown and no pressure.
- **"No thanks, keep going"**: the banner disappears and doesn't come back
  until the next mark.

This is a suggestion only. **The hourly break remains mandatory for every
grade, and nothing about these suggestions can shorten it, skip it, delay
it, or extend a working stretch past an hour.** A child who waves off both
suggestions simply works to the hour and then gets the same compulsory
ten-minute break everyone else does. Grades 4-8 don't see the suggestion at
all: the hourly rhythm already is their pacing.

**A break that's never returned to logs itself out.** If nobody touches the
tablet for 5 minutes while a break screen is showing, the session ends
automatically and returns to the login screen: whether it's your child's
session or your own. This is separate from (and much shorter than) the
general 30-minute inactivity timeout that applies the rest of the time,
which stays generous so a child reading or thinking through a question
isn't logged out just for sitting still: a break screen is the one moment
there's genuinely nothing left to do on-screen, so a device left unattended
there doesn't need to stay signed in.

**Either way, the screen says so.** Before the 30-minute timeout fires, a
notice appears asking whether you're still there: touching the screen
anywhere clears it and the full window starts over. If the session does end,
the login screen states plainly why: *"Logged out due to inactivity"*, or a
separate message naming the break if that's what happened. Bede is also no
longer counted as idle while it's the one doing the work: a child listening
to a passage read aloud, or waiting on a reply that's still arriving,
counts as active even though nobody is touching anything. Nothing is lost
in any of these cases; signing back in resumes the day's plan.

**Morning Time includes a weekly prayer, word for word.** Once a week, Bede leads
your child through one of the Church's own traditional prayers: the Our Father,
the Hail Mary, and similar universally-known texts: in whichever language was
chosen at login (English, or Spanish if your deployment offers the toggle and it
was selected for that login: see `docs/LOCALIZATION.md`). The wording is fixed
ahead of time rather than improvised in the moment, the same way Bede already
handles the week's poem, so your child hears and learns the same correct words
every time it comes up. This is separate from, and doesn't replace:
the short prayer Bede opens and closes each day's session with (rule 10 of
Bede's persona). That daily opening/closing prayer is also fixed, word for
word, not composed by Bede in the moment: it's picked from a rotating
library of traditional Catholic and wider Christian prayers (the Doxology,
the Serenity Prayer, a Scripture blessing, and others alongside Catholic
devotions like the Prayer of St. Francis), the same "quote it exactly,
never improvise" rule the weekly prayer and poem already follow, so no
prayer your child hears from Bede, on any day, is one Bede made up itself.

**The term selector (in "Term & mastery outcomes") does more than track mastery
topics.** Art & Music picture study follows the Mater Amabilis practice of one
composer or artist per term: which artist is showing is tied to the **Term**
dropdown you set there together with your child's **grade**, not to how many
sessions you've run. Each grade continues the rotation from where the last
one stopped, so a child who moves up a grade meets a new artist in term 1
rather than the same first artist every year. The artists today are
Jean-François Millet, Fra Angelico, John Constable, Raphael, and Auguste
Rodin — Rodin is sculpture, so for that term the picture on the card is a
photograph of a bronze or a bust (The Thinker, The Burghers of Calais, and
others), and Bede talks about it as a statue rather than a painting.

**Within a term, the picture changes every week on its own.** Each calendar
week one of that artist's works is "this week's picture": Bede opens picture
study with it, and the classic look → put away → tell it back happens on that
one. The rest of the term's pictures stay available, so Bede can bring last
week's back to compare or show it again if your child asks, but it will not
simply reshuffle the same handful every session. Advance the **Term** yourself
each time your family's own term or quarter turns over; the weekly picture,
like the weekly poem and prayer above, rotates off the calendar and needs no
action from you.

**The Progress page now has a Music knowledge row, and there is one thing it
deliberately will not tell you.** As your child listens across the weeks, Bede
notices what they have come to *know* about the music: which instruments they
can pick out, whose music it is, roughly when it was written, how the piece is
put together. That row fills in slowly on purpose, because music is one
listening lesson a week, so expect it to say "still getting to know your
learner" for the first couple of weeks.

What it will never show you is whether your child *liked* the music. Bede does
not score that, and there is no hidden field for it. Whether a piece moved your
child, whether they found it beautiful, whether they would choose it again: that
belongs to them, and putting a number on it would be both false precision and
not Bede's place. Bede still delights in the music with your child; it simply
never writes that part down. If you want to know whether they love Bach, ask
them.

**Picture study and music for grades 9-12 are on unless you turn them off.**
They are newer areas where Bede estimates what your child knows, and they record
by default. To turn them off, set `NEW_EVIDENCE_ENGINES_ENABLED=false` in your
`.env` and restart Bede: it then stops recording them and the Progress page no
longer shows a Picture study row. Set it back to `true` (or remove the line) to
turn them on again. Every other area records as usual either way.

**Beside the Music row is a Picture study row, built the same way.** As your child looks
at the term's paintings and sculptures, Bede notices what they have come to
*know* about them: what the picture actually shows, who made it and something
of the artist's life, how it was made (paint, fresco, bronze or marble), when
and where it was made, and how one work compares with another. Like music, it
is one lesson a week, so it fills in slowly. It never records whether your
child liked a picture, whether they have "good taste," how well they draw, or
anything about their faith, even though much of this art is sacred. Bede
still enjoys the picture with your child; it simply never writes that down.

**For grades 9-12, both rows follow the year's fine arts course.** Music
records notation and harmony, listening analysis, form, styles and periods,
and music in its time, and picture study records visual analysis, media and
technique, movements and periods, art in its context, and comparing works,
each only where that grade's course teaches it. Your teenager's own
songwriting, drawing and portfolio work is never scored here.

**The Progress page also has a Science row and a Nature study row.** In
Science, Bede notices what your child knows and can do: whether they say what
they saw before what it means, can measure and read a simple chart, can explain
how to test an idea fairly by changing one thing at a time, can back a claim
with something they observed, and what they know about living things, the earth
and sky, and how things move and change. In Nature Study, Bede notices whether
they look closely, can name the living things around them, keep a useful record
(what, a label, a date, where), compare and sort what they find, notice the
seasons and life cycles, and understand how living things depend on their place.
Both rows fill in slowly, one observation a lesson at most, and Bede never
invents an experiment or an outing to produce one.

The Science row only ever reflects what your child's year teaches. From
kindergarten through grade 8, each year has its own science plan covering
living things, the earth and sky, and how things move and change. Through
grade 7 each of those is one term's focus, with its own books; grade 8
follows the order of the 36-week Grade 8 science course. The ways of working build up a year at a
time: observing from kindergarten, measuring from grade 2, fair tests from
grade 3, and explaining with evidence from grade 4. So a kindergartner is
never marked on a fair test their year has not reached yet. Alongside the
Mater Amabilis titles, most years' science books include some chosen for
this curriculum; those are all in the public domain and free to read online
at Project Gutenberg or the Internet Archive.

What neither row will ever show you is how curious or full of wonder your child
is, how much they love being outdoors, or how good their nature-notebook drawings
look. Bede still wonders and delights with them, and never corrects a drawing;
it simply does not score any of that. Nothing about your child's faith, or how
they think about God's creation, is recorded either.

**From grade 3 the Progress page also has History and Geography rows.**
The History row is on by default. Whoever runs your Bede can turn it off by
setting `NEW_EVIDENCE_ENGINES_ENABLED=false`, which stops Bede recording History
and hides the row. While it is on, in History & Geography lessons Bede notices how well your child thinks
about the past and what they know of the period they're reading: who did what
and where, putting events in order, why things happened and what followed,
what changed and what stayed the same, and reading an old account (Plutarch, a
letter, a chronicle) as a source. Grades 9–12 are measured against what their
year's history course teaches. Like Science, the row fills in slowly, at most
one observation a lesson, and Bede never invents a quiz to produce one.

The History row never shows your child's opinions. History lessons ask "why do
you think they chose that?" and "what would you have done?", and those answers
are your child's: Bede never records which side, ruler or cause they favour,
whether they agree with a source or admire a person, their patriotism or love of
country, or anything about their faith or your family's.

The Geography row comes only from **map practice**, which Bede may open once in
a History & Geography lesson from grade 3 (as it already did for kindergarten to
grade 2). The app draws every map and checks every answer: grid references, the
eight directions and bearings, distances using a scale, reading a map key, and
latitude and longitude, at the level for your child's grade (3–5, 6–8 or 9–12).
A right answer on the first try counts for more than one on the second try, one
practice round counts each time your child signs in, and the row says "still
getting to know" until two rounds have been answered. No practice map names a
real place, and Bede never asks where your child lives. Kindergarten to grade 2
map practice still shows only in the work notes, with no score.
**Grade 8 also has Spanish, Computing & research and Health knowledge rows.**
These follow the three Grade 8 course subjects you can add to a grade 8 plan.
In Spanish, Bede notices words and meaning, sounds and spelling, grammar,
verbs, listening, speaking, reading and writing, and keeps them apart: a script
your child read aloud never counts as listening. In Computing & research, Bede
notices how your child works with the lesson's made-up records: algorithms,
data, testing, searching, judging and citing sources, privacy, and explaining
their work. In Health knowledge, Bede notices only what your child can
explain: the stop and pause rules, that rest is part of the plan, why an adult
checks the space first, agreed signals, and how to ask a responsible adult.
Bede never sees any movement, so it never records whether your child did it or
how well, and it never asks about or records your child's own body, weight,
fitness, eating, sleep or exercise. These rows appear only for a grade 8
learner; no other grade records evidence in these subjects.

These three records are on by default. Each row appears on Progress once Bede
has noticed something in that subject. To turn Bede's in-lesson notes off, set
`NEW_EVIDENCE_ENGINES_ENABLED=false` in your `.env` (the same setting that turns
off Bede's Logic notes): Bede then records nothing in these subjects and
Progress shows no row for them. Your child's lessons are the same either way.

**Art & Music is always part of the plan.** Its card in the subject list is
ticked and cannot be unticked, every starting preset (Book Companion, A Bit More
Structure, Full Daily Plan) includes it, and a plan saved without it gets it
back. The arts are not optional in Bede: picture study, composer study and
Shakespeare recitation are part of every child's day.

**Art & Music also includes Shakespeare, learned by heart.** Under the subject
list you pick the passage your child is learning from a short list for their
grade: a fairy song from *A Midsummer Night's Dream* or Ariel's song from *The
Tempest* for the youngest, Puck's goodbye or "Under the greenwood tree" from
grade 3, Portia's "The quality of mercy" or "All the world's a stage" from grade
6, and Mark Antony's funeral speech, St Crispin's Day from *Henry V* or John of
Gaunt's "This royal throne of kings" from grade 9. The list reaches every one of
Shakespeare's 37 plays: songs such as "Jog on, jog on" and "You spotted snakes"
for the youngest, "Who is Silvia?" and "When icicles hang by the wall" from grade
3, "To thine own self be true" and "What's in a name?" from grade 6, and "Our
revels now are ended" or "Now is the winter of our discontent" from grade 9. It
also offers a selection of the Sonnets, "Shall I compare thee to a summer's day?"
from grade 6 and others such as Sonnet 116 from grade 9, listed under their own
heading. Under the passage you picked, **Read the whole scene** (or **Read the
sonnet**) opens it in the free MIT Shakespeare, so you can read it in context
first. You can pick an easier
passage; a harder one is not offered. Leave it on "Bede's choice" and Bede uses
the usual passage for the grade. Bede teaches what the passage means first, who
is speaking and why, then a line or two at a time, and never drills or marks a
slip. When your child is ready, **Practice reciting** (at the top of the chat in
Art & Music) opens three steps: read and hear it, say it with every other word
cut to its first letter, then say it from memory and type it. The last step
counts how many of the passage's words your child said back, and only that
count is saved for you, on the **Progress** page under "Shakespeare
recitation", as "38 of 44 words". What your child typed is not kept. Every
passage was checked word for word against two editions of Shakespeare, and
where those editions differ (for example "Crispin's day" and "Crispian's day")
either reading counts.

**Art & Music also includes composer study — talked through, not played.**
Alongside picture study, Bede introduces one composer for the school year,
the one your child's year plan names (Mozart for kindergarten and grade 1,
then Haydn, Vivaldi, Bach, Schubert, Chopin, Tchaikovsky and Beethoven for
grades 2 to 8; grades 9 to 12 meet the same composers one per term) and, each week,
one specific piece of that composer's music: the piece's title, movement,
what instruments play it, and a few sourced, true facts about the composer
and what to listen for. Bede has no way to actually play audio in a
session — this is a listening *guide*, meant to be used alongside your own
recording of the piece (from a streaming service, CD, or a source like
[Musopen](https://musopen.org), which hosts free public-domain classical
recordings) playing in the room, especially nice as quiet background music
during handwriting, composition, or drawing time. If you don't have a
recording playing, Bede still teaches from the facts and won't pretend
music is playing. Which composer is featured follows your child's grade;
which of that composer's pieces comes up
rotates weekly on its own, same as the picture, poem, and prayer above.

**Music Practice** 🎼. In an Art & Music lesson, from 3rd grade, Bede may
offer a short round at most once a session: your child watches one worked
question, does one together, then three on their own by tapping. Every
question is about written music, never about how your child felt about a
piece, and nothing is played or sung: it asks how many beats a note lasts,
whether the notes in a bar add up, what a time signature or a word like
*allegro* or *forte* means, and the letter name of a note on the staff or a
key on a drawn keyboard. In the high-school grades it asks about notation
(intervals, key signatures, ledger lines) and the shape of a form (binary,
ternary, rondo, theme and variations, the order of a sonata-form movement),
and only for the parts of music that grade's fine arts course teaches, so
for some high-school grades there is no round. Every answer is worked out by
Bede's own code, never by the AI. A question right on the first try counts a
little toward the Music knowledge row, right on the second try half as much,
and one where the answer had to be shown counts for nothing; only the first
round each time your child signs in counts, and nothing they tap is kept
beyond that. In Spanish, a note's letter name has its do-re-mi name beside it.
There is nothing to turn on: it comes with Art & Music. The music tables and
the Spanish wording are standard but have not yet been checked by a music
teacher.

When Bede has a **free recording** of that week's piece that a person has
opened and checked (public domain or openly licensed, on Wikimedia Commons,
the Internet Archive or a similar free archive), a plain **Listen to a free
recording** link sits at the top of the Art & Music lesson. It opens in a new
tab on your own device and leaves Bede, so that site can see your visit like
any link you follow; Bede sends nothing, plays nothing and starts no sound by
itself, and never reads a web address aloud. Some weeks have no link yet, and
an installation that keeps everything on this computer never shows one. Your
own recording works just as well.

Each piece suits any age, and how Bede
talks about it grows with them, the same way it already paces every other
subject to your child's stage: a K-2 child gets simple, physical questions
("does it feel fast or slow? can you tap the beat?"), a 3rd-5th grader
starts noticing structure and asking why, and a 6th-8th grader gets real
vocabulary, historical context, and comparisons across the term's pieces.

**Bede stays with your books.** Bede discusses the books on your child's list,
any book you name in Setup (today's unit, lesson focus or curriculum), and any
book your child tells Bede your family is reading together. If your child brings
up some other book on their own, Bede doesn't refuse coldly or judge it: he says
it's a good one to talk about with you and comes back to the lesson. He won't
summarize or teach it.

**Bede may quote a line to look at together**, a sentence or a few lines, never a
page or a chapter. When the wording isn't one Bede has verified, he says he's
quoting from memory and asks your child to find the line in their own copy and
read it aloud, so the book's own words lead.

**Composition is encouraged, never required.** At least once per session,
Bede invites your child to spend about ten minutes on a piece of their own
handwritten work: a written narration, a nature journal entry, math worked
out on paper. That pulls the day's learning together and helps it stick.
He waits for a natural pause rather than interrupting whatever your child
is in the middle of, and if the child declines, he accepts that and moves
on. If you'd like the composition pointed somewhere particular, mention it
in the student's lesson note and Bede will fold it in.

**For K-2 students, Bede occasionally weaves in a quick phonics check
during Language Arts.** This is new, and worth knowing about: Bede does
not teach phonics or decoding directly: your family's own phonics
program (or however you're teaching reading) stays the primary
instruction, exactly as before. What's new is that, at most once a
session, Bede may playfully check in on something like a letter sound, a
simple word to sound out, or a sight word, never announced as a "test,"
never a drill, and never anything Bede corrects harshly if the child
misses it. It's woven naturally into whatever's already happening (a word
from a living book, or the day's copywork), and if your child struggles,
Bede simply moves on warmly. This exists purely so the Progress page can
show you a real, evidence-based read on reading foundations, the same way
it already does for math and composition: see the Phonics Mastery
Snapshot below.

**Bede also occasionally teaches a brief foreign word or phrase during
History, Saints, or Art & Music: for every age, not just K-2.** This is
not a language class, and Bede is not teaching your child to speak
another language: think of it as setting the stage, not Duolingo. When
today's lesson genuinely offers a natural opening (studying Rome might
bring up a Latin phrase, the French Revolution a French word, a
composer's biography an Italian musical term, a saint's story their
homeland's language), Bede may teach one brief word or phrase, then
casually check back later in the same conversation whether your child
remembered it: at most once a session, never announced, never a
vocabulary drill. If today's content doesn't offer a real opening, Bede
simply won't force one. Over time this builds a light, honest picture of
which languages your child responds to most readily: useful evidence if
you're ever deciding whether and when to start formal instruction in a
particular language: visible on the Progress page's Language Exposure
Snapshot.

**Where a subject left off.** When your child moves on from a subject, presses
Log out, or Bede signs them out for being idle, Bede tries to keep one
sentence: the last lesson question it asked there. It does this whether or not
you keep lesson conversations. If you end a session yourself, the session
summary's short note for a subject takes its place. Neither is a score or a
tracked metric, just a reminder for Bede.

Sometimes nothing is saved, and an earlier reminder (if there is one) stays:

- the tab is closed or reloaded, the connection drops, or the sign-in has
  expired;
- your child said nothing, or Bede asked no lesson question;
- the subject is Morning Time, Scripture & Bible Study or Saints & Catechism;
- the visit included a safety response;
- consent is missing or you've paused collection.

So don't count on it for every stopping point. If it matters, write a **Pick up
where we left off** note.

When a reminder was saved, Bede briefly reorients your child to that point the
next time the subject comes up, before asking its next question, so a new day
can pick a history lesson back up mid-thread rather than re-introducing the
topic from scratch. This is entirely internal to Bede's
own prompting: there's nothing to view, edit, or manage, and nothing about
it is shown on the Progress page: the same reasoning that keeps the
phonics and language check-ins above from becoming a scored signal about
your child applies here too, there's simply nothing being measured. Your
own **lesson note** or **current unit** for the day (in the student's
settings) always wins if it points somewhere different: typing a fresh
note is a deliberate redirect, and Bede treats it as one. If a subject
hasn't come up in a couple of weeks, Bede will say so honestly ("a while
back...") rather than pretending it was yesterday.

Your **lesson note** and **current unit** are written once for the whole
day, so Bede sees them in every subject. Bede leads with them only in the
subject they belong to. If you write "multiplication", that shapes
Mathematics, while Science and Language Arts keep their own plans. In any
other subject Bede doesn't bend the lesson toward your note. If your child
brings it up there, Bede tells them it has its own time today. A note that
fits several subjects (say, "Ancient Egypt") is picked up wherever it fits.

**Changing subjects.** If your child asks to go to another subject that's
on today's list ("can we do math now?"), Bede says which subject it's going
to and goes there. If the subject they ask for isn't on today's list, Bede
says so kindly and stays put. Subjects your child skipped aren't lost:
after that subject, the lesson still moves on to the ones not finished yet.

**The very first time you save a student here, you'll see one extra, fully
optional prompt**: "What are you most hoping Bede helps with?", asked
before you're taken on to the session or pod dashboard. This is a one-time beta
check-in, not part of ordinary setup: it helps whoever runs this deployment
understand what new families are hoping for, before they've used Bede at
all. Skip it with no consequence if you'd rather get straight to the
lesson. It never appears again once you've added your first student. (It
only appears at all if the deployment has feedback collection turned on; if
you don't see it, that's why.) You can always share feedback later too, any
time, from **Feedback** in the **More** menu at the top of a session.

### Record a DIBELS or classical assessment result

Open **Pod Dashboard → Progress** and choose a student. Under Bede's own
academic diagnostics, find **Educator assessment records**. Choose DIBELS
8th Edition, a classical observation, or another independently administered
assessment. Enter the actual date, measure, source, and score *as shown
by the educator's report*. For DIBELS, select the **grade and testing
window on that report**; the appropriate reporting unit is filled in
for the chosen measure. Enter a risk category only when the source report
states it. Records entered before these fields were required remain
visible, with a review warning if information is missing or inconsistent.
Bede will not invent missing information. Bede does not administer DIBELS,
generate a score, reproduce test questions, or calculate a benchmark.

For classical work (such as oral narration or translation), record whether
the task was completed unaided, with a hint, or with help. This does not
grade character or faith. These entries appear in parent-only Progress
alongside, but NEVER inside, Bede's own mastery estimates. To correct a
mistake, remove the erroneous entry and create a replacement. All records
are encrypted and included in student-data deletion. Read the full scope and
limitations in [Assessment Interoperability](ASSESSMENT_INTEROPERABILITY.md).

### Essay Studio (grades 6-12)

Essay Studio is where a student in grades 6 to 12 writes an essay in Language
Arts or Living Books, with Bede coaching beside the draft. It is built on
classical writing practice: the student reads a passage from their own book that
does what the exercise does, says what it does, then writes their own. Bede asks
questions and points at one thing to work on at a time. **Bede never writes any
part of the essay**, and nothing Bede says is put into the draft.

- **How it starts.** An **Essay Studio** button sits at the top of every lesson.
  The child presses it, then **Start an essay**, or **Continue writing** when
  they have an unfinished one. The essay is filed under Language Arts (or Living
  Books) whatever lesson is on screen, so one of them needs to be in the plan.
  Bede may also invite them during Language Arts or Living Books.
- **Exercises.** Narrative (tell an event clearly), refutation (show why a claim
  does not hold) and thesis (argue a general question). In refutation and thesis
  the student first states the other side fairly, in their own words.
- **When the rhetoric stage begins** (the setting for each student in grades
  6-12, default grade 9). Schools differ on this. Before that grade a student can
  start narrative and refutation; from it, thesis too.
- **Coaching is practice, not a grade.** Coaching itself adds nothing to the
  writing record on the Progress page.
- **One unfinished essay at a time.** Starting a new one replaces the unfinished
  one, and Bede asks the child to confirm first.
- **On the Progress page** you can read your child's essays and see how many
  characters were pasted in rather than typed. **Archive** puts an essay away;
  archived essays sit in their own list, where you can restore one or, after a
  confirm, delete it.

### Essay Studio for grades 3 to 5

For a child in grades 3 to 5, Essay Studio is where they write their **own**
fable, story or description, after reading one in their book. A fable starts
with telling the one they read back in their own words. Bede asks questions and
never gives them a plot, a character, a place or a sentence. Telling back on its
own (narration) stays in the ordinary lessons.

- **When it opens.** Only once you tick "ready to write in Essay Studio" for that
  child in Setup. Tick it when they can tell a passage back easily, write without
  struggling, and spell well enough to be understood. Until then, Bede keeps to
  telling back in the lessons.
- **The steps.** Read and plan (read the model and press "I've read it"; plan
  with a few fixed questions such as "Who is in your fable?"), Write it, Read it
  again (read it out loud, then two or three short questions). **More help** and
  **Try it myself** are on every step. Nothing is read aloud by Bede.

### Bede's readings, and what you approve (every grade)

When your child marks a piece done, Bede reads it and suggests how it went: what
they did in the beginning, middle and end (or the claim, test and reply), each
beside a phrase of their own words; a word for each part of writing (Not yet,
Developing or Secure, where Secure is what this stage expects); whether it looks done well; and how much help to
give next time. **Nothing is added to your child's progress until you accept
it.** You can change any part first, or reject it, and a reading that waits is
never approved for you. Your child never sees any of it.

- Only one accepted piece a day counts toward their writing record.
- **Your record of what you approved is the "Decided" list in Essay Studio**,
  not the writing record on the Progress page. That record is also updated on
  its own by every narration Bede hears in ordinary lessons, so it shows your
  child's writing overall rather than only what you approved here. The Decided
  list shows, for each piece, the day you decided, the words you approved for
  each part of writing, each change you made to Bede's suggestion, and whether
  it counted as that day's piece.
- A kind of writing counts as done well once you have accepted it as done well
  on two different days. Then Essay Studio moves on to the next kind
  (for grades 3 to 5: fable, then story, then description).
- Under **Where your child is working** you can see this, and choose the kind of
  writing and the amount of help yourself. Your choice always wins.
- These notes are not a grade, a percentile or a test result, and Essay Studio
  is not lined up with any standardized test.
- **Where it is kept.** Essays are stored encrypted with your child's own key and
  deleted with the rest of their data. If your installation sets
  `ESSAY_STUDIO_SAVE_DRAFTS=false`, essays are kept only until the child signs out,
  and the studio says so before they start writing.

### Orator's Studio (grades 3-12)

Orator's Studio is where a student in grades 3 to 12 rehearses a passage to say
aloud by heart: a poem, a speech, a prayer, a Scripture passage, or a scene with
several speakers, where your child takes one part and Bede reads the others
aloud in Bede's own voice.

- **How it starts.** An **Orator's Studio** button (the theatre masks) sits at
  the top of every lesson, beside Essay Studio (on a phone with the text made
  very large, it is a row in the **More** menu there instead), and an **Orator's Studio**
  button sits at the top of the conversation in Art & Music and Language Arts.
  Bede may also invite your child during those two lessons. The studio opens in grade 3, and one of
  those two subjects needs to be in the plan (Art & Music always is). Where it is
  not open, the button says why in one sentence.
- **The passages.** Every passage is quoted word for word from a checked source:
  the Shakespeare speeches and songs Art & Music uses (the one you picked for
  Art & Music is marked and listed first), three short Shakespeare scenes (the
  witches' opening of *Macbeth* from grade 3, the casting scene of *A Midsummer
  Night's Dream* from grade 4, the Soothsayer's "Beware the ides of March" from
  grade 6), the poems and prayers Morning Time uses, and the Great Commandment
  (Matthew 22:37, 39) in the Douay-Rheims, with the Latin of the Vulgate for a
  student who takes Latin. In a Spanish session the prayers are in Spanish.
- **Your own passages.** Under the subject list for each student in grade 3 or
  above, **Passages for Orator's Studio** lets you paste up to six of your own:
  a poem from your reading, a speech, or a scene. For a scene, start each speech
  with the speaker's name and a colon (`QUINCE: Is all our company here?`), and
  Bede lets your child pick a part. Tick "This is a prayer or Scripture" for a
  prayer, a creed or a Bible passage. What you paste is shown only to that
  student and never goes into the lesson conversation; when Bede reads another
  part aloud, those words go to Bede's voice, as Bede's own replies do.
- **Your child's own passage.** Your child can also press **Use your own
  passage** and type or paste one, or add a photo (JPEG or PNG), a PDF or a
  text file. Every file is checked the same way as any other file your child
  gives Bede: its kind is judged from its contents, it is virus-scanned when your
  household runs a scanner, and a photo is rebuilt and goes through the same
  content check as a lesson photo (a worrying picture follows the safeguarding
  path). Bede then copies out the words for your child to check
  and correct. A text file or PDF is read on your own server; a photo's words are
  read by your AI model, as a lesson photo is. Every passage goes through the
  safeguarding check, and your child can mark it as a prayer or Scripture, which
  shows it in full with no word check. Nothing is kept and nothing is recorded.
- **Rehearsing.** Your child chooses how much of the text to see (all the words,
  first letters, blanks, or hidden) and can ask to **Show a line** at any time.
  They say the passage aloud (Bede writes down what it hears and checks it when
  they finish) or press **Type it instead**; typing always works, even with no
  microphone. A small clock counts up from zero for
  their own interest. It is never a target, nothing reacts to it, and Bede never
  mentions pace.
- **Prayers and Scripture are kept for praying and pondering.** A prayer (and a
  passage of your own you marked as a prayer or Scripture) is shown in full for
  your child to pray, with Bede reading along: no first letters, blanks, hidden
  lines or "Show a line", no word check, no clock, and nothing recorded.
  Scripture keeps the memory aids, since learning a verse by heart is part of
  the Scripture subject, but it too has no word check, no clock and no record.
- **Check my words.** After your child speaks, or when they press it, Bede lines their words up with
  the passage and marks plainly any word left out, said differently, or added.
  It is there to help them learn, and nothing more: there is no score, no
  percentage, no count and no judgment of how the passage was spoken. Bede's
  hearing is not perfect, so a marked word may be one your child said just
  right, and the screen says so. Prayers and Scripture are never checked word
  by word: they are for praying and pondering.
- **What is kept.** When your child finishes rehearsing a passage, one line is
  added to the work record: which passage, and that it was rehearsed. You see
  these on the **Progress** page under "Orator's Studio". Nothing your child
  said or typed is kept, no recording is made, and the time is not saved.
  **Prayers, Scripture and the devotional poems are never recorded at all**:
  Bede never measures a child's faith.

### Turn a graded quiz into practice

When your child brings home a graded quiz or worksheet, open **Pod
Dashboard → Progress**, choose the student, and find **Practice from a
graded quiz**. Choose the subject that matches the quiz:

- **Mathematics**: sums written out as problems (`27 + 15 =`, fractions,
  decimals, negative numbers, order of operations). Bede works each problem
  out itself and names the slip behind a wrong answer, such as not carrying
  a ten. Picture problems work too: a shaded fraction, a clock, an array of
  dots, base-ten blocks, the area or perimeter of a rectangle, a point on a
  number line or a grid. Bede reads the picture, checks the answer against
  it, and draws new pictures of the same kind for the practice, both on the
  screen and on the printed worksheet. Word problems are shown to you rather
  than guessed at.
- **Spelling**: spelling tests. Bede compares each word with the correct
  spelling the teacher wrote and names the pattern, such as a doubled letter
  or *their* for *there*.
- **Reading and language arts**: questions about a passage. Bede checks
  answers that are in the passage against the teacher's correction, and
  sends your child back to the passage to practise them. A question that
  asks for judgement, such as why something happened or the main idea, is
  never marked by Bede. It is shown to you with your child's answer and the
  teacher's comment.
- **Grammar, Science, History and social studies, Geography**, or **Other
  short-answer quiz**: any quiz of things to remember, including multiple
  choice. Practice uses only answers written on the page; Bede never
  supplies a fact of its own.
- **Latin**.

1. **Choose the subject and photograph the pages.** Add every page of the
   quiz, as JPEG, PNG, WebP or AVIF photos or a PDF. There is no page
   limit: Bede reads the pages six at a time and puts them back together as
   one worksheet. A bar shows how far it has got, as a percentage and as
   "Read 12 of 18 pages"; a long quiz can take a few minutes. The card tells
   you where the photos will be read:
   - **On this computer's own AI model**, if your install has one. Nothing
     is sent anywhere else.
   - **By your AI provider** (for example OpenAI), if there is no local
     model. You must tick the box agreeing to that for this upload. Without
     the tick, nothing is sent. The card says how long that provider may
     keep the page images (OpenAI: up to 30 days, to check for misuse; it
     does not train on them). Only the page images go, with their photo
     details removed; no name you typed and no learner ID go with them. A
     first name on the page is fine. If the page shows a full name or a
     student number, you can crop it out before uploading. A school or
     family install can turn cloud photo reading off with
     `PRACTICE_CLOUD_READING_ENABLED=false`.

   Bede does not save the photos, and it does not record names, schools,
   teachers or dates from them.
2. **Check the reading.** You'll see every question with your child's answer
   and the teacher's mark, all editable. Anything Bede wasn't sure of is
   highlighted with the reason, for example "the macron on the ī is
   unclear". Fix it if it's wrong, then press **Looks right**. You can't go
   on until every highlighted answer is settled, because Bede never builds
   practice on a guess.

   **If Bede read a question itself wrongly** (the wording on screen says
   something different from the page, so checking the answer against it
   would be unfair), you have two choices. Press **Leave this question
   out** beside it: Bede then won't check it, count it in the teacher's
   tally, or build practice from it, and **Put it back** undoes that. Or
   press **Start over** and upload a clearer photo or scan; the earlier
   reading is not used. You can't retype the question's wording yourself
   yet, only the answers and marks.
3. **Read what Bede found.** The card shows:
   - the teacher's own count (for example "12 of 13, by the teacher's
     marks"). Bede does not grade the quiz itself;
   - **What to work on**: the pattern behind each miss, for example "wrote
     *avis* (bird) for *anas* (duck): the general word for the specific one";
   - **Just for you**: things you might mention that the teacher didn't mark,
     such as answering in single words when the instructions asked for
     sentences. These are never shown to your child;
   - **What was solid.**
4. **Approve, change or discard the practice.** Bede drafts about 5–10
   minutes of practice on the pattern. In mathematics and Latin it is new
   problems of the same kind, never the exact one they missed. In spelling
   it is the missed word itself, then a few words with the same pattern. For
   short answers it is the missed questions asked again, mixed with a few
   they already knew, because remembering again later is the practice. Untick any item
   you don't want, read the **What to say** hints, and then:
   - **Approve** it;
   - **Print worksheet** to do it on paper; or
   - **Discard** it.

   Nothing reaches your child unless you approve it.

**A confirmed quiz counts toward your child's progress.** When you confirm
the reading, the teacher's marks also go into the mastery picture and the
work record on the Progress page, once. Confirming the same quiz again after
an edit does not count it twice. What counts:

- **Mathematics**: each marked problem whose skill Bede can tell from the
  problem itself (for example "7 × 8" is multiplication facts, "3/4 − 1/8"
  is adding and subtracting fractions, a clock picture is telling time).
  Word problems, problems with a letter in them, and very large sums are
  not counted, because Bede can't be sure which skill they test.
- **Spelling and reading, grades 3–8**: spelling words count toward
  spelling, and reading questions toward vocabulary, finding details, or
  working things out (the "why" questions). For K–2, Bede's reading picture
  measures sounding words out, which a marked quiz doesn't show, so these
  quizzes don't count yet.
- **History, science, geography, grammar and Latin quizzes** don't count:
  Bede has no progress picture for them yet.

Only questions the teacher marked count, and questions you left out never
do. A marked quiz moves the mastery picture about half as much as the same
answer given in a lesson with Bede, because Bede didn't see how it was
worked out. Only questions marked correct appear in the work record, as
work your child completed. A wrong or partly right answer still adjusts
the mastery picture but is never listed as work done. If your install is
set not to keep mastery estimates between sessions, only the work record
changes.

A circle left white for *alba* (white) on a colour question is a correct
answer, and Bede treats it as one.

**What you can upload.** Photos (JPEG, including the multi-picture files some
Android cameras save, PNG, WebP or AVIF) or a PDF of scanned pages, as many
pages as the quiz has, up to 1 GB in all and 25 MB a file. Photos you pick one at a time add up, up to 20 files in one go (a PDF counts as one file), and you can take one out or start over. iPhone photos are sent as JPEG automatically. Bede checks each file, draws
every PDF page the way you would see it (so scanned layers, typed text and a
teacher's marks or comments are all kept), and rebuilds every page as a plain
image before anything reads it. It refuses PDFs that carry scripts,
attachments, forms or a password. This is file validation and hardening, not a promise that a
file is free of malware. The photos are not saved to the database or a file by
Bede; they are held in memory while the request runs. If you run a clamd on
the same computer, set `PRACTICE_SCANNER_URL` to its unix socket (or
`tcp://127.0.0.1:3310`) to have every upload scanned too; any other address is
refused at startup, and if it is set and cannot be reached, uploads are refused.

**The same checks cover every file, not only Practice Coach.** A photo or
drawing your child sends in a lesson, a narration file from a smart-pen app,
and every voice recording go through the same gate: each is judged by what is
actually inside it (a file renamed to look like a recording is refused),
scanned by your clamd when you run one, and a photo or drawing is rebuilt from
its pixels before Bede looks at it. If the scanner recognises a file as
harmful, Bede refuses it, keeps no copy, tells your child only that it
couldn't use that picture, and emails you straight away (your `PARENT_EMAIL`),
so you can check the device it came from. Without a scanner, files are still
checked and rebuilt, but nothing is virus-scanned, and Bede never says a file
is virus-free.

### Make a quiz or exam

On the same Progress page, **Make a quiz or exam** drafts a new quiz from:

- an old quiz, a past exam or a prep exam: add photos or a PDF, or
  paste its text in;
- or just a description of what to cover.

Choose the subject, grade, level and type, from a quick check to a final
exam, and how many questions (up to 50). Bede works out what the source
covers and writes new questions.

Before you print:

- Math answers say **Worked out**: Bede computed them. A picture question
  (a shaded fraction, a clock, a shape) is drawn by Bede, and its answer is
  counted off that same picture, so the two always agree.
- Picture questions work in every subject, not only math: things measured
  on a ruler, coins to count, a thermometer, animals, plants and objects to
  name or count (when the answer choices are pictures, they are drawn too), a scene, a timeline, a Venn diagram, a
  table, the water cycle or another cycle, and the steps of a process. Check
  these answers yourself before printing, as you would any other question.
  When the page's picture is one Bede has no drawing for, it draws the
  things the picture shows (a dog running, three apples). A picture of a
  named, real thing, such as the Battle of Hastings, a mountain range or a
  famous painting, is shown from Wikimedia Commons, the free picture library
  behind Wikipedia, with a line saying where it came from. Look at these
  before you approve or print, as you would any question. If no free picture
  can be found, the name is shown in words.
- **Double-checked** means Bede answered the question a second time, without
  looking at its first answer, and both agreed. That makes a mistake less
  likely, not impossible.
- **Check** means the two answers disagreed (the second one is shown), or
  Bede wasn't sure. Read these over.
- Untick any question you don't want.

Then print the quiz and the answer key. Nothing is saved. Printing works from
a phone or tablet as well as a computer: tap **Print quiz** and your device's
print screen opens. The quiz has lines for your child's name and the date,
and the answer key prints on its own.

Scripture, Saints & Catechism and Morning Time are not offered, because Bede
never scores a child's faith.

Bede checks every uploaded page before reading it, and only accepts school
material: quizzes, worksheets, tests, homework, book pages and notes. An
upload that includes self-harm, or anything sexual, violent, illegal or rated
for adults (a cartoon or animation counts the same as a photo), or something
that isn't schoolwork, is refused whole and nothing from it is
read or kept. If the check can't run, the upload is refused too, so try
again. A school page on a hard subject, such as a history page about a war,
is fine. The same check covers a photo or drawing your child sends in a
lesson. If that picture shows self-harm or anything sexual, Bede answers as it
does when a child writes about hurting themselves. You are not emailed about
it, and the picture is not kept. The check can be wrong. A
picture that just isn't schoolwork is not treated as harmful.

The check is itself an AI model looking at the picture: your own model if
your install has one, otherwise your AI provider.

If your install has no AI model of its own, a quiz drafted from a typed topic
or pasted text can still go to your AI provider, after you tick the box
naming it. It goes to that provider only, never to a backup. Photos follow
the same rules as reading a quiz, described above.

Coming next: approved practice will appear in your child's ordinary Bede
lesson, followed by short re-checks after 3 and 7 days. Until then, use
**Print worksheet** or sit with your child and work through the set
together. See [Practice Coach](PRACTICE_COACH.md) for how it works and what
it deliberately does not do.

### Teach one approved subject now

On **Today's Pod**, select **Teach one subject now** in the student's
card. Choose one subject from the plan you have already approved and
optionally write a short focus (for example, "Read the next page and
narrate the story"). Select **Begin parent-led lesson** to open the
normal Bede tutoring session on your own device with the learner present.
You can return to that student's existing academic observations through
**Review academic evidence**.

This is a real lesson, not a sandbox test. Bede may record approved
academic observations as he ordinarily does. The temporary single-subject
session **does not change the student's saved schedule or the tablet
link**. If you want to change the future plan, use **Edit Pod** in
Setup and review and save those changes there. For tests that should
not generate student records, use the separate Parent Sandbox.

See [Bede Classical Core](BEDE_CLASSICAL_CORE.md) for the narrow
supported first-release workflow and its limits.

### Plan today

Some days need a different shape: a shorter morning, another order, a nature
walk in the middle. **Plan today** changes one day and leaves your usual plan
alone.

**Open it** with **Change just today** at the top of Parent Setup, or on a
child's card on **Today's Pod**. Pick the child if you have more than one.

- **Start quickly** with **Start with a full day (2 hours 30 minutes)** or
  **Start with a shorter day**, then change what you like. The full day is
  Morning Time 20, Mathematics 20, Language Arts 20, Living Books 30, Art &
  Music 15, "Practical skills" 30 and "Time together away from the screen" 15.
  If it would take off something you typed or added, Bede asks first.
- **A day holds up to 2 hours 30 minutes** of subjects and activities, plus
  breaks. Bede won't save a longer one.
- **Order and time.** Move things up or down, take one out, or add or remove 5
  minutes. Art & Music stays in every day.
- **Book, page or focus.** Write a line under a subject, such as "Farmer Boy,
  page 40", or pick a book from this year's list where there is one. Bede
  teaches from it in that subject, today only. It goes ahead of an older
  "where we left off" note.
- **Add a subject** that isn't in the usual plan. A child on the grade 8 or
  grades 9-12 course can only reorder, shorten and focus the subjects already
  in their plan.
- **Add an activity of your own**, such as a walk or copywork. Bede doesn't
  see these; they're for you and your child.
- **A note for your child** to read. Bede doesn't see it.

Save it. The screen says which day the plan is for.

**What your child sees:** today's list in order, your note, the book or focus
lines, your activities, and the unit and faith focus from Setup. A list of
your other notes is not shown, but Bede reads your lesson notes and may bring
them up. Your child can tick an activity off. The tick stays on that device
only, records nothing, and nothing waits for it. When a subject's time is up,
Bede's screen offers to move on; it never moves on by itself. On a small
screen (a phone either way up, a short laptop window or large text) the offer
is one line of short buttons under the chat. Until your child moves on or
chooses **Keep going**, the practice card and the recitation and Orator's
Studio buttons under the lesson title are tucked away, so the lesson stays
readable. A half-typed practice answer is still there afterwards.

**Good to know:**

- **Tomorrow your usual plan comes back by itself.** To go back sooner, choose
  **Use the usual plan today**.
- The plan follows the tablet's date. A tablet with a different date or time
  zone shows the usual plan.
- If you save a plan after midnight, a lesson started the day before only
  picks it up after signing in again.
- **The time limit still ends the lesson.** A today plan never raises or
  lowers it. A 2 hour 30 minute day takes 2 hours 50 minutes with its two
  breaks, so raise **the time limit in Setup** first. The screen warns you if
  the day is longer than the limit.
- Saving in Setup doesn't change today's plan. A Setup page left open on
  another device will ask you to reload before it saves.
- Nothing about a today plan is scored or recorded as your child's work.

### Keep lesson conversations to read later (optional, off by default)

Bede does not keep your child's lesson conversations unless you ask it to
(apart from the short "where a subject left off" reminder described above).
To keep them, open the child's Setup card, open **Session context
(optional)**, and tick **Keep this child's lesson conversations for me to
read**, then save.

- **What is kept:** each lesson's conversation, your child's own words and
  Bede's replies, one entry per subject.
- **Who can read it:** only you, signed in as the parent. Your child cannot
  see or delete saved conversations.
- **Where it is kept:** on your own Bede server, encrypted with your child's
  own key. The saved copy is not sent anywhere else.
- **How long:** each conversation is deleted automatically 90 days after it
  was saved.
- **Reading and deleting:** on the **Progress** page, the **Saved lesson
  conversations** card lists them. **Read** opens one, **Delete** removes
  one, and **Delete saved conversations** removes all of that child's. Bede
  asks for your password again before deleting. Deleting the child removes
  them too.
- **Turning it off** stops new conversations being saved. It does not delete
  the ones already saved; delete those yourself if you want them gone.

## 5a. Consent, pausing, and reviewing your child's records

Bede does not record a child's lessons until consent is on record for that
child. For most families this is already done: when you installed Bede, the
installer showed you the family notice and asked you to confirm that you are
the parent or legal guardian (or are acting with their authority) and the
operator and custodian of the children's records. That one confirmation covers
every child you add afterwards.

If you did not install through the new installer (for example, your setup is
older), Parent Setup shows a banner asking you to read the notice and
tick one box. One tick covers all your children, and you can also tick it as
you save the setup, so a child you add later is covered too. If Bede later
updates its notice, the banner asks you to review it again. New collection,
including saved transcripts and tutoring interactions, is blocked until you
review and accept the current notice.

You can still pause collection for one child, withdraw consent, and review or
export everything Bede holds about a child. Withdrawing consent is never
undone by the install-time confirmation. The full description is in
[PARENTAL_CONSENT.md](PARENTAL_CONSENT.md). The wording of the notice and
whether the method suits your situation are for counsel, not for Bede.

## 6. Getting each child onto their own tablet

**First, each new device needs to trust your server's certificate**: a
one-time step per device, no terminal required. On the tablet (Android,
iPad, or otherwise), open:

```
http://<your-server's-address>/trust
```

or scan the QR code shown on that page from another device already on your
network. Tap through the one confirmation step your platform asks for
(the page shows exactly what to tap for Android, iPad, Windows, and macOS),
then tap **"Continue to Bede"** on the same page. After this, the tablet
stops showing certificate warnings for this server.

*(Prefer a terminal? `make caddy-trust` prints the same certificate to
install by hand: same one-time result.)*

**iPhone and iPad shortcut:** `make ipad-profile` (requires a terminal)
generates one file that installs a Home Screen icon *and* trusts the
certificate in a single step, instead of doing both separately. The profile
payloads are identical on iPhone and iPad — the target keeps its original
name, but nothing in it is iPad-specific. iOS still requires one manual
toggle afterward either way (Settings → General → About → Certificate Trust
Settings). Bede does not name a minimum iOS version — it supports whatever
Apple itself still supports, so the answer stays current as Apple's own list
moves. Older devices are never turned away either way: nothing checks a
version, and any feature a device lacks simply isn't offered on it. See
`docs/RELEASE_QUALITY_GATES.md` for which versions have actually been run on.

**Then**, on the Pod Dashboard, tap **"Show QR Code for Tablet"** on that
student's card and scan it with the tablet's camera. It opens their own sign-in
screen. The code is not a password: your child still signs in as usual. If the
tablet can't scan, **"Copy Link for Tablet"** gives you the same link to send
(AirDrop, text, email).

### When your child asks Bede to pause

There is nothing to set up. During a lesson your child can tap **Pause**, a
button with that word on it at the start of the chat bar (**Pausar** in
Spanish), or simply say or type "wait," "pause," "give me a minute" (or, in
Spanish, "espera," "pausa," "un momento"). Pause stops Bede's voice at once,
along with any reply still arriving and the microphone. Bede then waits,
without starting again on its own and without listening. The same button
then says **Resume** (**Continuar**): tapping it brings the lesson back as it
was, and Bede still says nothing and does not listen until your child talks,
types or presses the microphone. Pressing the microphone while Bede is
talking still interrupts him too; Pause is the way that always works,
including when the microphone is off. Sound and voice choices (mute, Voice
on or hold-to-talk) stay where they always were.
A pause does not stop the clock: the hourly break and the session length you
set still arrive on time.

**A paused lesson rests instead of signing out.** Normally a session with
nobody touching it signs out after 30 minutes (this is built in; there is no
setting for it at install or in Parent Setup). When your **child's** lesson is
paused, it goes to sleep at that point instead: the screen turns dark and
quiet, nothing plays, the microphone stays off, and the tablet sends nothing
to the server. One tap wakes it, Bede checks that the sign-in is still good,
and the lesson comes back still paused. If the sign-in ran out or was
revoked while it slept, your child is taken to the sign-in screen instead.
Your own parent sessions, and a child's lesson that is not paused, still sign
out after 30 minutes exactly as before.

**What this trades away.** A paused child lesson on a tablet nobody is
watching now stays signed in longer than 30 minutes: until the session length
you set is reached (that still ends the session, asleep or not), or the sign-in
itself expires. The hourly break keeps a paused lesson paused: if it is asleep
it stays asleep through the break, and when the break ends nothing starts
until your child taps. (A break left 5 minutes untouched still signs out your
own sessions and any lesson that was not paused.) If your child's tablet is somewhere other people can pick it
up, sign out at the end of a lesson rather than leaving it paused.

In the public demo, which has no sleep, a paused lesson nobody touches for
30 minutes signs the visitor out, after a warning, and the start screen says
why.

## 7. Bede's voice

Bede reads lessons aloud in its own voice, and that voice runs on your
computer. It comes with Bede and is on by default: there is nothing to set up.
Nothing Bede says
aloud, and no recording of your child, is ever sent to an online voice or
transcription service from an installed Bede, even if you use an online
service such as OpenAI for tutoring and even if an OpenAI key is in your
settings (owner rulings 2026-11-30; see `docs/VOICE_SETUP.md`).

**About the voice.** It is a calm, older-sounding English voice, read slowly,
chosen by Bede's makers after listening to samples. Spanish lessons are read in
the same voice. Words written in Greek letters are shown on screen but never
read aloud. The voice is called provisional: it may be refined later, and any
change would be one its makers have listened to first.

**If Bede used to read aloud for you in another voice.** An older version of
Bede with an OpenAI key spoke in OpenAI's voice. This version speaks in this
voice instead; there is nothing you need to do. Your OpenAI key
stays where it is, because Bede may still use it for tutoring.

**Turning the voice off.** Whoever set up Bede adds `TTS_PROVIDER=none` to its
settings file (`.env`) and restarts it. Lessons are then **text-first**:
everything appears on screen and nothing is read aloud. That is a complete way
to use Bede, not a broken one. Your child can also turn Bede's voice off for
themselves during a lesson.

Bede never uses another voice in its place: not your browser's built-in voice
and not an online voice service. If the voice is not available, stops
responding, or fails a line, everything still works: every question, answer
and piece of feedback stays on screen, and practice rounds leave out the
questions that only work by listening. Your child is never shown a voice error. The
**Bede's voice** card in Parent Setup tells you which of these your computer
has, and what to do:

- **Speaking in its own voice:** nothing to do.
- **Set up but not answering right now:** nothing to do straight away; Bede
  checks again within a minute. If it lasts, restart Bede.
- **No local voice set up:** lessons are on screen only, which works fully.
  This happens if the voice could not be installed with Bede; the voice setup
  guide (`docs/VOICE_SETUP.md`) shows what to check. The card never asks for
  an OpenAI key.
- **Turned off:** speech was switched off on purpose for this installation.

**The More menu.** The lesson's **More** button always shows its word and
opens a list in three groups: **This lesson** (the things that act on the
lesson), **Look and sound** (the background and Bede's speed) and
**Grown-ups** (feedback, and the rest of the adult controls). On a phone the
list fills the screen, with a **Close** button at the top that stays in view
as you scroll. On a tablet it drops down beside the button.

**Bede's speed is your child's own choice.** While Bede's voice is
speaking, the lesson's **More** menu shows **Bede's speed** with three
buttons: **Slow** (a turtle), **Normal** (a person) and **Faster** (a rabbit).
Slow plays Bede's voice at half speed and Faster at one and a half times,
with the pitch kept, so it is still Bede's voice, just slower or quicker.
It changes nothing else: not what Bede says, not the lesson clock, and not
the timing of practice rounds. The choice is kept on that tablet only (in
the browser, never sent to Bede's server), so it is not a parent setting and
does not follow your child to another device. The row is hidden when Bede's
voice is muted or not set up, since there is nothing to speed up.

## 8. Handing off to your child: what to actually tell them

Once a student is enrolled, that's genuinely all they need:

> "Open Bede on your tablet, enter **[the shared PIN]**, and say *'I am ready to
> learn today!'* when it asks. Talk to Bede like you'd talk to a patient teacher:
> you can type, tap the microphone and speak, or draw your answer."

Give them the **[docs/CHILD_GUIDE.md](CHILD_GUIDE.md)** page. It's written directly
to them. Do **not** share the parent password with your child; there's no legitimate
reason they'd need it day-to-day, and it's the one credential that can override
their voice check.

**The top of every lesson.** The bar across the top holds the subject (tap
it to see the day's plan), the lesson clock, **Essay Studio**, **Orator's
Studio** and a **More** button. More holds everything else, each written out:
**Background theme** (unless you locked the look), **Meet Bede again** (for a
child), **Feedback** (where your deployment collects it), **End session &
generate summary** (in a session you opened as the parent), **Log out**, and,
last and set apart, a developer's **Show debug panel** you can ignore. On a
phone, or with the text made larger, the bar uses two rows rather than running
off the screen.

**Press-and-hold vs. hands-free voice.** By default the mic works like a
walkie-talkie. Press and hold to talk, let go to send. If pressing and
holding is getting in the way (a common request from parents of younger
children especially), tap the small radio-icon button next to the
microphone to switch to **Voice on**: Bede starts listening on its own
whenever it's your child's turn, no button press needed. This is entirely
opt-in and stays off unless someone taps it. It's a per-device setting
(stored on that tablet, not tied to the student), so switching it on one
tablet doesn't change any other. If the microphone has trouble hearing
reliably in this mode, Bede switches back to press-and-hold on its own
after a few failed attempts and says so in the chat: nothing gets stuck.
Tapping the microphone itself at any time also switches straight back to
press-and-hold.

If a voice session loses its connection or cannot finish transcription,
Bede ends that attempt instead of treating it as speech that was too quiet.
Your child can try a new recording or type the answer; failed audio is not
automatically replayed into a new session. See [Voice setup](VOICE_SETUP.md)
for the bounded waits and diagnostic limits.

The writing pad (the pencil icon in a session) has a print button if your child
prefers a real pencil to a stylus. It prints at true page size on any printer
connected to their tablet, with every paper style scaled to their `GradeStage`
the way real classroom paper is: composition ruling (wide 5/8" primary for K-2,
standard 3/8" for 3-5, narrower 1/4" for 6-8), graph/dot grid (big 1" squares
for K-2, standard 1/2" for 3-5, tighter 1/4" for 6-8), and music staff paper
("big note" beginner spacing for K-2, standard manuscript spacing for 3-8),
so what comes out matches the actual paper a parent would buy at that grade.

## 9. Renewing or upgrading your license

You never need to touch the server for this. When your renewal or upgrade
email arrives with a new license key, log in with the parent password, open
**Setup**, and find the **License** card near the bottom. It shows your
current license (who it's for, how many students, when it renews) and a box
to paste the new key into. Press **Apply** and it takes effect right away.

If you are on the **30-day free trial**, you will get one email a week before
it ends, telling you the date it ends and what happens then. Thirty days is
long enough to see whether your child is actually learning with Bede.

**No card is taken to start a trial, and none is kept on file.** So nothing can
be charged while you are trying Bede out. If you decide to continue, you
subscribe deliberately — you go and do it, we do not do it for you — and
subscribing does mean giving a card and agreeing to a charge that repeats until
you cancel. The plan and the price are shown before you pay.

When a trial ends without a key, Bede stops tutoring — but you can still sign
in, and nothing on your machine is deleted: your family's work lives on your
own computer, not ours.

If a license ever lapses before you renew, Bede pauses tutoring and says
why, but your login and the License card keep working, so pasting the new
key is all it takes to pick back up. Nothing is lost while paused.

If the person who set up your Bede enabled license-server check-ins (it's
optional — without it, Bede never talks to any license server), two things
get easier. Renewals arrive on their own: Bede quietly confirms your
license about once a day, and a renewal you've already paid for extends
itself — no pasting, nothing for you to do. And if your internet goes
out, nothing changes for up to a month: Bede keeps its last good answer
and carries on tutoring through the outage.

The License card may also show how many of your allowed installations are
in use (for example, "1 of 2"). Each computer or container running Bede
counts once; reinstalling on the same data doesn't use up a new one. If
you ever see "reconnect to revalidate," it means Bede hasn't been able to
confirm its license in over a month — when the connection is back, it
fixes itself on the next daily check-in.

## 10. Switching AI providers

If you've set up more than one AI provider for Bede (for example, a
self-hosted model on a home computer as your everyday choice, plus a cloud
provider like Mistral or OpenAI as a backup), you can switch which one Bede
actually uses right from your browser: no server access needed.

Log in with the parent password, open **Setup**, and find the **AI
Provider** card (only shown if two or more providers are set up). It lists
each one, with the one currently in use marked. Tap another to make it
primary. It takes effect on Bede's very next reply, not the next time you
restart anything. If you'd rather go back to the automatic default, use
"Revert to this deployment's default order."

This is separate from what happens automatically if a provider *errors out*
mid-conversation (Bede already retries the next one on its own, without
missing a beat). This card is for when you've decided a different provider
should be the everyday choice, for example because your home computer's
local model is running slowly or giving weaker answers than usual.

Setting up a second provider in the first place is a one-time, technical
step (see `docs/PROVIDER_ADAPTERS.md`). This card only lets you choose
among providers that are already set up, it doesn't add a new one.

### If lessons keep saying "try again in a moment" on a local model

Bede checks every message your child sends before the tutor sees it. If that
check takes longer than 3 seconds, the message is not sent on, and the child is
asked to try again. A model running on your own computer can be slower than
that. If it keeps happening, set `MODERATION_TIMEOUT_SECONDS` in `.env` to a
larger number (up to 20) and restart Bede. `docs/PROVIDER_ADAPTERS.md` says how
to measure it. This never turns the check off.

### Checking that each provider actually answers

A backup only helps if it can answer. The **AI Provider** card has a
**Check AI providers** button (it also appears when only one provider is set
up). Press it and Bede sends each provider one very small request, then tells
you, in plain words, which ones answered and why any others did not:

- **Out of credit or billing is not set up.** Add credit in that provider's
  billing settings.
- **Your plan does not include the model Bede asks for.** Upgrade the plan, or
  set that provider's model setting to one your plan includes.
- **Refusing because of a rate limit.** Your plan allows too few requests or
  too little text per minute. A higher plan raises the limit.
- **The API key was rejected.** Check the key, or create a new one.
- **This key belongs to the whole organization.** Claude keys made at the
  organization level (rather than inside a workspace) need to say which
  workspace to bill. Copy the workspace's ID from the Anthropic Console's
  workspace settings into `ANTHROPIC_WORKSPACE_ID`, or create a new key inside
  a workspace and use that instead.
- **Could not be reached.** The provider may be down, or the address may be
  wrong.

Under each reason you also see the provider's own words, which is what to
quote if you contact them. Each check is a real request and costs a tiny
amount on each provider's bill, so Bede allows one every 30 seconds. It is
worth pressing after you add credit, change a plan or paste a new key, rather
than finding out during a lesson.

**If no provider can answer during a lesson,** your child sees: "I can't reach
my thinking right now, so I can't answer yet. This isn't anything you did.
Please let a grown-up know, and we can try again a little later." That is your
cue to press **Check AI providers**. In **Ask Bede** you see the same reasons
as the check, provider by provider. Bede's log and the backend-failure alert
also record each provider's reason.

**You can add pages to Ask Bede.** Choose **Add pages** to show Bede a chapter,
a worksheet or a PDF (up to 6 files and 12 pages). Bede checks each file the same
way Practice Coach does, reads it as text, and nothing is saved. If your pages
would go to a cloud AI provider, you tick a box naming it first. **Remove pages
and start over** clears the pages and the conversation.

**The weekly report.** On each child's **Progress** page you see the last seven
days: what's waiting for you, what got done, one piece of work to show you, the
prayer and language sessions held, planned subjects not taught lately, and your
own notes for what comes next. It's put together from Bede's records; no AI
writes it, and it has no scores. To change what it shows, open **Ask Bede** and
choose **Change my weekly report**. Say what you want or tick the parts, then
press **Save**. One layout applies to all your children.

**Ask Bede runs the same safety check as a lesson.** Each message you send in
Ask Bede is checked the way your child's are before Bede answers. If the check
would stop a lesson, Ask Bede tells you so and shows the words your child would
have seen, which is useful when you are testing how Bede responds. If the check
cannot run (the AI provider is slow or down), Ask Bede says so and does not send
the message on. Essay Studio checks your child's writing the same way before
Bede comments on it.

## 11. Managing devices

Every tablet or computer that has ever logged in as a parent or a child
leaves a trace — not what was said or done, just "this device exists and
was last seen on this date." Log in with the parent password, open
**Setup**, and find the **Devices** card. It lists every device that's
logged in, with the one you're using right now marked "This device."

If a tablet is lost, stolen, or you're retiring an old one, tap
**Revoke** next to it. That device stops working immediately — the next
time anyone tries to use it, whether they're mid-login or already sitting
in a lesson, they're told plainly that the device's access was revoked
and to see the parent. Nothing about any other device changes: revoking
one tablet never logs out the rest of the family. If you ever revoke the
device you're using yourself, Bede asks you to confirm first, since
that one logs *you* out too.

You don't need to do anything here for this to work in the background —
revoking is the only action this card offers, and only matters when a
specific piece of hardware actually needs to be cut off. Revoking a
device is treated the same as the other sensitive actions on this page
(changing a password, switching AI providers, viewing the audit log): if
you haven't recently re-entered your password this session, Bede will
ask for it again before the revoke goes through.

## 12. Agentic loop insights (a technical card, safe to skip)

Bede occasionally needs a second, internal reply from the AI model within
the same turn: for example, if it tries to show a picture-study image
that isn't available, it gets told that and can recover with a real answer
instead of leaving the child looking at nothing. This never adds an extra
message for your child to wait through, doesn't affect session length or
break timing at all, and doesn't change anything about what Bede is or
isn't allowed to do. It's purely about how many behind-the-scenes replies
one turn takes.

If you're curious how often this actually happens, log in as parent, open
**Setup**, and find the **Agentic Loop Insights** card (below AI Provider).
Pick a time window (7, 30, or 90 days) to see how many tutoring turns
needed a second reply, how much longer those took, and a rough estimate of
the extra cost. These numbers are approximate, not an exact bill or log:
the card says so itself, since there's no simple date it can read this off
of exactly.

This card is meant for anyone curious about how Bede works under the hood,
not something you need to check regularly: everything about your child's
actual learning still lives on the Progress page in the next section.

## 12a. How Bede would order the day (a suggestion, not a change)

Bede can suggest an order for the subjects you have already chosen, and tell
you why it picked that order. It is a suggestion only: your Progress page can
show it, and nothing about your child's session changes unless you rearrange
the list yourself.

The rules it uses are deliberately dull, and all of them are about the
schedule rather than about your child:

- Morning Time opens the day.
- Anything you left a "pick this up here" note on comes next — your own
  instruction outranks any preference of Bede's.
- Subjects that ask for sustained attention (math, Latin, Greek, logic,
  language arts) sit earlier, while the day is fresh.
- Anything that hasn't come up in a couple of weeks gets nudged forward
  before it drifts further.
- Child-directed free study closes the day.

**Bede never adds a subject, removes one, or shortens one.** What is in your
child's day is your decision, and the planner only ever reorders the list you
built.

**Scripture, Saints, and Morning Time keep the position you gave them.** Bede
will not move a faith subject because of anything it has observed. Deciding
that your child "needs more Scripture this week" is not a judgment Bede is
willing to make, and quietly rescheduling it would be that judgment wearing a
timetable.

You will not see any reason that says your child is behind, weak, or slow,
because none of the reasons are about your child at all. And your child never
sees this page.

## 12b. Asking about progress from somewhere else (optional, technical)

If you already use an AI assistant — Claude Desktop, Claude Code, or anything
else that supports MCP — you can let it read your own family's progress data,
so you can ask "how is Ada doing in math?" wherever you already work instead of
opening this dashboard.

It can only read, never change anything, and it cannot reach a child's
tutoring session. It registers itself as a device, so you can revoke it from
your device settings exactly like a tablet you'd lost.

The same feature works the other way too: Bede can consult MCP servers you run
(your own book library, say) while you are testing ideas in "Ask Bede" — never
during a child's lesson.

Both are off until you set them up, and neither changes anything about how
Bede tutors. Setup instructions and the full reasoning are in
[docs/MCP.md](MCP.md).

## 13. Checking in afterward

- **Progress page** (**View Progress** at the top of Setup or the Pod Dashboard): narration scores, concept coverage, and
  Bede's sense of how that child learns best: available from the very first session
  (an initial, tentative read that sharpens as more sessions accumulate), not just
  after 3+. If Bede profiles your child as a kinesthetic ("learns by doing"),
  reading/writing, or visual learner, the same page shows a small observation
  confirming how often Bede has actually followed through (hands-on drawing/writing,
  written narration, or a shown visual aid, respectively): a sanity check on the
  adaptation itself, not a claim that the label makes your child learn better. An
  auditory profile changes how Bede teaches (favoring oral narration and discussion)
  but has no equivalent counter. There's no single tool call that cleanly signals
  it the way the other three have. Alongside the math mastery snapshot, a
  **Composition Mastery Snapshot** tracks how your child's narrations, oral or
  written, are coming along. It counts narrations from every subject except
  Morning Time, Scripture & Bible Study, and Saints & Catechism: Bede welcomes a
  child telling back a Bible story or a saint's life, but never scores it. It
  looks at five dimensions (covering the
  main ideas, logical order, richness of detail, their own words and voice, and
  connecting to prior learning). It builds from Bede's own silent scoring after
  each of those narrations, so it can show a first, tentative read after as few as 2
  narrations rather than waiting on a larger sample the way math's snapshot does.
  For students in grades K-2, a third **Phonics Mastery Snapshot** appears too,
  built from the light check-ins described in §5 above, six reading-foundations
  areas in their real developmental order (rhyming and sound play, letter sounds,
  blending simple words, blends and digraphs, long vowel patterns, and sight
  words), so you can see which comes next for your child rather than a jumbled
  list. Since these check-ins are occasional by design, this snapshot may take a
  little longer to show a settled read than the composition one does: an early,
  tentative label appears until enough check-ins have accumulated. Every student,
  at every grade, also gets a **Language Exposure Snapshot**: a light read on
  how they respond to the brief foreign-language moments described in §5 above,
  across six languages (Latin, Greek, French, Italian, German, Spanish). Unlike
  phonics' snapshot, there's no "next" language to work toward in a fixed order.
  This simply shows which languages your child has responded to most confidently
  so far, since it's meant as a signal for you, not a curriculum Bede is walking
  through.
- **How Bede adjusts a math lesson:** after a completed math task, Bede can use the
  existing encrypted work ledger to choose a different *way of asking*: a smaller
  question, a concrete example, less scaffolding, a gentle review, or a new
  application. This is a quiet teaching adjustment in the next turn, not a
  new score, a change to your chosen curriculum, or a claim that a particular
  technique has been proven to improve learning. Your lesson focus and the
  child's actual response always take priority. Bede does not store an
  additional copy of your child's answers for this feature. See
  [Adaptive Learning Intelligence](ADAPTIVE_LEARNING_INTELLIGENCE.md).
  If you want to inspect the methods the tutoring engine recommended, the
  parent-authenticated API at
  `GET /diagnostic/{student_name}/adaptive-learning` returns a bounded,
  factual history of suggestions and any later work in the same math skill.
  This is an advanced diagnostic endpoint, not yet a new Progress-page card.
  A recommendation is *not* a guarantee that Bede used it or that it
  improved learning. These records are removed when you delete the student.
- **End-of-session summary** (shown after a session ends; emailed to you only if you
  turned that on; in a session you opened as the parent, press **More** at the top, then
  **End session & generate summary**): highlights, narrations, areas to revisit, tomorrow's suggestion, and a
  virtue observed. If your child worked on Mathematics that session, and the
  diagnostic engine recorded any skill movement, a **Math Skill Growth** section
  is added automatically: a plain-language before/after ("Multi-digit
  multiplication: 42% → 61%, moved from developing to secure") built from the
  same real evidence behind the Progress page's math mastery snapshot below, not
  a guess. It only appears when there's something real to report; a session with
  no math, or no measurable movement, gets the same five sections as before.
- Every session is saved as an encrypted transcript, viewable from the same place.
- If a child's voice changes enough that verification starts failing (common after
  a cold, or over months of growth), re-run enrollment from the Pod Dashboard.
- **Deleting a child's data:** Pod Dashboard → that student's card → **Delete all
  data…** (the same button on a saved child's card in Setup takes you there), then type their name to confirm. This permanently removes everything
  Bede has stored for them: narration history, learner profile, mastery tracking,
  session transcripts, voice enrollment, all of it, not just today's plan. It
  cannot be undone. See `docs/DATA_RETENTION.md` for the full, table-by-table list
  of what's kept and for how long.

### The formation routine card

On the Progress page, **Formation Routine** shows, for the last 30 days, the
days each formation subject was in the lesson (Morning Time, Scripture & Bible Study,
Saints & Catechism, Latin, Greek) and the prayers, poems and words that were
part of Bede's lesson on those days: the day's opening and closing prayer, the
week's prayer and poem, the week's Latin or Greek word, and St. Thomas Aquinas
in the week of his feast. A prayer or poem shown on several days sits on one
line with its dates.

It is a record of the routine, not of your child. Bede never scores a child's
faith or character, and this card keeps to that: it holds nothing about whether
your child took part, what they said, or how long it took, there is no total,
streak or target, and it is never compared between your children. It lists
what was in the lesson Bede was given, which is not the same as every word Bede
said. Your child never sees it. It is deleted with the rest of a student's
data and is part of the export.

## 14. The beta survey (during the beta only)

Once your child has a few sessions behind them, the Progress page may ask
you five short questions: how many days Bede has actually been used, what
it did to your own teaching time, whether what Bede does with a narration
is better or worse than what you would have done, whether Bede has ever
said something you had to correct, and the one thing that would make it
genuinely useful to you.

Some things worth knowing about it:

- **It never asks you to rate your child.** Every question is about the
  software or about your own day. That is a rule, not a coincidence: this
  product does not score children, and a survey is not an exception to it.
- **Nothing about your child is sent.** Your answers go to us as one
  email and are not stored on any server. No names, no scores, no
  transcripts travel with them.
- **"Not now" is honoured.** Dismissing it asks again in a fortnight;
  "Don't ask me again" means never, on that device.
- **It only appears if the person running your deployment configured a
  feedback address** (`FEEDBACK_EMAIL`). On a deployment without one you
  will never see it.

There is a longer version at [agnusdei.ai/survey](https://agnusdei.ai/survey/),
including questions about what a year of this should cost. If you help
run a homeschool co-op, there is a separate one for that at
[agnusdei.ai/educators](https://agnusdei.ai/educators/).

## Troubleshooting

- **"Too many requests" on login**: the rate limiter (10 attempts/minute per
  device) tripped, usually from repeated rapid retries. Wait a minute.
- **A subject feels generic / not grade-appropriate**: only grades K, 4, and 8
  currently have curated curriculum content (books, math scope, composer/artist
  study). Other grades fall back to general guidance until more years are added.
- **Voice check keeps failing**: try re-enrolling; background noise and phone/tablet
  mic quality affect matching more than most people expect.


## Aesop's fables in Year 1

In Living Books, a Year 1 child (kindergarten or first grade) has one
Aesop fable a week, from a fixed list of 33: eleven a term, with one extra
"choice week" each term when your child picks a favourite to tell again.
If you plan in four terms instead of three, the same 33 are shared out
across your four.

Read the week's fable from your own copy. Any edition is fine; older
public-domain translations are free online. Bede will ask whether you have
read it today, and if not it may tell it briefly in its own words. Then
it asks your child to tell the story back.

Bede knows each fable's lesson but never says it. It asks what your child
learned from the story and lets them find it themselves.

If you type your own current unit for Living Books, Bede follows that
instead and the fable list steps aside.

The fable list is part of Bede's new curriculum features, which are off
until whoever runs your server turns on Curriculum Intelligence (the setup
form's "Optional features", or `CURRICULUM_ENGINE_ENABLED=true`). Until
then, Living Books works exactly as before.

## Reading and spelling (grades 3-8)

Bede measured reading only up to 2nd grade. Phonics covers decoding for
K-2, and composition measures your child's *writing* from their narrations.
Between them there was nothing for reading in grades 3-8, and no
spelling measurement at any grade. A 5th grader could work with Bede for a
year and you'd learn nothing about how they read.

There is now a **Reading & Spelling** picture on the Progress page for
grades 3-8, built from ten areas in the order reading actually develops:

| | Area |
|---|---|
| **Word recognition** | Reading longer words · Spelling patterns & rules · Prefixes, suffixes & word roots · Homophones & tricky spellings · Reading smoothly and with expression |
| **Understanding** | Word meanings · Retelling what the text said · Reading between the lines · How a text is built · The author's craft & purpose |

**It is built by noticing, not by testing.** Bede never sets your child a
reading test. The evidence comes from what an ordinary lesson already
reveals: a long word they stall on, a homophone chosen wrongly in
copywork, a narration that reorders events, an inference they reach without
being asked. At most one observation per session, and your child is never
told any of it is happening.

**Next steps follow the order reading develops, not the lowest number.** If
your child is still working at decoding longer words, that's what Bede
points you to: even if a later area scores lower. A child still sounding
out *disappointment* has no attention left over for the author's purpose,
and pointing you at the latter first would be advice you couldn't use.

**Spelling at every grade, kindergarten to 8.** Kindergarten and grades 1-2
practise spelling in Sound Time (above) and Bede also notices it in lessons.
Grades 3-8 have no practice round: Bede notices spelling in ordinary Language
Arts and Living Books lessons (patterns and rules, word parts, and homophones,
with a different example of what that looks like for each grade) and counts a
spelling quiz you confirm in Practice Coach. Grades 9-12 are not assessed for
spelling on purpose, since the upper courses teach none.

**Why spelling gets its own explicit attention.** Three of the ten areas
touch spelling directly, which is deliberate for English specifically.
Languages with regular spelling: Finnish is the standard example, with
close to one letter per sound: let children decode fluently within months,
so their curricula move to comprehension almost immediately. English hides
meaning behind spelling that pronunciation actively contradicts (*sign* →
*signature*), so explicit work on patterns and word roots does more for an
English-speaking child than it would for a Finnish one. More structure
here, not less.


## If you already use your own Latin or Greek programme

Bede is the practice beside your course, never the course itself. Whenever
you list your curriculum in **Curriculum Resources You Already Use** (in the
session-context panel), the Latin and Greek subjects change how they behave:

- **Your sequence wins.** If your child brings vocabulary, a paradigm, or a
  phrase from their own lessons, Bede drops its own weekly term and works
  with what they brought.
- **Your terminology wins.** Bede will not tell your child their programme
  teaches something in the wrong order or uses the wrong word for a form.
  Where your course's wording differs from Bede's, Bede uses yours.
- **Bede stops presenting its term as "the lesson."** It's offered as
  something extra to enjoy alongside the real course, not as what your child
  ought to be covering this week.
- **Bede defers rather than pre-empting.** If your child asks something
  their own course will cover later, Bede will say their teacher or book
  will get to it rather than answering it badly first.

This applies to Latin and Greek only. Mathematics, Logic and the other
subjects relate to your curriculum resources differently: see §5.

## What your child works on in mathematics, year by year

The math scope now targets what an independent or classical preparatory
school expects, which means **grade 8 is a full Algebra I year** rather than
the lighter grade-8 scope a conventional curriculum sets. That has knock-on
effects earlier:

| Year | Scope |
|---|---|
| K-1 | Counting, number bonds, skip counting, shapes, measurable attributes |
| 2 | Addition/subtraction within 100, place value to 1,000, arrays as the bridge to multiplication, money, time |
| 3 | Multiplication and division fluency, factors and multiples, order of operations, unit fractions, area and perimeter |
| 4 | Multi-digit multiplication and long division, primes and factorization, mixed numbers, angles, multi-step problems |
| 5 | All four decimal operations, multiplying **and dividing** fractions, volume, coordinate plane — **the last year of pure arithmetic** |
| 6 | Pre-algebra begins: ratios and percent, negatives and absolute value, expressions and one/two-step equations |
| 7 | Pre-algebra completed and **Algebra I begun**: exponent laws, multi-step equations, variables on both sides, inequalities, factoring linear expressions |
| 8 | **Algebra I**: roots and irrationals, scientific notation, polynomials, factoring, quadratics by factoring, systems, slope-intercept form, Pythagorean theorem |

If that pace doesn't suit your child, adjust their grade level rather than
pushing: the whole point of a mastery-based approach is that the child sets
the pace and the map stays honest about where they are.


## The work ledger: what your child has actually done

Bede keeps two different kinds of record about each student, and it's worth
knowing which is which.

The **mastery snapshots** on the Progress page are an *inference*: "how
likely is it that this child has this skill." They're useful, and they're
still a judgment Bede is making about your child.

The **work ledger** is not a judgment at all. It records what actually
happened: on this date, in this subject, a task in this skill was
completed, and it took no help / a hint / real help. Counts and dates,
nothing more. There is deliberately no score, no level, no average and no
percentage anywhere in it, because each of those would quietly turn a
record of work back into a verdict on the child.

Two things it will not do:

- **A missed attempt is never logged as work.** If your child tried
  something and didn't get it, that belongs in the mastery picture, not in
  a ledger of what they finished. This is a record of accomplishment, not
  of failure.
- **It never ranks your children against each other.** The pod view shows,
  per skill, *who has done the work and how often*: a roster, not a
  league table. There is no per-child total, students are listed
  alphabetically so the order can't shift with the numbers, and a child who
  hasn't done a piece of work simply isn't on that skill's list rather than
  appearing at zero beside a sibling.

**What it's for.** If you're running your pod as a team, this is how you
arrange one child to help another without measuring either of them against
the other. "Ada has finished long division fourteen times unaided; Wren is
just starting it. Ask Ada to show her" is a decision made from evidence of
work done, and the age of either child is irrelevant to it. That's the
whole idea: a more experienced team member trains a less experienced one,
and what makes them more experienced is what they've actually done.

Parent-facing only. Your children never see any of it, their own or each
other's.


### What Bede notices about the work

**Bede is a guide, not the teacher.** You teach. Bede sits alongside your
child during the lesson and afterwards tells you plainly what it saw: the
way one adult describes a piece of work to the adult responsible for it.
None of what follows is a grade, a level, or a judgment about whether your
child is doing well enough. It's one observation, handed to the person who
decides what it means.

Everything Bede notes is measured against **what the task asked for**,
never against another child, never against what a child that age "should"
be doing, and never against how your own child did last week. That last one
sounds like encouragement and isn't: it turns an observation into a running
comparison your child can lose.

Three things, and Bede leaves out any of them it didn't actually see.

**How well the work was done**

| On the card | What Bede saw |
|---|---|
| *(no note)* | It did what was asked, and nothing was wrong with it. Perfectly good work — it just doesn't need pointing out. |
| *(no note)* | It did what was asked and the thinking was visible: you could follow how they got there. |
| **One to show** | It's good enough to hand another child as the example. |

**How far past the task they went**: the one to watch

| On the card | What Bede saw |
|---|---|
| *(no note)* | They answered the question they were asked. |
| **Went further** | They went past it without being told to: connected it to something else, asked what would happen if, or checked their own answer a second way. |
| **Their own idea** | They brought a genuine idea, question, or method of their own. Bede keeps this rare on purpose — if it's handed out for enthusiasm, it stops meaning anything. |

Correctness can't tell apart a child who answered the question from a child
who answered it *and then asked a better one*. This is the only column that
can, and it's where initiative actually shows up.

**How much the work still costs them**

| On the card | What Bede saw |
|---|---|
| *(no note)* | It took real effort and full attention. That's normal, and it's *good*, for work that's new to them. |
| *(no note)* | They worked without strain. |
| **Came easily** | It barely costs them anything now. |

**This one is about effort, not speed.** Bede never times your child, never
hurries them, and never mentions pace to them: a child who feels raced does
worse work and enjoys it less. What's worth knowing is that a skill has
stopped costing them everything they've got, because that's what frees up
room for the next thing. A quick answer that skipped the thinking doesn't
count as *came easily*; it doesn't count as good work at all.

**And separately, how much help it took**: on their own, after a nudge, or
worked through together. This describes what the *work* needed, not what
your child is capable of. Every piece of real teaching involves help; the
useful signal is watching how much of it a skill needs over time.

Four things Bede will not do:

- **It won't note what it didn't see.** Anything it didn't genuinely
  observe is left blank, and the card tells you how much it noted and how
  much it didn't, so a blank never quietly reads as a poor result.
- **It won't count anything down.** You'll notice the tables above have
  gaps: solid, ordinary, careful work simply doesn't get a note, because
  putting "adequate" or "deliberate" on screen would read as a mark against
  it. Nothing here has a "poor" or a "slow" at the bottom of it.
- **It won't judge your child, only their work.** "That narration was one to
  show" is something Bede saw. "That child is exemplary" is a claim about a
  person, and Bede has no standing to make it.
- **It won't average anything.** You get counts, never a mean, a grade or a
  percentage: those turn a record of work back into a verdict.

**Where you can see initiative.** Pull those three together and a pattern
shows up: work done well, taken further than it was set, and no longer
costing much, and which skills that happened in. There's no badge, no
threshold, no "is/isn't" attached to it. Whether your child is a learning
entrepreneur isn't a call Bede is competent to make. What it can do is
notice the evidence and put it in front of you.


### What's been taught lately

A card on the Progress page, above the ledger, answering a question you
couldn't previously ask.

You could always see that History had produced almost nothing. What you
couldn't see was **which of two completely different situations you were
in**: History was never actually on the plan, or History was on the plan
for six weeks and got opened twice. The first is a scheduling fix. The
second is a conversation. They look identical from a blank column.

So the card lists each subject on that student's plan and when it was last
*actually taught* — anything untouched for a fortnight or more first, then
a short line naming the subjects that are being kept up. "Not yet started"
is its own state, separate from "not lately," because a subject you haven't
got to isn't a subject you're neglecting.

**This is about the plan, not your child.** There is no score on this card,
nothing about how well anything went, and no measure of interest or effort.
A subject goes untaught for all sorts of reasons — the hour it's scheduled,
the book, a hard fortnight, or a child who needs it approached a different
way. You know which. Bede genuinely doesn't, and won't pretend to.

Parent-only, like everything else built on the ledger. A child shown "you
haven't done History in three weeks" has been handed a reproach.

### Where you'll see the ledger

Two cards on the Progress page, both parent-only.

**What's Been Done**: per student, for the last 90 days. Every skill they
worked, how many times, how much help it took, and anything Bede thought
worth pointing out. Under it, a short **Where you can see initiative**
panel: work done well, taken further, and no longer costing much, plus the
skills that happened in. A "what do these mean?" link on the card explains
every phrase on it, so you never have to come back here to read it.

**Nothing on this card ever counts down.** Only the notable end of each
scale ever appears, and a count that would read zero isn't shown at all. If
a week's work was solid but ordinary. Did what was asked, at a pace that
took real effort, all of which is perfectly good work. You'll see the work
itself and how much of it Bede noted, and the initiative panel simply won't
appear. It shows up when there's something in it to show you and stays away
otherwise. A row of zeros under a heading about initiative would be a
verdict on your child dressed up as a count, which is precisely what this
card exists not to do.

Each skill also says how much of its work Bede **noted** and how much went
by **without notes**. That difference matters in both directions: Bede
leaves things blank when it didn't see enough to say, so "without notes"
must never be read as a poor result, and ordinary work that Bede *did*
watch closely must never be mistaken for work nobody looked at.

You'll notice this card looks nothing like the mastery snapshots above it.
That's deliberate. Those show bars, because they're estimating how far
along your child is. This shows counts, because it's recording what
happened. Giving them the same look would blur two quite different claims.

**Who's Done This Work**: only appears when you have more than one
student. Organised **by skill**, with the children who've worked each one
listed underneath, alphabetically. That shape is chosen on purpose: a list
of children with numbers beside them would read as a table of who's ahead
no matter what the numbers meant. There's no total per child anywhere, the
order never changes with the counts, and a child who hasn't worked a skill
simply isn't listed under it rather than appearing at zero next to a
sibling.

Use it the way you'd use any record of completed work on a team: to spot
that one of your children has finished something another is just starting,
and ask the first to show the second. Your children never see either card.

## A short day for kindergarten to grade 2

For a suggested daily routine, with what you do, what your child does and what
Bede does today, see [A short day for kindergarten to grade 2](K2_DAILY_ROUTINE.md).

## Map practice (kindergarten to grade 2)

During History, Nature Study or Living Books, Bede may offer a K-2 child a
few minutes of map practice, at most once a session. There is nothing to
turn on. Kindergarten practises position words and maps as pictures from
above, grade 1 symbols, a key and the four directions, and grade 2 the
compass rose, simple grids and land and water. Your child watches one,
does two with hints, then does three alone by tapping.

- Bede never asks for your street, address or neighbourhood, and the
  practice maps name no real place.
- The maps and their answers are made by Bede's own code, not by the AI.
- There is no map score. Each question your child gets right alone appears
  in the work ledger on the Progress page, and nothing else is kept.
- Each question is read aloud in Bede's own voice, the same one your child
  hears in the chat. Turning Bede's voice off turns the reading off too.

See `docs/MAP_PRACTICE.md` for the detail.

## Sound Time: phonics practice (kindergarten to grade 2)

During Language Arts or Living Books, on a day those subjects are in your
child's plan, Bede may offer a few minutes of phonics practice, at most once
a session. Your child watches one word, does two together (tapping a letter
says its sound), then does three alone. Kindergarten starts with rhymes, grade 1 with
blending simple words like *cat*, and grade 2 with blends and digraphs like
*sh* and *ck*. As your child's phonics record shows a step is secure, the
next practice moves on to the next one.

**Choose what Bede may offer, per child.** In each K-2 student's card in
Parent Setup, under **Practice Bede may offer**, pick one (the same setting
covers Number Time, below):

- **Off**: Bede offers no practice. One tap.
- **Only sets I approved**: Bede never chooses on its own. Practice made from
  a quiz you uploaded still needs your approval before your child sees it.
- **Today's subjects too** (the default): Bede may also offer a round, but
  only in a subject already in today's plan, and only from its own fixed word
  lists and number problems. It never makes up a word or a question.

You see each offer: it appears in the conversation as a card ("Sound
Time"). If your own lesson focus or a "where we left off" note points
somewhere else, Bede follows your plan instead.

What is kept:

- Each question your child gets right alone adds one row to the work ledger
  on the Progress page and counts toward the phonics picture at half the
  weight of a live check. Right on the second try counts at a quarter. These
  weights are product choices, not research findings. From a fresh record,
  one right answer is never enough to mark a step secure; two right first
  tries are.
- Only the first round in each sign-in is recorded, at most three answers.
  A round counts once its first answer is recorded, so opening a round and
  leaving, or a round that would not load, does not use it up. "Another one"
  still works and is practice only, and your Progress page says so. Your
  child's screen looks the same either way.
- Practice answers do not hurry the reading picture past its "still getting
  to know your learner" stage; that stage follows Bede's own checks in
  lessons. While it lasts, Progress shows the two counts separately, for
  example "0 lesson check-ins so far, plus 3 practice answers".
- If a round says it needs sound, turn on Bede's voice. Practice is spoken
  in Bede's own voice, the same one your child hears in the chat.
- A child tapping at random still lands on the right answer within two tries
  about half the time or more (56% with three choices, 44% with four). That is
  why only one round a sign-in is recorded, and why the record only picks the
  next practice step, never a placement or a label.
- A question that ended with the answer shown records nothing. Saying "not
  now" records nothing.
- The words, pictures and answers come from Bede's own code, never the AI.
  To speak in Bede's voice, the round's fixed lines (the instruction, the
  example, a letter's sound, and "That's it" or "Let's look again") go to
  the same speech service that voices Bede's chat replies. Your child's
  answers never do. With Bede's voice turned off, the round is shown without
  speech, and sight-word practice (which works only by ear) waits until
  sound is on. Bede never judges how your child pronounces a sound.

The words are English phonics. In a Spanish session the instructions are in
Spanish and the words stay English.

**Turning the newer check-ins off.** Bede's quiet notes about how your child follows a story are on by default. An installation can turn them off with `NEW_EVIDENCE_ENGINES_ENABLED=false` in `.env`; the spelling step and quizzes you confirm still count, and nothing already recorded is deleted. To stop the spelling step for one child, set **Practice Bede may offer** to **Off**, as for every Sound Time round.

**Spelling (kindergarten to grade 2).** At the end of a Sound Time round,
your child can choose **Spell some words** (kindergarten: **Spell some
sounds**). Spelling starts early, at the level a five-year-old can do.
*Kindergarten* is sounds and their letters, never conventional spelling: one
round asks one thing, such as which letter says a sound Bede makes, which
letter a pictured word starts with or ends with, or "sound boxes" where your
child taps a box to hear one sound of a short word like *hat* and then picks
that sound's letter. *Grade 1* spells simple words like *cat* by tapping
letter tiles into order. *Grade 2* adds blends and digraphs like *ship* and
*frog* and the common long-vowel patterns like *cake*, *rain* and *tree*.
Every step starts with one together first, then your child's turn, with the
same two tries and the same "here is how it is spelled" as the rest of Sound
Time, and every step can be finished by tapping alone. The words and letters
come from Bede's own lists and the answer is checked by Bede's code, never the
AI. Spelling is only offered when Bede's voice is on, since every word or
sound is heard. It keeps one recorded round per sign-in of its own, at the same
weights as Sound Time, and it counts toward the **Stories & spelling** row on
the Progress page, not the reading foundations row. Bede never says an answer
is wrong or gives a score.

**Stories & spelling on the Progress page (kindergarten to grade 2).** Beside
the reading foundations row, a K-2 child now has a **Stories & spelling** row.
It shows how your child follows a story read aloud (who, what and where;
retelling it in order; words from the story; connecting it to other things)
and spelling (sounds and their letters in kindergarten, short words from
grade 1). Bede notices these in ordinary
Language Arts and Living Books lessons, after a story is read or told, and
never quizzes your child for them. It never records whether your child liked
a story, how hard they tried, or anything about their faith. A reading or
spelling quiz you upload and confirm in Practice Coach counts here too, at
half the weight of a live check; a "why do you think" question on a K-2 quiz
records nothing.

## Number Time: practical math (kindergarten to grade 2)

During Mathematics, on a day it is in your child's plan, Bede may offer a few
minutes of hands-on number practice, at most once a session. It follows the
same pattern as Sound Time: your child watches one problem, does two together,
then three alone. The pieces are:

- **Counters**: count them, or say whether there are more red or more yellow
  (a red counter is solid and a yellow one is a ring, so the two never differ
  by color alone).
- **A ten-frame**: put counters in, or take them out, to show a number, add
  some more, or take some away; or say how many are there in all, or left.
- **A number bond**: a whole and its two parts, with one part missing.
- **Plates of counters (grade 2 only)**: the bridge to multiplication and
  division, met a year before they are named. Your child counts plates of 2,
  5 or 10 by 2s, 5s or 10s; says how many are on several equal plates; or
  shares a pile of counters fairly onto plates and says how many each gets.
  No times or divide sign is ever shown: those come in grade 3, as Bede's
  year plans already set out.

Kindergarten starts with counting, grade 1 with adding, and grade 2 with
adding past ten on two ten-frames. As your child's math record shows a skill
is secure, the next round moves on to the next one. Only skills already in
Bede's math record are used: counting objects, comparing quantities, adding
and taking away within 20, number bonds, and for grade 2 skip counting and
equal groups. Sharing fairly counts toward equal groups, the same skill, so
your child's math record has no separate "division" line before grade 3.

Your child answers by tapping a number, by tapping which row has more, or by
putting counters on the frame and tapping **Check**. A counter can be dragged
onto the frame, or a box tapped, or the large **Put in a counter** and **Take
one out** buttons pressed, so dragging is never the only way. Nothing is
typed.

The setting is the same one as Sound Time (**Practice Bede may offer**, in
each K-2 student's card), and so are the rules for what is kept: a question
right alone adds one row to the work ledger and counts toward the math picture
at half the weight of a live check, right on the second try at a quarter, and
an answer that was shown counts nothing. These are product choices, not
research findings. Putting counters on the frame counts only as counting,
even when the question was about adding, taking away or a number bond: the
frame does the sum for anyone who counts the boxes, so only picking the
answer from the choices counts toward adding, taking away or number bonds.
Only the first Number Time round in each sign-in is
recorded, at most three answers, separately from Sound Time's round, and your
Progress page says so. Practice answers do not hurry the math picture past its
"still getting to know your learner" stage; while it lasts, Progress shows
Bede's lesson check-ins and the practice answers as two separate counts.

Every number and every answer comes from Bede's own code, worked out twice
(once from the sum and once by counting the picture), never by the AI.
Number Time speaks in Bede's own voice, the same one your child hears in the
chat. To do that, the round's fixed lines (the question, the worked example,
and "That's it" or "Let's look again") go to the same speech service that
voices Bede's chat replies. Your child's answers never do. Turning Bede's voice
off in the chat turns it off here too. Every Number Time question can be
answered from the picture on screen, so it works without sound too.

## Letter Time: handwriting (kindergarten to grade 2)

During Language Arts, on a day it is in your child's plan, Bede may offer a few
minutes of handwriting practice, at most once a session. It uses the letter
shapes you picked in your child's card (**Handwriting style for Letter Time**;
pre-cursive unless you choose otherwise).

- **Watch:** a pen draws the letter on handwriting lines, one stroke at a
  time, while Bede says how each stroke goes ("Start at the top line, pull
  straight down. Lift your pencil. Start at the middle line, slide across.").
- **Together:** your child traces a faint copy with a finger or a stylus. A
  numbered dot shows where each stroke starts, and an arrow which way it goes.
- **Your turn:** the copy hides and your child writes alone, then taps **I
  wrote it** to see Bede's letter over their own and compare the two.

Kindergarten writes single letters, capitals and numerals; grade 1 writes three
letters side by side with the same small space between them; grade 2 writes a
short word or two, keeping the letters the same size and evenly spaced.

**Bede never checks, marks or scores your child's writing.** Your child
compares their letters with the model themselves, which is how copywork has
always been corrected. What your child writes stays on the tablet while the
round is open and is gone when it closes: it is never sent to the server or to
any AI, and nothing in the round asks an AI anything.

Every step can be finished by taps alone (**I traced it**, **I wrote it**,
**Show me again**), so a child who cannot yet control a pencil is never stuck.
The same setting as Sound Time and Number Time (**Practice Bede may offer**)
governs whether Bede offers it. When your child finishes a round, one row is
added to the work ledger saying a handwriting round was done; that is the whole
record, and only the first round in each sign-in is kept. There is no
handwriting score and no mastery estimate. Like the other rounds, Letter Time
speaks its fixed lines in Bede's own voice, never anything your child writes.

## Printing a K-2 round, or saving it as a PDF

When your child finishes Sound Time, Number Time or Map Practice, the last
screen has a **Print or save as PDF** button. It opens your device's own
print dialog, the same one Practice Coach's worksheets use, so it works the
same way on Windows, a Mac, an iPhone or iPad, Android and Linux: print to
paper, or choose "Save as PDF" (on an iPhone or iPad, share the print preview
to Files) to keep a copy.

The sheet has your child's name and date lines, the round's questions with
their pictures, and a line or a box to circle for each answer. It shows each
question the way "Your turn" does, so nothing on the page gives an answer
away, and it carries no answer key. Questions that only work by ear (a word
to listen for, a sight word Bede says aloud) are left off, because paper
cannot say them. Printing records nothing and sends nothing anywhere.

## The writing pad: drawings, and where they go

When Bede invites your child to write or draw by hand, a full-screen
writing pad opens over the chat: a real sheet of letter paper (composition,
graph, dots, staff, nature journal, or blank), ruled to your child's grade,
with a pen, a pencil, and an eraser. Nothing here needs setting up, and
there is no parent control to configure. What is worth knowing is where the
work goes.

**A page waits while your child talks to Bede.** Going back to the
conversation and returning to the pad finds the same drawing, the same
paper, the same colors. Your child does not have to finish in one sitting,
and does not have to send a half-finished drawing to Bede just to keep it.
This lasts for as long as the tablet stays signed in to that session: it
survives switching to the chat and back, and a page refresh. It does not
survive signing out, closing the tab, or a different device. Sending a
drawing to Bede does not clear the pad either: the page stays exactly as it
is until your child starts a new one, so they can carry on with the same
piece of work or add to it.

**Nothing about this reaches the server.** The page is held by the browser
on your child's own tablet, in the storage that browsers throw away when the
tab closes. It is not sent to Bede's server, not written to your database,
and not part of anything you would delete from the Pod Dashboard. The one
exception is the same one as before: a drawing your child deliberately
*sends* to Bede, with the **Done** button, travels as part of that message
exactly as it always did.

**A fresh page is your child's own decision.** The **New page** button puts
the current page away and gives them a clean sheet. Bede asks first when
there is work on the page, and offers to save it before it goes. Nothing
else clears a page: no timer, no rule, no hidden limit they can't see.

**Keeping a drawing.** **Save** downloads it to the tablet as an ordinary
image, like a photo. **Print** puts it on real paper at true size. Both
happen entirely on the device; neither sends anything anywhere.

**There is one limit, and your child is told about it.** A single page can
hold about 2 MB of drawing, which is on the order of twenty minutes of
unbroken scribbling: far more than a normal lesson produces, and small
enough that it can never fill up the tablet. Past about four-fifths of that,
a quiet line appears saying the page is nearly full. If a page does pass the
limit, Bede says so plainly, in words, while the drawing is still on the
screen: this page can't be kept, save it to your device if you want it, then
start a fresh page. The drawing is never taken away mid-sentence, and it is
never silently truncated into half a picture.

### Grades 9-12 on the Progress page

Bede tutors every grade from kindergarten through 12. **Mathematics is
measured for grades 9-12** against a high-school skill map: Geometry, Algebra
II, the beginnings of precalculus (the unit circle, trigonometric functions,
composing and inverting functions), and high-school statistics and
probability. The Mathematics row on Progress fills in for a 9-12 learner just
as it does for a younger child, starting from "still getting to know your
learner" and settling as real math lessons and marked math quizzes add
evidence. Bede assumes a high-school learner has probably met the earlier
material, never that they have mastered it, so nothing shows as secure until
Bede has seen it.

**Science and Nature Study are measured for grades 9-12 too**, against what
that year's course teaches. Science follows the year's course: Biology in
grade 9, Chemistry in grade 10, Physics in grade 11, and Earth and
environmental science in grade 12, with the practices the course teaches
(measurement, data and uncertainty every year, designing an investigation in
grade 9, and models, claims and their limits). Nature Study follows the field
work the year teaches: keeping an accurate field record, identifying by
diagnostic features, change over time, the ecology of a place, and
stewardship and conservation. Bede records only what your learner's own
course teaches, so a physics student is never marked on cell biology. A
learner moving up from grade 8 keeps everything already recorded; the
Science and Nature Study rows then show the high-school picture. As in every
grade, Bede never records wonder, delight, how a drawing looks, or anything
about faith.

**Reading is measured for grades 9-12 too**, in Language Arts and Living
Books, against what that year's literature, composition and logic courses
teach a reader to do: close reading and textual evidence, academic vocabulary
and etymology (a term in its precise sense, or a borrowed word like *nostos*
or *utopia* worked out from its origin), literary analysis, figurative
language and rhetorical devices, argument analysis (an argument in the
reading, taken apart and judged), an author's purpose and context,
comparative reading, and research and synthesis. On Progress this row is
called **Reading** for grades 9-12, because spelling is measured for grades
3-8. Bede notices these in ordinary lessons and never sets a test to produce
them, and it records how well your learner read, never whether they agree
with a book's moral or religious claims. Your learner's own essays are
recorded by Essay Studio on the writing and argument rows, so nothing is
counted twice. A learner moving up from grade 8 keeps everything already
recorded, and the row then shows the high-school picture. A marked reading
or spelling quiz counts toward reading and spelling for grades 3-8. For grades
9-12 a marked reading quiz counts toward this row too (a question about what a
word means toward academic vocabulary, a "why" or judgement question toward
literary analysis, and a question about what the passage says toward close
reading). Spelling isn't measured for grades 9-12: the year's courses don't
teach it, so Bede won't show you a record for something the year never covers,
and a marked spelling quiz at these grades doesn't change the row.

**History and Geography are measured for grades 9-12 too** (History unless it has
been turned off, as above). History follows
the year's history course (the ancient world in grade 9, the medieval and
early modern world in grade 10, United States history in grade 11, and
government, economics and the modern world in grade 12): chronology and
context, geography and exchange, causes and consequences, change and
continuity, how governments, laws and economies work, sourcing and
corroborating evidence, and how historians' interpretations differ. Bede
records how well your learner reasons about the past, never which side,
party or policy they favour, and never anything about faith. Geography comes
from map practice at the grades 9-12 level: bearings and back bearings,
ratio scales, and latitude and longitude across the equator and the prime
meridian. Everything else on the
page works as it does for any grade: narration history, the writing row, subject coverage, the work you can
see Bede noticed, and the pod view. On the educator's assessment
screen, DIBELS 8 also covers only kindergarten through grade 8, so for a
learner in grades 9-12 you choose the grade printed on the report you are
entering.
