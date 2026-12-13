"""PEMPLEX FC auto bot (runs on GitHub Actions every 5 minutes, or locally).
Each run:
 1. keeps a live ROSTER card in #announcements (S / A / B tier + staff), edited in place when anything changes
 2. signings (first tier role) -> #signings, tier moves -> #team-chat, welcome ping in the new tier chat
 3. Monday 12:00 UK: availability poll in #team-chat + staff digest in #recruitment-management
 4. recruitment challenge end: closing post in #announcements
Memory is kept in a hidden Discord channel (#bot-memory in the ARCHIVE category), so nothing about members is stored here.
Needs env BOT_TOKEN (GitHub secret) and GUILD_ID. Locally it falls back to ../token.txt.
python bot.py --dry   shows what it would do and changes nothing."""
import base64
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import string
import sys
import time
import urllib.error
import urllib.request
import zlib

DRY = "--dry" in sys.argv
API = "https://discord.com/api/v10"
HERE = pathlib.Path(__file__).parent
TOKEN = "".join((os.environ.get("BOT_TOKEN") or "").split()).strip('"\'')
if TOKEN.lower().startswith("bot"):
    TOKEN = TOKEN[3:]
if not TOKEN:
    tf = HERE.parent / "token.txt"
    if not tf.exists():
        raise SystemExit("ERROR: BOT_TOKEN secret is missing or empty. Add it under Settings > Secrets and variables > Actions > Secrets, named exactly BOT_TOKEN.")
    TOKEN = tf.read_text(encoding="utf-8-sig").strip()
GUILD = "".join((os.environ.get("GUILD_ID") or "1579495765561184346").split())
print(f"token length {len(TOKEN)}, parts {TOKEN.count('.') + 1}, guild {GUILD}", flush=True)
G = f"/guilds/{GUILD}"
DIVISION = 1
GREEN = 0x00FF35
FOOT = "-# <:pemplex:1579514983627362334> **PEMPLEX FC**  •  EARN YOUR PLACE."
TIERS = [("S Tier", "🟥", "s-tier-chat"), ("A Tier", "🟦", "a-tier-chat"), ("B Tier", "🟪", "b-tier-chat")]
STAFF = ["Owner", "Co-Owner", "Club Manager", "Head Coach", "Coach", "Recruitment Manager", "Signer"]
CHALLENGE_END = 1797181200
MEMORY_NAME = "bot-memory"
try:
    from zoneinfo import ZoneInfo
    UK = ZoneInfo("Europe/London")
except Exception:
    UK = dt.timezone.utc


