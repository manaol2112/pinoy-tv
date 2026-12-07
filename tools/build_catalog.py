#!/usr/bin/env python3
"""Build / clean the AI Drama catalogs from Dailymotion's public Data API.

  python3 tools/build_catalog.py

1. Adds the channels in NEW_CHANNELS: English, longer than MIN_MINUTES, and only titles not already in a catalog.
2. Prunes every catalog file of videos Dailymotion no longer serves (deleted or private) and of AI BL titles.

Each catalog row is [id, title, duration_s, created_unix, thumb_without_https]. The app re-checks availability
(including country blocks) on each device, so this pruning just keeps the files lean.
"""
import json, os, re, sys, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://api.dailymotion.com"
MIN_MINUTES = 45
NEW_CHANNELS = [  # (Dailymotion username, catalog file)
    ("ReelShort-AI-Dramas", "reelshort-ai.json"),
    ("ReelShort-Romance-Shows", "reelshort-romance.json"),
    ("HeavenlyInspire", "heavenlyinspire.json"),
]
EXISTING = ["jasmine.json", "frogdrama.json", "anise.json"]


def get(path, **params):
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "pinoy-tv-catalog"}), timeout=30) as r:
                return json.load(r)
        except Exception as e:
            if attempt == 3: raise
            time.sleep(2 * (attempt + 1))


# ---- titles: English check and a normalized key so re-uploads of the same drama count as one ----
TAGS = re.compile(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】|#\S+")
FILLER = re.compile(r"\b(full (movie|series|episodes?|drama|version)|complete( series| drama)?|no cut|free to watch|"
                    r"dailymotion( ai)? animation( video)?( ai)?|ai animation|new movie \d{4}|english sub(titles?)?|"
                    r"englishsub|short drama|drama|movie|hd)\b", re.I)


def title_key(t):
    t = TAGS.sub(" ", t)
    t = re.split(r"\s[|•–—-]\s|\s*\|\s*", t)[0]           # main title, before " | subtitle" / " - blurb"
    t = FILLER.sub(" ", t.lower().replace("’", "'"))
    return re.sub(r"[^a-z0-9]+", "", t)


def looks_english(t):
    letters = [c for c in t if c.isalpha()]
    if not letters: return False
    latin = sum(1 for c in letters if c.isascii())
    return latin / len(letters) > 0.9


BL = re.compile(r"\b(ai )?bl\b|boys ?love|#mlm|♂️♥️♂️", re.I)   # AI BL romance isn't wanted in any catalog
PARTIAL = re.compile(r"\b(episode|ep|part|pt)\.?\s*\d+\b(?!\s*-\s*\d)", re.I)   # "Episode 3" etc., but not "EP 1-80"


def is_partial(t):
    return bool(PARTIAL.search(t)) and not re.search(r"\ball\b|\bfull\b|\bcomplete\b|\d+\s*-\s*\d+", t, re.I)


# ---- fetch a channel (the API stops at ~1000 results per query, so walk back in time windows) ----
FIELDS = "id,title,duration,created_time,language,thumbnail_360_url,private,password_protected"


def channel_videos(user):
    out, seen, before = [], set(), None
    while True:
        got_new = False
        for page in range(1, 11):
            params = dict(fields=FIELDS, limit=100, page=page, sort="recent", longer_than=MIN_MINUTES)
            if before: params["created_before"] = before
            j = get(f"/user/{user}/videos", **params)
            for v in j.get("list", []):
                if v["id"] not in seen:
                    seen.add(v["id"]); out.append(v); got_new = True
            if not j.get("has_more"): return out
        if not got_new: return out
        before = min(v["created_time"] for v in out)


def available(ids):
    """ids Dailymotion still serves publicly (deleted / private ones aren't returned)."""
    ok = set()
    for i in range(0, len(ids), 100):
        batch = ids[i:i + 100]
        j = get("/videos", ids=",".join(batch), limit=100, fields="id,private,password_protected")
        ok |= {v["id"] for v in j.get("list", []) if not v.get("private") and not v.get("password_protected")}
    return ok


def load(f):
    p = os.path.join(ROOT, f)
    return json.load(open(p)) if os.path.exists(p) else []


def save(f, rows):
    with open(os.path.join(ROOT, f), "w") as fh:
        json.dump(rows, fh, ensure_ascii=False, separators=(",", ":"))


def main():
    keys = {}  # title key -> catalog it's already in
    for f in EXISTING:
        for r in load(f): keys.setdefault(title_key(r[1]), f)

    for user, f in NEW_CHANNELS:
        vids = channel_videos(user)
        rows, skipped = [], {"not English": 0, "too short": 0, "episode/part": 0, "AI BL": 0, "duplicate": 0, "private": 0}
        for v in sorted(vids, key=lambda v: -v["created_time"]):
            t = v["title"].strip()
            if v.get("private") or v.get("password_protected"): skipped["private"] += 1; continue
            if v.get("language") != "en" or not looks_english(t): skipped["not English"] += 1; continue
            if v["duration"] <= MIN_MINUTES * 60: skipped["too short"] += 1; continue
            if is_partial(t): skipped["episode/part"] += 1; continue
            if BL.search(t): skipped["AI BL"] += 1; continue
            k = title_key(t)
            if not k or k in keys: skipped["duplicate"] += 1; continue
            keys[k] = f
            rows.append([v["id"], t, v["duration"], v["created_time"], re.sub(r"^https?://", "", v["thumbnail_360_url"])])
        save(f, rows)
        print(f"{user}: {len(vids)} videos over {MIN_MINUTES} min fetched -> {len(rows)} added to {f}; skipped {skipped}")

    for f in EXISTING + [f for _, f in NEW_CHANNELS]:
        rows = load(f)
        ok = available([r[0] for r in rows])
        kept = [r for r in rows if r[0] in ok and not BL.search(r[1])]
        save(f, kept)
        print(f"{f}: {len(rows)} -> {len(kept)} (removed {len(rows) - len(kept)}: no longer available or AI BL)")


if __name__ == "__main__":
    sys.exit(main())
