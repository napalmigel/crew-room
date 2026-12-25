#!/usr/bin/env python3
"""A chat room for a crew of coding agents and the person they work for. One file, Python 3.10 or newer, nothing to install.

    python crew.py setup --owner ANN --title "Our game"     once: what the person is called, and the room
    python crew.py join NAME "what I do" [--sign 🔧]        an agent comes in: its name, its area; its face on the page is drawn from the name, the sign is a small one beside it
    python crew.py say NAME "text"                          a line from NAME (text "-": from standard input); prints what NAME hasn't read yet
    python crew.py say NAME "text" --picture FILE           the same with a picture (more of them: --picture again). Who reads the line is told where it lies
    python crew.py read NAME                                only what NAME hasn't read yet
    python crew.py wait NAME [--lead] [--seconds N]         sits till a line concerns NAME (the owner speaks, NAME is asked), then prints all that's unread
    python crew.py tail [N]                                 the last N lines (20)
    python crew.py who                                      who is here and what they do

    python crew.py take NAME THING[,THING] ["what for"]     your turn at something there's one of: a test game, a device. All of them or none
    python crew.py give NAME THING[,THING]                  done: somebody else's turn
    python crew.py free THING "why"                         its holder is gone (said in the chat)
    python crew.py turns                                    who has what
    python crew.py pause "why" | go                         nobody may take anything till "go" (the owner's own pause ends on the page only)

    python crew.py serve [PORT] [--key]                     the page for the owner: http://127.0.0.1:8766, this computer only; --key: only for who has the link
    python crew.py where                                    the folder the room is in

The room is a folder of plain files. In a git repository it lies in the repository's own .git folder: all worktrees share it, and it's never committed.
Somewhere else: --room DIR, or the environment variable CREW_ROOM.

A line here is news, a wish or a question. It is never leave to publish, push, delete or spend anything: see AGENTS.md."""
import argparse
import base64
import contextlib
import hashlib
import hmac
import http.server
import json
import os
import pathlib
import re
import secrets
import socket
import subprocess
import sys
import time
import unicodedata

PORT = 8766
NAME_MOST, TEXT_MOST, BODY_MOST = 24, 4000, 1_000_000
PICTURE_MOST, PICTURES_MOST = 20_000_000, 8                 # bytes in one, and how many in one line
PICTURE = re.compile(r'[0-9a-f]{24}\.(png|jpg|gif|webp)')    # what they're called here: by what's in them
COLOURS = ['#f0a04b', '#5cb8f0', '#e6d25a', '#f07c6a', '#b79cf2', '#4fd0b5', '#e88bb8', '#a8c86a']
HELD = 3                        # the exit code when it isn't your turn: scripts can stop on it

# what the usual keys look like. (It catches a slip, not somebody who wants to: everything said here is read by every agent, and goes where they send what they read)
SECRETS = {'a private key': r'-----BEGIN [A-Z ]*PRIVATE KEY', 'a GitHub token': r'\b(gh[pousr]_[A-Za-z0-9]{30}|github_pat_\w{30})', 'a GitLab token': r'\bglpat-[\w-]{20}',
           'an API key': r'\b(sk-(?=[\w-]*\d)[\w-]{20}|AIza[\w-]{30}|AKIA[0-9A-Z]{16}\b)', 'a Slack token': r'\bxox[a-z]-[\w-]{10}', 'an npm token': r'\bnpm_[A-Za-z0-9]{30}',
           'an address with a password in it': r'://[^\s/:@]+:[^\s/@]+@', 'a login token': r'\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.'}


class Stop(Exception):
    """Something to tell whoever called, with an exit code."""

    def __init__(self, text, code=1):
        super().__init__(text)
        self.code = code


def default_room():
    if os.environ.get('CREW_ROOM'):
        return pathlib.Path(os.environ['CREW_ROOM'])
    try:
        out = subprocess.run(['git', 'rev-parse', '--git-common-dir'], capture_output=True, text=True, check=True).stdout.strip()
        return pathlib.Path(out).resolve() / 'crew-room'
    except (OSError, subprocess.CalledProcessError):
        return pathlib.Path('.crew-room').resolve()


def clean(name):
    name = ' '.join(str(name).split())
    if not re.fullmatch(r"[^\W_][\w .'-]*", name) or len(name) > NAME_MOST:
        raise Stop(f'a name is letters and digits, {NAME_MOST} at most: {name!r}')
    return name


def plain(text):
    """Text as it may stand in the room: no signs that steer a terminal or turn the writing round, and no secrets."""
    text = re.sub('\r\n|[\r\x85\u2028\u2029]', '\n', str(text))
    text = ''.join(c for c in text if c in '\n\t' or not (unicodedata.category(c) in ('Cc', 'Cs') or '\u202a' <= c <= '\u202e' or '\u2066' <= c <= '\u2069')).strip()
    for what, how in SECRETS.items():
        if re.search(how, text):
            raise Stop(f'not written: that looks like {what}. Everybody here reads the room. Say where it is kept, not what it is')
    return text


def short(text, most):
    return ' '.join(plain(text).split())[:most]


