#!/usr/bin/env python3
"""
Deterministic YouTube playlist sync — make the LIVE playlist match
bushwacker_playlist.txt (the source of truth). Adds any videos that are in the
file but missing from the playlist, each right after its file predecessor, and
(with REORDER=1) moves videos whose live order differs from the file's.

The order is the order of LINES in the file; the [YEAR] keys are not read here.

NO LLM. Stdlib only (no pip install needed in CI). Safe by default: dry-run
unless APPLY=1. Never auto-removes anything — it only reports extras/dupes.
Without REORDER=1 an order mismatch is reported but left alone: the unattended
nightly runs that way, so a bad classification can't reshuffle the playlist.

Env:
  YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN   (required)
  PLAYLIST_ID    default PLVw98VIsFGF8
  APPLY=1        actually write (default: dry-run, read-only)
  REORDER=1      also move existing videos into file order (default: only report)

Local dry-run:
  YT_CLIENT_ID=... YT_CLIENT_SECRET=... YT_REFRESH_TOKEN=... \
    python3 scripts/yt_playlist_sync.py
"""
import bisect
import os
import re
import sys
import json
import urllib.request
import urllib.parse
import urllib.error

PLAYLIST_ID = os.environ.get("PLAYLIST_ID", "PLVw98VIsFGF8")
APPLY = os.environ.get("APPLY") == "1"
REORDER = os.environ.get("REORDER") == "1"
PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAYLIST_FILE = os.path.join(PROJ, "bushwacker_playlist.txt")


def die(msg):
    sys.exit(f"error: {msg}")


def get_access_token():
    for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
        if not os.environ.get(k):
            die(f"missing env var {k}")
    body = urllib.parse.urlencode({
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }).encode()
    try:
        with urllib.request.urlopen(
            "https://oauth2.googleapis.com/token", data=body, timeout=30
        ) as r:
            return json.load(r)["access_token"]
    except urllib.error.HTTPError as e:
        die(f"token refresh failed: {e.code} {e.read().decode()[:300]}")


def api(token, path, params=None, method="GET", body=None):
    url = f"https://www.googleapis.com/youtube/v3/{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"Authorization": f"Bearer {token}"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        die(f"{method} {path} -> {e.code} {e.read().decode()[:400]}")


def desired_order():
    """Video IDs in file (chronological) order — the source of truth."""
    ids = []
    with open(PLAYLIST_FILE, encoding="utf-8") as f:
        for line in f:
            m = re.search(r"watch\?v=([A-Za-z0-9_-]{11})", line)
            if m:
                ids.append(m.group(1))
    if not ids:
        die("parsed 0 video ids from the playlist file")
    if len(set(ids)) != len(ids):
        die("playlist file contains duplicate video ids")
    return ids


def live_items(token):
    """(videoId, playlistItemId) in current playlist order; paginates past 100."""
    items = []
    params = {"part": "snippet", "playlistId": PLAYLIST_ID, "maxResults": 50}
    while True:
        j = api(token, "playlistItems", params)
        for it in j.get("items", []):
            rid = it["snippet"]["resourceId"]
            if rid.get("kind") == "youtube#video":
                items.append((rid["videoId"], it["id"]))
        tok = j.get("nextPageToken")
        if not tok:
            break
        params["pageToken"] = tok
    return items


def longest_in_order(ids, rank):
    """Longest subsequence of `ids` already in `rank` order (patience sorting).
    Everything outside it is the smallest set of videos that has to move."""
    tails, prev = [], {}            # tails[k] = last id of the best run of length k+1
    for v in ids:
        k = bisect.bisect_left([rank[t] for t in tails], rank[v])
        prev[v] = tails[k - 1] if k else None
        tails[k:k + 1] = [v]
    keep, v = set(), tails[-1] if tails else None
    while v is not None:
        keep.add(v)
        v = prev[v]
    return keep


def plan(live_ids, desired, reorder):
    """[(op, video_id, position), ...] turning live_ids into the file's order.

    op is "insert" or "move"; position is the index the video ends up at when the
    ops run in sequence. Entries that aren't in the file, and second copies of a
    video, are never touched and may sit anywhere.
    """
    rank = {v: i for i, v in enumerate(desired)}
    order, seen = [], set()         # simulated playlist; None = an entry we leave alone
    for v in live_ids:
        ours = v in rank and v not in seen
        order.append(v if ours else None)
        seen.add(v)
    present = [v for v in order if v is not None]
    fixed = longest_in_order(present, rank) if reorder else set(present)

    ops, pred = [], None
    for v in desired:
        if v not in fixed:
            op = "insert"
            if v in order:
                op = "move"
                order.remove(v)
            pos = order.index(pred) + 1 if pred is not None else 0
            order.insert(pos, v)
            ops.append((op, v, pos))
        pred = v
    return ops


def main():
    token = get_access_token()
    print("OK  access token refreshed")

    desired = desired_order()
    live = live_items(token)
    live_ids = [v for v, _ in live]
    item_id = {}
    for v, iid in live:
        item_id.setdefault(v, iid)  # first copy, the one plan() orders

    extra = sorted({v for v in live_ids if v not in set(desired)})
    dupes = sorted({v for v in live_ids if live_ids.count(v) > 1})
    ops = plan(live_ids, desired, REORDER)
    moves = sum(op == "move" for op, _, _ in ops)

    print(f"file: {len(desired)} videos | live: {len(live)} items | "
          f"to add: {len(ops) - moves} | to move: {moves if REORDER else 'not checked'} | "
          f"not-in-file: {len(extra)} | dupes: {len(dupes)}")
    if extra:
        print("  ! on playlist but NOT in file (not auto-removed):", ", ".join(extra[:10]))
    if dupes:
        print("  ! duplicate playlist entries (not auto-removed):", ", ".join(dupes[:10]))
    if not REORDER:
        pending = [v for op, v, _ in plan(live_ids, desired, True) if op == "move"]
        if pending:
            print(f"  ! live order differs from file: {len(pending)} video(s) to move, "
                  "left alone without REORDER=1:", ", ".join(pending[:10]))

    if not ops:
        print("nothing to write")
        return

    for op, vid, pos in ops:
        if not APPLY:
            print(f"  [dry-run] would {op} {vid} at position {pos}")
            continue
        body = {
            "snippet": {
                "playlistId": PLAYLIST_ID,
                "position": pos,
                "resourceId": {"kind": "youtube#video", "videoId": vid},
            }
        }
        if op == "move":
            body["id"] = item_id[vid]
        api(token, "playlistItems", params={"part": "snippet"},
            method="PUT" if op == "move" else "POST", body=body)
        print(f"  {'>' if op == 'move' else '+'} {op} {vid} at position {pos}")

    print("done" if APPLY else "dry-run only — set APPLY=1 to actually write")


if __name__ == "__main__":
    main()