def api(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    for _ in range(8):
        req = urllib.request.Request(API + path, data=data, method=method, headers={
            "Authorization": "Bot " + TOKEN, "Content-Type": "application/json",
            "User-Agent": "DiscordBot (https://discord.com, 1.0)", "X-Audit-Log-Reason": "Pemplex FC auto bot"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")
            if e.code == 429:
                time.sleep(float(json.loads(text).get("retry_after", 2)) + 0.3)
                continue
            if e.code == 401:
                raise SystemExit("ERROR: Discord says the token is wrong (401). Re-paste BOT_TOKEN: only the token text, no spaces or quotes.")
            raise RuntimeError(f"{method} {path} failed {e.code}: {text[:300]}")
    raise RuntimeError(f"{method} {path}: rate limited too often")


def base(n):
    return re.sub(r"^[^A-Za-z0-9]+", "", n.split("┃")[-1]).strip()


def log(msg):
    print(f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC {msg}", flush=True)


def post(cid, payload):
    if DRY:
        log(f"[dry] post in {cid}: {json.dumps(payload, ensure_ascii=False)[:160]}")
        return {"id": "dry"}
    return api("POST", f"/channels/{cid}/messages", payload)


def card(*blocks):
    comps = []
    for i, b in enumerate(blocks):
        if i:
            comps.append({"type": 14, "divider": True, "spacing": 1})
        comps.append({"type": 10, "content": b})
    comps.append({"type": 10, "content": FOOT})
    return {"flags": 1 << 15, "components": [{"type": 17, "accent_color": GREEN, "components": comps}],
            "allowed_mentions": {"parse": []}}


# ---------- server data ----------
roles = {r["name"]: r["id"] for r in api("GET", f"{G}/roles")}
all_ch = api("GET", f"{G}/channels")
chans = {base(c["name"]): c["id"] for c in all_ch if c["type"] != 4}

# ---------- memory (hidden Discord channel) ----------
mem_cid = chans.get(MEMORY_NAME)
if not mem_cid and not DRY:
    arch = next((c for c in all_ch if c["type"] == 4 and "ARCHIVE" in c["name"]), None)
    mem_cid = api("POST", f"{G}/channels", {
        "name": "🤖┃" + MEMORY_NAME, "type": 0, "parent_id": arch["id"] if arch else None,
        "topic": "Auto bot memory. Do not delete or post here.",
        "permission_overwrites": [{"id": GUILD, "type": 0, "allow": "0", "deny": str(1 << 10)}]})["id"]
    log("memory channel created")
me = api("GET", "/users/@me")["id"]
mem_msg, state = None, {}
if mem_cid:
    for m in api("GET", f"/channels/{mem_cid}/messages?limit=10"):
        if m["author"]["id"] == me and m["content"].startswith("state:"):
            mem_msg = m["id"]
            state = json.loads(zlib.decompress(base64.b64decode(m["content"][6:])))
            break
if not mem_msg:
    local = HERE.parent / "autobot_state.json"
    if local.exists():
        state = json.loads(local.read_text())
        state["roster_sig"] = hashlib.sha1(state.get("roster_sig", "").encode()).hexdigest()
        log("memory imported from autobot_state.json")
start_state = json.dumps(state, sort_keys=True)

members = {}
for q in string.ascii_lowercase + string.digits + "_.":
    for m in api("GET", f"{G}/members/search?query={q}&limit=1000"):
        members[m["user"]["id"]] = m
if len(members) < 10:
    raise SystemExit("member search returned too few members, stopping")
for uid in state.get("tier_of", {}):
    if uid not in members:
        try:
            members[uid] = api("GET", f"{G}/members/{uid}")
        except RuntimeError:
            pass


def name(m):
    return m.get("nick") or m["user"].get("global_name") or m["user"]["username"]


def tier_of(m):
    for t, _, _ in TIERS:
        if roles[t] in m["roles"]:
            return t
    return None


now = int(time.time())
tier_now = {uid: tier_of(m) for uid, m in members.items() if tier_of(m)}

# ---------- 1. live roster card ----------
blocks = [f"## ⚽  PEMPLEX FC ROSTER\n**Division {DIVISION}**  •  target **#1 in Division 1**  •  **{len(tier_now)}** players"]
for t, icon, _ in TIERS:
    ids = sorted([u for u, x in tier_now.items() if x == t], key=lambda u: name(members[u]).lower())
    body = "\n".join(f"> <@{u}>" for u in ids) or "> -# no players yet"
    blocks.append(f"### {icon} {t}  ({len(ids)})\n{body}")
staff_lines = []
for s in STAFF:
    ids = sorted(u for u, m in members.items() if s in roles and roles[s] in m["roles"] and not m["user"].get("bot"))
    if ids:
        staff_lines.append(f"> **{s}:** " + ", ".join(f"<@{u}>" for u in ids))
if staff_lines:
    blocks.append("### 🧠 Staff\n" + "\n".join(staff_lines))
trial_n = sum(1 for m in members.values() if roles["Trialist"] in m["roles"] and not tier_of(m))
blocks.append(f"🎯 **{trial_n}** trialists waiting for their chance. Apply in <#{chans['apply-for-tryouts']}>.")
roster_payload = card(*blocks)
sig = hashlib.sha1(json.dumps(roster_payload, sort_keys=True).encode()).hexdigest()
if sig != state.get("roster_sig"):
    rid = state.get("roster_msg")
    roster_payload["components"][0]["components"].insert(-1, {"type": 10, "content": f"-# Updates automatically  •  last change <t:{now}:R>"})
    if rid and not DRY:
        try:
            api("PATCH", f"/channels/{chans['announcements']}/messages/{rid}", roster_payload)
            log("roster card updated")
        except RuntimeError:
            rid = None
    if not rid:
        m = post(chans["announcements"], roster_payload)
        if not DRY:
            api("PUT", f"/channels/{chans['announcements']}/pins/{m['id']}")
            state["roster_msg"] = m["id"]
        log("roster card posted")
    state["roster_sig"] = sig

# ---------- 2. signings and tier moves ----------
order = [t for t, _, _ in TIERS]
old = state.get("tier_of")
# the Cloudflare Worker posts signings instantly; skip anyone it already posted
already = ""
if chans.get("signings"):
    try:
        already = json.dumps(api("GET", f"/channels/{chans['signings']}/messages?limit=100"))
    except Exception:
        already = ""
if old is not None:
    for uid in set(old) | set(tier_now):
        a, b = old.get(uid), tier_now.get(uid)
        if a == b:
            continue
        who = f"<@{uid}>"
        if a is None and who in already:
            log(f"signing {uid} already posted by the Worker")
            continue
        if a is None:
            post(chans.get("signings", chans["announcements"]), card(f"## ✍️  NEW SIGNING\n{who} has signed for **Pemplex FC** and joins **{b}**.\nWelcome to the club. Earn your place."))
            log(f"signing {uid} -> {b}")
        elif b is None:
            post(chans["team-chat"], card(f"### 👋 Roster change\n{who} is no longer on the roster (was **{a}**)."))
            log(f"left roster {uid} ({a})")
        else:
            up = order.index(b) < order.index(a)
            post(chans["team-chat"], card(f"### {'🔼 Promotion' if up else '🔽 Tier change'}\n{who} moves from **{a}** to **{b}**."))
            log(f"move {uid} {a} -> {b}")
        if b:
            chat = dict((t, c) for t, _, c in TIERS)[b]
            post(chans[chat], {"content": f"Welcome to **{b}**, {who}. 👊", "allowed_mentions": {"users": [uid]}})
state["tier_of"] = tier_now

# ---------- 3. Monday: availability poll + staff digest ----------
uk = dt.datetime.now(UK)
week = uk.strftime("%G-W%V")
if uk.weekday() == 0 and uk.hour >= 12 and state.get("poll_week") != week:
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    tr = [roles[t] for t in order]
    post(chans["team-chat"], {
        "content": " ".join(f"<@&{r}>" for r in tr) + " weekly check-in: tick every day you can play club matches this week.",
        "allowed_mentions": {"roles": tr},
        "poll": {"question": {"text": "📅 Which days can you play this week?"},
                 "answers": [{"poll_media": {"text": d}} for d in days],
                 "duration": 144, "allow_multiselect": True}})
    counts = {t: sum(1 for x in tier_now.values() if x == t) for t in order}
    trial = sorted((name(m) for m in members.values() if roles["Trialist"] in m["roles"] and not tier_of(m)), key=str.lower)
    post(chans["recruitment-management"], card(
        f"## 🗂️  WEEKLY STAFF DIGEST\nWeek {uk:%V}  •  {uk:%d %b %Y}",
        "### ⚽ Roster\n" + "\n".join(f"> **{t}:** {counts[t]}" for t in order) + f"\n> **Total:** {len(tier_now)}",
        f"### 🎯 Trialists without a tier ({len(trial)})\n> " + (", ".join(trial) or "none"),
        "Run tryouts, then give the right tier role. The roster card and signing posts update by themselves."))
    state["poll_week"] = week
    log(f"weekly poll + digest {week}")

# ---------- 4. recruitment challenge closing ----------
if now >= CHALLENGE_END and not state.get("challenge_closed"):
    post(chans["announcements"], card(
        f"## 🏁  RECRUITMENT CHALLENGE CLOSED\nThe challenge ended <t:{CHALLENGE_END}:F>. No more points can be earned.\n"
        "Thanks to everyone who brought players in. The winner of **1,000 Robux** and **VIP access** will be announced here soon."))
    state["challenge_closed"] = True
    log("challenge closed post")

# ---------- save memory ----------
if not DRY and (json.dumps(state, sort_keys=True) != start_state or not mem_msg):
    blob = "state:" + base64.b64encode(zlib.compress(json.dumps(state, separators=(",", ":")).encode(), 9)).decode()
    if len(blob) > 2000:
        raise SystemExit("memory too big for one message")
    if mem_msg:
        api("PATCH", f"/channels/{mem_cid}/messages/{mem_msg}", {"content": blob})
    else:
        api("POST", f"/channels/{mem_cid}/messages", {"content": blob})
log(f"ok  members={len(members)} roster={len(tier_now)}")