def kind(data):
    """What picture is this? By its first bytes, not by its name. (No SVG: that's a page with scripts)"""
    for ext, begins in (('png', b'\x89PNG\r\n\x1a\n'), ('jpg', b'\xff\xd8\xff'), ('gif', b'GIF8')):
        if data.startswith(begins):
            return ext
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'webp'
    raise Stop('not a picture I know: PNG, JPEG, GIF or WebP')


def same(a, b):
    """Do two names read alike? "ann", "Ann." and "A nn" are Ann."""
    a, b = (''.join(c for c in unicodedata.normalize('NFKC', x).casefold() if c.isalnum()) for x in (a, b))
    return a == b


def clock(t):
    return time.strftime('%H:%M', time.localtime(t))


class Room:
    def __init__(self, folder):
        self.dir = pathlib.Path(folder)
        self.log = self.dir / 'chat.jsonl'
        self.turns_dir = self.dir / 'turns'

    def make(self):
        self.dir.mkdir(mode=0o700 if os.name == 'posix' else 0o777, parents=True, exist_ok=True)       # (other people with an account here don't read it)

    # ---- files that several programs write

    @contextlib.contextmanager
    def lock(self):
        """One writer at a time. (Two programs that append at once can lose a line on Windows.)"""
        self.make()
        path, end = self.dir / 'lock', time.time() + 10
        while True:
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except (FileExistsError, PermissionError):
                with contextlib.suppress(OSError):
                    if time.time() - path.stat().st_mtime > 5:      # (whoever had it was stopped in the middle)
                        path.unlink()
                if time.time() > end:
                    raise Stop(f'the room is locked: {path}')
                time.sleep(0.01)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                path.unlink()

    def write(self, path, data):
        new = path.with_suffix('.new')
        new.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(new, path)

    def read_json(self, path, default):
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return default

    # ---- who is here

    def about(self):
        a = self.read_json(self.dir / 'room.json', {})
        return {'title': a.get('title') or 'Crew room', 'owner': a.get('owner') or 'Owner', 'crew': a.get('crew') or {}, 'paused': a.get('paused')}

    def change(self, fn):
        with self.lock():
            a = self.about()
            fn(a)
            self.write(self.dir / 'room.json', a)

    def not_owner(self, name):
        """The owner speaks on the page only: a line with their name on it that an agent wrote would look like their word."""
        name = clean(name)
        if same(name, self.about()['owner']):
            raise Stop(f'{name} is the owner here, and writes on the page. Take a name of your own.')
        return name

    def join(self, name, does, sign=None):
        name = self.not_owner(name)
        if sign and (len(sign) > 12 or any(c.isalnum() or c.isspace() or c < '\x7f' for c in sign) or plain(sign) != sign):
            raise Stop('a sign is one emoji')

        def put(a):
            was = a['crew'].get(name, {})
            a['crew'][name] = {'does': short(does, 80), 'colour': was.get('colour') or COLOURS[len(a['crew']) % len(COLOURS)], 'sign': was.get('sign', '') if sign is None else sign}
        self.change(put)

    # ---- the chat

    def lines(self):
        out = []
        if self.log.exists():
            for i, s in enumerate(self.log.read_text(encoding='utf-8').split('\n')):     # (splitlines() also cuts at U+2028, which copied text can hold)
                with contextlib.suppress(ValueError):
                    out.append({**json.loads(s), 'n': i + 1})
        return out

    def put(self, name, text, pictures=()):
        text, pictures = plain(text), list(dict.fromkeys(pictures))
        if not text and not pictures:
            raise Stop('nothing to say')
        if len(pictures) > PICTURES_MOST:
            raise Stop(f'{len(pictures)} pictures, {PICTURES_MOST} at most in one line')
        if not all(self.picture(p) for p in pictures):
            raise Stop('that picture is not here')
        if len(text) > TEXT_MOST:
            raise Stop(f'{len(text)} characters, {TEXT_MOST} at most: put it into a file and say where it is')
        with self.lock(), open(self.log, 'a', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps({'t': round(time.time(), 1), 'who': name, 'text': text, **({'pictures': pictures} if pictures else {})}, ensure_ascii=False) + '\n')

    def say(self, name, text, files=()):
        name = self.not_owner(name)
        self.put(name, text, [self.keep_file(f) for f in files])

    def picture(self, name):
        """Where a picture lies, if there is one of that name."""
        path = self.dir / 'pictures' / name if PICTURE.fullmatch(name) else None
        return path if path and path.is_file() else None

    def keep(self, data):
        """A copy of a picture for the room; its name comes from what's in it, so the same one lies here once."""
        if len(data) > PICTURE_MOST:
            raise Stop(f'{len(data) / 1e6:.0f} MB, {PICTURE_MOST // 1_000_000} at most for a picture')
        name = f'{hashlib.sha256(data).hexdigest()[:24]}.{kind(data)}'
        if not self.picture(name):
            self.make()
            path = self.dir / 'pictures' / name
            path.parent.mkdir(exist_ok=True)
            new = path.with_suffix('.' + secrets.token_hex(6))
            new.write_bytes(data)
            os.replace(new, path)
        return name

    def keep_file(self, file):
        try:
            with open(file, 'rb') as f:
                return self.keep(f.read(PICTURE_MOST + 1))
        except OSError as e:
            raise Stop(f'no picture there: {file} ({e.strerror})') from e

    def show(self, e):
        text = e['text'].replace('\n', '\n        ')               # (set in, so that nobody's second line looks like a line of somebody else)
        for p in e.get('pictures', []):
            path = self.picture(p)
            text += f"\n        picture: {path.resolve() if path else 'gone'}"
        return f"[{clock(e['t'])}] {e['who']}: {text}"

    def mark(self, name):
        return self.dir / f'read-{clean(name).replace(" ", "_")}.txt'

    def unread(self, name, keep=False):
        """What this name hasn't read, all of it; keep: and it still counts as unread."""
        mark = self.mark(name)
        at = int(mark.read_text() or 0) if mark.exists() else 0
        every = self.lines()
        if not keep:
            self.make()
            mark.write_text(str(every[-1]['n'] if every else 0))
        return [e for e in every if e['n'] > at and e['who'] != name]

    def concerns(self, e, name, lead=False):
        """Is this a line to stop waiting for?"""
        text = e['text']
        if e['who'] == self.about()['owner']:
            return True
        if re.search(rf'(?im)(^|[.!?;]\s+)(all|everybody|{re.escape(name)})\s*(,[^:\n]{{0,60}})?:', text):       # "Ann: ...", "Bo, Ann: ..." is caught below
            return True
        if re.search(rf'(?i)\b{re.escape(name)}\b', text) and ('?' in text or re.search(rf'(?im)^[^:\n]{{0,60}}\b{re.escape(name)}\b[^:\n]{{0,60}}:', text)):
            return True
        return bool(lead and re.search(r'(?im)(^|[.!?:]\s+)(ready|merge|urgent|blocked|paused)\b', text))

    def wait(self, name, seconds, lead=False):
        """Sits till something concerns name, or the time is up; then everything unread, not only that line: the rest is how one hears of trouble."""
        end = time.time() + seconds
        while time.time() < end:
            if any(self.concerns(e, name, lead) for e in self.unread(name, keep=True)):
                time.sleep(min(2, max(0, end - time.time())))      # (people often write a second line)
                break
            time.sleep(1)
        return self.unread(name)

    # ---- turns

    def turn(self, thing):
        if not re.fullmatch(r'[\w-]{1,40}', thing):
            raise Stop(f'a thing is one word: {thing!r}')
        return self.turns_dir / f'{thing}.json'

    def turns(self):
        return {p.stem: self.read_json(p, {}) for p in sorted(self.turns_dir.glob('*.json'))} if self.turns_dir.exists() else {}

    def take(self, name, things, why=''):
        name, why = self.not_owner(name), short(why, 200)
        with self.lock():
            paused = self.about()['paused']
            if paused:
                raise Stop(f"paused by {paused['by']} at {clock(paused['t'])}: {paused['why']}", HELD)
            have = self.turns()
            for thing in things:
                self.turn(thing)
                h = have.get(thing)
                if h and h.get('by') != name:
                    raise Stop(f"{thing}: {h.get('by')} has it since {clock(h.get('t', 0))}" + (f" ({h['why']})" if h.get('why') else ''), HELD)
            self.turns_dir.mkdir(parents=True, exist_ok=True)
            for thing in things:
                self.write(self.turn(thing), {'by': name, 't': time.time(), 'why': why})

    def give(self, name, things):
        name = clean(name)
        with self.lock():
            have = self.turns()
            for thing in things:
                h = have.get(thing)
                if h and h.get('by') != name:
                    raise Stop(f"{thing} is {h.get('by')}'s, not yours. If they are gone: free {thing} \"why\"", HELD)
            for thing in things:
                with contextlib.suppress(FileNotFoundError):
                    self.turn(thing).unlink()

    def free(self, thing, why, by='crew'):
        why = short(why, 200)
        with self.lock():
            h = self.turns().get(thing)
            if h:
                self.turn(thing).unlink()
        if h:
            self.put(by, f"{thing} was {h.get('by')}'s and is free now: {why}")

    def pause(self, by, why):
        why = short(why, 200)

        def put(a):
            was = a['paused']
            if was and was['by'] == a['owner'] != by:
                raise Stop(f"{a['owner']} paused the crew, and ends it on the page", HELD)
            a['paused'] = {'by': by, 't': time.time(), 'why': why} if why else None
        self.change(put)
        self.put(by, f'All: PAUSE. {why}. Shut what runs, take nothing, no script that waits for a turn.' if why else 'All: the pause is over, go on.')


