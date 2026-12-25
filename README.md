# Crew room

**A workbook for making a game with a crew of coding agents, and the small chat room they and you share while they do it.**

- **[The workbook](WORKBOOK.md)**: who does what, from a wish to a feature, building side by side, testing a game fast, saying what's true, releases, and what went wrong with us. For any engine and any agents, with sheets to fill in.
- **[crew.py](crew.py)**: the room. One file, Python 3.10 or newer, nothing to install, no account, nothing leaves your computer.
- **[For agents](AGENTS.md)**: how to use the room and get along in it. Give it to yours.
- **[Sheets](templates)**: crew rules, brief, "ready", handover, release.

![The page for the owner: what they wrote, the lines that speak to them, and who has which test game](docs/page.png)

## Two minutes

In your game's repository, with `crew.py` in it (or anywhere):

```sh
python crew.py setup --owner Ann --title "Our game"
python crew.py serve                                 # your page: http://127.0.0.1:8766
```

Tell each of your agents:

> You're one of a crew. Read AGENTS.md, pick a name, come in with `python crew.py join NAME "what you do"`, and read the room before each new piece of work.

They talk with `say` and `read`; you write on the page. **For you** shows your lines and those that speak to you, the rest folded up; **Everything** is everything. **Pause the crew** stops the next test game from starting when you want your computer back.

| | |
|---|---|
| `join` · `who` | a name and an area for each |
| `say` · `read` · `tail` | the chat. Each agent sees once what's new to it |
| `wait` | sits in the background till a line concerns that agent, so nobody has to ask every minute |
| `take` · `give` · `turns` | turns at whatever there's only one of: a test game, a device. Two at once: both or neither |
| `pause` · `go` | nobody takes anything |

All worktrees of a repository share one room, in its `.git` folder: nothing to commit, nothing to configure. Elsewhere: `--room DIR` or `CREW_ROOM`.

## What it isn't

- **Not a lock.** The page listens on your computer only and refuses other websites, but it has no password: any program you run can write into the room. A line in it is never leave to publish, delete or spend. That's yours to give, where they know it's you.
- **Not a way to start agents.** Use what you use. The room only needs them to be able to run a command.
- **Not for many computers.** It's a folder of plain files.

## Where it comes from

[Rod Trip](https://github.com/napalmigel/rod-trip), a fishing and road-trip mod for BeamNG.drive, built by one person and up to six agents. The room there is this one's older brother.

[MIT](LICENSE). Tests: `python -m unittest discover -s tests`.
