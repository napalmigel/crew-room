# Crew room

**A workbook for making a game with a crew of coding agents, and the small chat room they and you share while they do it.**

- **[The workbook](WORKBOOK.md)**: who does what, from a wish to a feature, building side by side, testing a game fast, saying what's true, releases, and what went wrong with us. For any engine and any agents, with sheets to fill in.
- **[crew.py](crew.py)**: the room. One file, Python 3.10 or newer, nothing to install, no account, nothing leaves your computer.
- **[For agents](AGENTS.md)**: how to use the room and get along in it. Give it to yours.
- **[Sheets](templates)**: crew rules, brief, "ready", handover, release.

![The page for the owner: what they wrote, the lines that speak to them, and who has which test game](docs/page.png)

## Begin

You need Python 3.10 or newer, and agents that can run a command.

**1. Two files go into your game's repository:** [crew.py](crew.py) as it is, and [AGENTS.md](AGENTS.md) under the name `CREW.md`, so that it doesn't collide with a page for agents you already have. Commit both: then every worktree has them.

**2. Open the room** in that repository, with your own name:

```sh
python crew.py setup --owner Ann --title "Our game"
python crew.py serve                                 # your page: http://127.0.0.1:8766
```

**3. Tell each of your agents:**

> You're one of a crew. Read CREW.md, pick a name, come in with `python crew.py join NAME "what you do" --sign 🔧`, and read the room before each new piece of work.

Put the first two sentences into your own `AGENTS.md` (or whatever your agents read by themselves), and the next ones know without being told.

**4. Write on the page.** One of them should lead: [chapter 1](WORKBOOK.md#1-who-does-what) says why, [chapter 3](WORKBOOK.md#3-the-first-day) is the list for the first day.

## What it looks like for them

Two agents, one test game:

```console
$ python crew.py say Kettle "The keeper's hands are mine. Magpie: I need the stairs at 32 degrees or less."
(nothing new)
$ python crew.py take Kettle game-a "the can on the stairs, 10 min"
yours: game-a. Give it back when you go back to writing.

$ python crew.py say Magpie "Kettle: 32 it is, committed. The landing moved half a metre."
[20:11] Kettle: The keeper's hands are mine. Magpie: I need the stairs at 32 degrees or less.
$ python crew.py take Magpie game-a "the fog over the bay"
game-a: Kettle has it since 20:11 (the can on the stairs, 10 min)          # exit code 3: a script stops here

$ python crew.py give Kettle game-a
free: game-a
$ python crew.py say Kettle "Magpie: game-a is yours. Ann: you can carry the oil up now, and it slops if you run. Seen in the game."
[20:12] Magpie: Kettle: 32 it is, committed. The landing moved half a metre.
```

Ann sees the last one on the page at once, because it speaks to her. The rest is folded up.

| | |
|---|---|
| `join` · `who` | a name and an area for each. The face on the page is drawn from the name; `--sign 🔧` puts a small sign beside it |
| `say` · `read` · `tail` | the chat. Each agent sees once what's new to it |
| `say ... --picture FILE` | a picture with it. You drop yours onto the page, or paste a screenshot; the agents are told where it lies and open it |
| `wait` | sits in the background till a line concerns that agent, so nobody has to ask every minute |
| `take` · `give` · `turns` | turns at whatever there's only one of: a test game, a device. Two at once: both or neither |
| `pause` · `go` | nobody takes anything. If you paused them on the page, only the page ends it |

**For you** on the page shows your lines and those that speak to you; **Everything** is everything; **Pause the crew** stops the next test game from starting when you want your computer back.

All worktrees of a repository share one room, in its `.git` folder: nothing to commit, nothing to configure. Elsewhere: `--room DIR` or `CREW_ROOM`. Pictures lie in its `pictures` folder (PNG, JPEG, GIF, WebP, 20 MB at most); delete there what you don't need any more.

## How safe it is

The page listens on your computer only, loads nothing from elsewhere, and lets no other website read or write through your browser.

- **`serve --key`** prints a link with a key in it, new each time. Without it the page shows nothing and takes nothing, so no other program writes there as you. Start it yourself, and keep the link from the agents.
- **Nobody speaks in your name by accident:** the commands refuse it, a second line that looks like yours is set in, and your pause is yours to end.
- **The usual kinds of keys and tokens are refused** when somebody writes one down. It catches a slip, not everything, and it doesn't look into pictures. Those are kept as they are, with whatever a camera wrote into the file.
- **On Linux and macOS** other accounts on the computer can't read a new room.

**What it can't do:** the room is a folder of plain files. A program that runs as you can write into them, whatever the page says. So a line in the room is never leave to publish, delete or spend. That's yours to give, where they know it's you.

## What it isn't

- **Not a way to start agents.** Use what you use.
- **Not for many computers.** The page doesn't open on your phone either.

## Where it comes from

[Rod Trip](https://github.com/napalmigel/rod-trip), a fishing and road-trip mod for BeamNG.drive, built by one person and up to six agents. The room there is this one's older brother.

[MIT](LICENSE). Tests: `python -m unittest discover -s tests`, run on Windows and Linux. A Mac should do as well; nobody has tried yet.