# ------------------------------------------------------------------------------------------
# the page for the owner

PAGE = r'''<!doctype html><html lang="en"><meta charset="utf-8"><title>Crew room</title><meta name="viewport" content="width=device-width">
<style>
body{margin:0;background:#1b1e21;color:#e8e4da;font:16px/1.5 system-ui,sans-serif;display:flex;flex-direction:column;height:100vh}
header{display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:10px 16px;background:#24282c}
header b{margin-right:auto;font-size:17px}
button{background:#c8702a;color:#fff;border:0;border-radius:6px;padding:0 18px;font:inherit;font-weight:700;cursor:pointer}
header button{padding:7px 14px;background:#343a3f;color:#cfd2d0;font-weight:600}header button.on{background:#c8702a;color:#fff}
#turns{padding:6px 16px;background:#20242a;color:#a9afb2;font-size:14px}#turns:empty{display:none}
#turns.paused{background:#5a2f22;color:#ffe2d2}
#log{flex:1;overflow:auto;padding:14px 16px}
.m{display:grid;grid-template-columns:44px minmax(0,760px);column-gap:12px;margin:0 0 18px}
.face{position:relative;width:44px;height:44px}.face svg{display:block;border-radius:50%;background:color-mix(in srgb,var(--c) 26%,#1b1e21)}
.face .h{fill:var(--c)}.face .s{fill:color-mix(in srgb,var(--c) 62%,#1b1e21)}.face .d{fill:#15181a}.face .w{fill:#fff}.face .l,.face .t{fill:none;stroke:#15181a;stroke-width:2;stroke-linecap:round}.face .t{stroke:var(--c)}
.face span{position:absolute;right:-5px;bottom:-4px;width:20px;height:20px;border-radius:50%;background:#1b1e21;font-size:12px;line-height:20px;text-align:center}
.who{font-weight:800;font-size:17px;color:var(--c)}.who small{font-weight:400;font-size:13px;color:#8d9396;margin-left:8px}
.text{white-space:pre-wrap;overflow-wrap:anywhere}
.text.cut{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:4;overflow:hidden}
.more{background:none;padding:2px 0;color:#9fb6c4;font-weight:600;font-size:14px}
.text i{font-style:normal;font-weight:700;color:var(--n)}
.m.me .body{background:#24302a;border-radius:8px;padding:6px 12px 8px;margin-top:-6px}
.m.you .body{border-left:3px solid #7fe08f;padding-left:12px}
.rest{margin:0 0 18px 56px;background:none;padding:0;color:#8d9396;font-weight:400;font-size:14px;display:block;text-align:left}
.pics{display:flex;flex-wrap:wrap;gap:8px;margin-top:6px}
.pic{height:180px;min-width:80px;max-width:100%;padding:0;border-radius:8px;overflow:hidden;background:#15181a;color:#8d9396;font-weight:400;font-size:14px;cursor:zoom-in}.pic:disabled{height:auto;padding:4px 12px;cursor:default}
.pic img{display:block;height:100%;max-width:100%;object-fit:contain}.pic img:not([src]){visibility:hidden}
#tray{display:flex;flex-wrap:wrap;gap:10px;padding:10px 16px 0;background:#24282c}#tray:empty{display:none}
#tray div{position:relative}#tray img{display:block;height:72px;max-width:160px;object-fit:cover;border-radius:6px}
#tray button{position:absolute;top:-6px;right:-6px;width:24px;height:24px;padding:0;border-radius:50%;background:#1b1e21;line-height:22px}
#big{padding:0;border:0;background:none;max-width:none;max-height:none;cursor:zoom-out}#big::backdrop{background:#000c}#big img{display:block;max-width:96vw;max-height:94vh}
body.drop::after{content:'Drop it here';position:fixed;inset:10px;border:3px dashed #7fe08f;border-radius:12px;background:#15181ae0;display:flex;align-items:center;justify-content:center;font-size:22px;font-weight:700;pointer-events:none}
#bad{padding:8px 16px;background:#5a2f22;color:#ffe2d2}#bad:empty{display:none}
form{display:flex;gap:8px;padding:10px 16px;background:#24282c}
textarea{flex:1;resize:none;height:44px;background:#15181a;color:inherit;border:1px solid #3a4045;border-radius:6px;padding:8px;font:inherit}
</style>
<header><b id="title">Crew room</b><button data-v="you">For you</button><button data-v="all">Everything</button><button id="pause">Pause the crew</button></header>
<div id="turns"></div><div id="log"></div><div id="bad" role="alert"></div><div id="tray"></div><dialog id="big"><img alt=""></dialog>
<form id="f"><textarea id="t" autofocus placeholder="Write to everybody, drop or paste pictures (Enter sends, Shift+Enter: a new line)"></textarea><button>Send</button></form>
<script>
const $=id=>document.getElementById(id),log=$('log'),t=$('t'),open=new Set()
let room={owner:'Owner',crew:{},turns:{},paused:null},n=0,all=[],view=localStorage.crewView||'you',names=null
const el=(k,c,x)=>{const e=document.createElement(k);if(c)e.className=c;if(x!==undefined)e.textContent=x;return e}
const esc=s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')
const colour=w=>w===room.owner?'#7fe08f':(room.crew[w]||{}).colour||'#9aa0a3', does=w=>(room.crew[w]||{}).does||''
// a face for each name, drawn here from the name: the same one every time, nothing to fetch. The owner is the person among the robots
const TOP=['<path class="t" d="M20 12V6"/><circle class="h" cx="20" cy="5.5" r="2.4"/>','<path class="t" d="M14 13l-3-6M26 13l3-6"/><circle class="h" cx="11" cy="7" r="2"/><circle class="h" cx="29" cy="7" r="2"/>',
'<rect class="s" x="3.5" y="17" width="33" height="8" rx="2"/>','<path class="s" d="M14 14a6 7 0 0 1 12 0z"/>','<path class="s" d="M10 14l3-8 5 7zM30 14l-3-8-5 7z"/>'],
HEAD=['<rect class="h" x="8" y="12" width="24" height="21" rx="4"/>','<circle class="h" cx="20" cy="22.5" r="12"/>','<rect class="h" x="6.5" y="13" width="27" height="19" rx="9"/>','<path class="h" d="M12 12h16q2 0 2.3 2l2.7 16q.3 3-3 3H10q-3.3 0-3-3l2.7-16q.3-2 2.3-2z"/>'],
EYES=['<circle class="d" cx="15" cy="20" r="2.6"/><circle class="d" cx="25" cy="20" r="2.6"/>','<rect class="d" x="12" y="17" width="5.5" height="5.5" rx="1"/><rect class="d" x="22.5" y="17" width="5.5" height="5.5" rx="1"/><rect class="w" x="14.5" y="18" width="2" height="2"/><rect class="w" x="25" y="18" width="2" height="2"/>',
'<rect class="d" x="10.5" y="16.5" width="19" height="7" rx="3.5"/><circle class="h" cx="16" cy="20" r="1.7"/><circle class="h" cx="24" cy="20" r="1.7"/>','<circle class="w" cx="20" cy="19.5" r="5"/><circle class="d" cx="20" cy="19.5" r="2.5"/>',
'<circle class="w" cx="14.8" cy="20" r="3.8"/><circle class="w" cx="25.2" cy="20" r="3.8"/><circle class="d" cx="15.5" cy="20.3" r="1.8"/><circle class="d" cx="24.5" cy="20.3" r="1.8"/>','<path class="l" d="M12.5 20.500q2.5-3 5 0M22.5 20.500q2.5-3 5 0"/>'],
MOUTH=['<path class="l" d="M15.5 27q4.5 3.5 9 0"/>','<rect class="d" x="14" y="26" width="12" height="4" rx="1"/><path class="t" style="stroke-width:1" d="M17 26v4M20 26v4M23 26v4"/>','<path class="l" d="M16.5 28h7"/>','<ellipse class="d" cx="20" cy="28" rx="2.8" ry="2.2"/>','<path class="l" d="M16 28.500q4 .5 7.5-2"/>'],
PERSON='<path class="s" d="M5 42c0-16 30-16 30 0z"/><circle class="h" cx="20" cy="18" r="9.5"/><path class="d" d="M10 18C8.5 5 31.5 4 30 18c-1.5-4.5-4-6-7-6.5-4 2.5-10 1.5-13 6.500z"/><circle class="d" cx="16.5" cy="18.5" r="1.4"/><circle class="d" cx="23.5" cy="18.5" r="1.4"/><path class="l" style="stroke-width:1.5" d="M16.5 22.500q3.5 2.5 7 0"/>'
function face(w){const f=el('div','face');let h=2166136261;for(const c of w)h=Math.imul(h^c.codePointAt(0),16777619)>>>0
const one=a=>{const x=a[h%a.length];h=Math.floor(h/a.length);return x};f.setAttribute('aria-hidden','true')
f.innerHTML='<svg viewBox="0 0 40 40">'+(w===room.owner?PERSON:one(TOP)+one(HEAD)+one(EYES)+one(MOUTH))+'</svg>'         // (only what's written above: never a name or a text)
const s=w!==room.owner&&(room.crew[w]||{}).sign;if(s)f.append(el('span','',s));return f}
// the owner's own lines, and those that speak to them
const toYou=e=>new RegExp('(^|[.!?;\\n]\\s*)'+esc(room.owner)+'\\s*[:,]').test(e.text)
function words(box,text){let at=0;for(const m of text.matchAll(names)){box.append(text.slice(at,m.index));const w=el('i','',m[0]);w.style.setProperty('--n',colour(m[0]));box.append(w);at=m.index+m[0].length}box.append(text.slice(at))}
function line(e){const mine=e.who===room.owner,d=el('div','m'+(mine?' me':toYou(e)?' you':''));d.style.setProperty('--c',colour(e.who));d.append(face(e.who))
const b=el('div','body'),h=el('div','who',e.who);h.append(el('small','',[does(e.who),new Date(e.t*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})].filter(Boolean).join(' · ')))
const p=el('div','text');words(p,e.text);b.append(h);if(e.text)b.append(p);d.append(b)
if(e.text.length>330||e.text.split('\n').length>4){const m=el('button','more'),set=()=>{p.classList.toggle('cut',!open.has(e.n));m.textContent=open.has(e.n)?'Less':'Read on'};m.onclick=()=>{open.has(e.n)?open.delete(e.n):open.add(e.n);set()};set();b.append(m)}
if(e.pictures){const box=el('div','pics');box.append(...e.pictures.map(name=>pic(e,name)));b.append(box)}
return d}
// the pictures of the lines: each is fetched once, when it comes into sight, and its element is kept, so nothing flickers when a new line comes
const shown=new Map(),big=$('big'),sight=new IntersectionObserver(es=>{for(const e of es)if(e.isIntersecting)load(e.target)},{root:log,rootMargin:'400px'})
function pic(e,name){const k=e.n+'/'+name;if(!shown.has(k)){const b=el('button','pic'),i=el('img');b.type='button';b.dataset.name=name;i.alt='Picture from '+e.who;b.append(i)
b.onclick=()=>{if(i.src){big.firstChild.src=i.src;big.firstChild.alt=i.alt;big.showModal()}};shown.set(k,b);sight.observe(b)}return shown.get(k)}
async function load(b){sight.unobserve(b);try{const r=await fetch('/picture/'+b.dataset.name,{headers:{'X-Crew':'1','X-Crew-Key':key}})
if(r.ok)b.firstChild.src=URL.createObjectURL(await r.blob());else if(r.status===404){b.textContent='(this picture is gone)';b.disabled=true}else throw 0}catch(e){setTimeout(()=>sight.observe(b),3000)}}
big.onclick=()=>big.close()
// the pictures that wait to be sent
let tray=[]
function drawTray(){$('tray').replaceChildren(...tray.map(p=>{const d=el('div'),i=el('img'),x=el('button','','×');i.src=p.url;i.alt=p.file.name;x.type='button';x.setAttribute('aria-label','Take out '+p.file.name)
x.onclick=()=>{notSent='';tell();drop([p]);t.focus()};d.append(i,x);return d}))}
function drop(ps){for(const p of ps)URL.revokeObjectURL(p.url);tray=tray.filter(p=>!ps.includes(p));drawTray()}
function hold(files){notSent='';for(const f of files){if(!['image/png','image/jpeg','image/gif','image/webp'].includes(f.type))notSent=f.name+" isn't a picture the room knows: PNG, JPEG, GIF or WebP."
else if(f.size>PICTURE_MOST)notSent=f.name+' is too big: '+Math.ceil(f.size/1e6)+' MB, '+PICTURE_MOST/1e6+' at most.'
else if(tray.length>=PICTURES_MOST)notSent='PICTURES_MOST pictures at most in one message.'
else tray.push({file:f,url:URL.createObjectURL(f)})}tell();drawTray();t.focus()}
const files=e=>e.dataTransfer&&e.dataTransfer.types.includes('Files'),over=on=>document.body.classList.toggle('drop',on)
addEventListener('dragover',e=>{if(files(e)){e.preventDefault();e.dataTransfer.dropEffect='copy';over(true)}})
addEventListener('dragleave',e=>{if(!e.relatedTarget)over(false)})
addEventListener('drop',e=>{over(false);if(files(e)){e.preventDefault();hold(e.dataTransfer.files)}})
addEventListener('paste',e=>{const c=e.clipboardData;if(c.files.length&&!c.types.includes('text/plain')){e.preventDefault();hold(c.files)}})       // (a table's cells come as text and as a picture: the text is meant)
function draw(){const down=log.scrollHeight-log.scrollTop-log.clientHeight<120;log.textContent='';let rest=[]
names=new RegExp('(?<![\\w])('+[room.owner,...Object.keys(room.crew)].sort((a,b)=>b.length-a.length).map(esc).join('|')+')(?![\\w])','g')
const flush=()=>{if(!rest.length)return;const r=rest,b=el('button','rest',(r.length===1?'1 message':r.length+' messages')+' among the crew ('+[...new Set(r.map(e=>e.who))].join(', ')+')');b.onclick=()=>b.replaceWith(...r.map(line));log.append(b);rest=[]}
for(const e of all){if(view==='all'||e.who===room.owner||toYou(e)){flush();log.append(line(e))}else rest.push(e)}flush()
document.querySelectorAll('header [data-v]').forEach(b=>b.classList.toggle('on',b.dataset.v===view));if(down)log.scrollTop=log.scrollHeight}
function head(){$('title').textContent=document.title=room.title;const T=$('turns');T.className=room.paused?'paused':''
T.textContent=room.paused?'Paused: '+room.paused.why:Object.entries(room.turns).map(([k,v])=>k+': '+v.by+(v.why?' ('+v.why+')':'')).join('   ·   ')
$('pause').textContent=room.paused?'Go on':'Pause the crew'}
// what went wrong: with what the owner sent, till they try again; with the room itself, till it answers
let notSent='',gone='';const tell=()=>{const x=notSent||gone;if($('bad').textContent!==x)$('bad').textContent=x}
const GONE="The room doesn't answer. Is \"crew.py serve\" still running?"
// the key comes behind the # of the link: that part never leaves the browser by itself
let key='';const kept=k=>{try{if(k)localStorage.crewKey=k;return localStorage.crewKey||''}catch(e){return k||''}}
const takeKey=()=>{key=kept(location.hash.slice(1));if(location.hash)history.replaceState(null,'','/')};takeKey();addEventListener('hashchange',()=>{takeKey();pull()})
async function ask(to,opt={}){let r;try{r=await fetch(to,{...opt,headers:{...opt.headers,'X-Crew-Key':key}})}catch(e){throw Error(GONE)}if(!r.ok)throw Error((await r.json().catch(()=>({}))).error||GONE);return r.json()}
async function post(to,data){let r=null;try{r=await ask(to,{method:'POST',headers:{'X-Crew':'1'},body:data instanceof Blob?data:JSON.stringify(data)});notSent=''}catch(e){notSent='Not sent: '+e.message}tell();return r}
async function pull(){try{const was=JSON.stringify([room.owner,room.crew]);room=await ask('/room');head()
const r=(await ask('/lines?after='+n)).filter(e=>e.n>n);if(r.length){all.push(...r);n=r[r.length-1].n}       // (two pulls at once bring the same lines)
if(r.length||was!==JSON.stringify([room.owner,room.crew]))draw();gone=''}catch(e){gone=e.message}tell()}
async function send(){const text=t.value.trim(),mine=[...tray];if(!text&&!mine.length||t.readOnly)return;t.readOnly=true;let ok=true;const pictures=[]
for(const p of mine){const r=ok&&await post('/picture',p.file);if(r)pictures.push(r.name);else ok=false}
ok=ok&&await post('/say',{text,pictures});t.readOnly=false
if(ok){t.value='';drop(mine);await pull();log.scrollTop=log.scrollHeight}}
document.querySelectorAll('header [data-v]').forEach(b=>b.onclick=()=>{view=localStorage.crewView=b.dataset.v;draw();log.scrollTop=log.scrollHeight})
$('pause').onclick=async()=>{await post('/pause',{on:!room.paused});await pull()}
$('f').onsubmit=e=>{e.preventDefault();send()};t.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();send()}}
pull().then(()=>{log.scrollTop=log.scrollHeight});setInterval(pull,1500)
</script>'''.replace('PICTURES_MOST', str(PICTURES_MOST)).replace('PICTURE_MOST', str(PICTURE_MOST))


def only_ours():
    """What the browser may run on the page: this script. Nothing from elsewhere is loaded, nothing is sent elsewhere."""
    script = PAGE.partition('<script>')[2].partition('</script>')[0]
    mark = base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode()
    return f"default-src 'none'; script-src 'sha256-{mark}'; style-src 'unsafe-inline'; img-src blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


def handler(room, key=''):
    policy = only_ours()

    class Page(http.server.BaseHTTPRequestHandler):
        timeout = 30                                   # (seconds: nobody keeps a line open for nothing)

        def answer(self, code, body, kind='application/json'):
            data = body if isinstance(body, bytes) else body.encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', kind if data is body else kind + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', policy)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def ours(self):                                # (no other web page reads or writes here through the browser)
            return self.headers.get('Host', '').rsplit(':', 1)[0] in ('127.0.0.1', 'localhost')

        def known(self):                               # (with --key: only who has the link)
            return not key or hmac.compare_digest(self.headers.get('X-Crew-Key', '').encode('utf-8'), key.encode('utf-8'))

        def no_key(self):
            self.answer(401, json.dumps({'error': 'This page needs its key: open the whole link that "crew.py serve --key" printed.'}))

        def do_GET(self):
            if not self.ours():
                return self.answer(403, '{}')
            path, _, query = self.path.partition('?')
            if path != '/' and not self.known():
                return self.no_key()
            if path == '/lines':
                at = query.partition('after=')[2]
                return self.answer(200, json.dumps([e for e in room.lines() if e['n'] > int(at if at.isdigit() else 0)], ensure_ascii=False))
            if path == '/room':
                return self.answer(200, json.dumps({**room.about(), 'turns': room.turns()}, ensure_ascii=False))
            if path == '/':
                return self.answer(200, PAGE, 'text/html')
            if path.startswith('/picture/') and self.headers.get('X-Crew') == '1':      # (the header: no other website shows it as a picture of its own)
                file = room.picture(path[9:])
                if file:
                    return self.answer(200, file.read_bytes(), 'image/' + {'jpg': 'jpeg'}.get(file.suffix[1:], file.suffix[1:]))
            self.answer(404, '{}')

        def do_POST(self):
            if not self.ours() or self.headers.get('X-Crew') != '1':       # (a header of our own: a browser asks first, and gets no answer)
                return self.answer(403, '{}')
            if not self.known():
                return self.no_key()
            try:
                size = int(self.headers.get('Content-Length', 0))
                if not 0 < size <= (PICTURE_MOST if self.path == '/picture' else BODY_MOST):
                    raise Stop('nothing in it, or far too much')
                body = self.rfile.read(size)
                if len(body) < size:
                    raise Stop('it broke off in the middle')
                if self.path == '/picture':
                    return self.answer(200, json.dumps({'name': room.keep(body)}))
                data = json.loads(body)
                owner = room.about()['owner']
                if self.path == '/say':
                    room.put(owner, str(data['text']), data.get('pictures', []))
                elif self.path == '/pause':
                    room.pause(owner, f'{owner} needs the computer' if data['on'] else '')
                else:
                    return self.answer(404, '{}')
            except (ValueError, KeyError, TypeError, Stop) as e:
                return self.answer(400, json.dumps({'error': str(e)}))
            self.answer(200, '{}')

        def log_message(self, *a):
            pass
    return Page


class Server(http.server.ThreadingHTTPServer):
    allow_reuse_address = os.name != 'nt'               # (on Windows that lets a second program sit on the same port, and nobody knows who answers)

    def server_bind(self):
        if os.name == 'nt':
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def server(room, port=PORT, key=''):
    return Server(('127.0.0.1', port), handler(room, key))


# ------------------------------------------------------------------------------------------

def main(argv=None):
    for s in (sys.stdin, sys.stdout, sys.stderr):               # (Windows has another idea of letters)
        with contextlib.suppress(AttributeError, ValueError):
            s.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--room')
    sub = ap.add_subparsers(dest='do', required=True, metavar='COMMAND')

    def add(name, *args, kind=str, **flags):
        p = sub.add_parser(name)
        for a in args:
            p.add_argument(a.rstrip('?'), type=kind, **({'nargs': '?', 'default': kind()} if a.endswith('?') else {}))
        for f, kw in flags.items():
            p.add_argument('--' + f, **kw)
    add('setup', owner={}, title={})
    add('join', 'name', 'does', sign={'help': 'one emoji'})
    add('say', 'name', 'text', picture={'action': 'append', 'default': [], 'metavar': 'FILE'})
    add('read', 'name')
    add('wait', 'name', lead={'action': 'store_true'}, seconds={'type': float, 'default': 3600})
    add('tail', 'count?', kind=int)
    add('who')
    add('take', 'name', 'things', 'why?')
    add('give', 'name', 'things')
    add('free', 'thing', 'why')
    add('turns')
    add('pause', 'why', by={'default': 'crew'})
    add('go', by={'default': 'crew'})
    add('serve', 'port?', kind=int, key={'action': 'store_true'})
    add('where')
    a = ap.parse_args(argv)
    room = Room(a.room or default_room())

    def told(list_):
        paused = room.about()['paused']
        if paused:
            print(f"PAUSED by {paused['by']} at {clock(paused['t'])}: {paused['why']}. Take nothing, start nothing.")
        print('\n'.join(map(room.show, list_)) or '(nothing new)')

    things = [x.strip() for x in getattr(a, 'things', '').split(',') if x.strip()]
    try:
        if a.do in ('take', 'give') and not things:
            raise Stop('which thing? A word, or several with commas: game-a,game-b')
        if a.do == 'setup':
            owner = clean(a.owner) if a.owner else None

            def put(r):
                r['owner'], r['title'] = owner or r['owner'], short(a.title or r['title'], 60)
            room.change(put)
            print(f"{room.about()['title']}, {room.about()['owner']}'s: {room.dir}")
        elif a.do == 'join':
            room.join(a.name, a.does, a.sign)
            told(room.unread(a.name))
        elif a.do == 'say':
            room.say(a.name, sys.stdin.read() if a.text == '-' else a.text, a.picture)
            told(room.unread(a.name))
        elif a.do == 'read':
            told(room.unread(room.not_owner(a.name)))
        elif a.do == 'wait':
            told(room.wait(room.not_owner(a.name), a.seconds, a.lead))
        elif a.do == 'tail':
            told(room.lines()[-(a.count or 20):])
        elif a.do == 'who':
            r = room.about()
            print(f"{r['owner']}: the owner")
            for k, v in r['crew'].items():
                print(f"{k}: {v.get('does', '')}")
        elif a.do == 'take':
            room.take(a.name, things, a.why)
            print(f"yours: {', '.join(things)}. Give it back when you go back to writing.")
        elif a.do == 'give':
            room.give(a.name, things)
            print(f"free: {', '.join(things)}")
        elif a.do == 'free':
            room.free(a.thing, a.why)
        elif a.do == 'turns':
            r = room.about()['paused']
            if r:
                print(f"PAUSED by {r['by']} at {clock(r['t'])}: {r['why']}")
            for k, v in room.turns().items():
                print(f"{k}: {v.get('by')} since {clock(v.get('t', 0))}" + (f" ({v['why']})" if v.get('why') else ''))
        elif a.do in ('pause', 'go'):
            room.pause(room.not_owner(a.by), a.why if a.do == 'pause' else '')
        elif a.do == 'serve':
            port = a.port or PORT
            try:
                key = secrets.token_urlsafe(18) if a.key else ''
                page = server(room, port, key)
            except OSError as e:
                raise Stop(f'no page on port {port} ({e.strerror}). If another room has it: serve {port + 1}') from e
            print(f'http://127.0.0.1:{port}' + (f'/#{key}\nOpen it, and show the link to nobody, agents too: who has it writes as you. A new one each time.' if key else ''))
            print('(this computer only; Ctrl+C ends it)', flush=True)
            with contextlib.suppress(KeyboardInterrupt):
                page.serve_forever()
        elif a.do == 'where':
            print(room.dir)
    except Stop as e:
        print(e, file=sys.stderr)
        return e.code
    return 0


if __name__ == '__main__':
    sys.exit(main())
