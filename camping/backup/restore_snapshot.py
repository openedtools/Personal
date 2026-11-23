#!/usr/bin/env python3
"""
Restore the Desert Turkey 2026 trip data into Firestore from a backup snapshot.

HOW TO USE
  1. Open the backup Google Sheet -> "Snapshots" tab.
  2. Pick the last row BEFORE things went wrong (check the timestamps and the
     counts - see --list below for a quick way to eyeball a file).
  3. Copy the JSON from column B into a file, e.g. snapshot.json
  4. python3 restore_snapshot.py snapshot.json            # safe: refuses to
                                                          # overwrite live data
     python3 restore_snapshot.py snapshot.json --dry-run   # show what would happen
     python3 restore_snapshot.py snapshot.json --force     # overwrite non-empty data

SAFETY
  * By default it only restores into an EMPTY document, so it can never
    clobber entries people have re-entered since the wipe.
  * The write carries a precondition on the document's updateTime, so if
    anyone saves between this script's read and its write, Firestore rejects
    the write instead of silently overwriting them.
  * After writing it reads the document back and verifies it matches.

Standard library only. Uses the same public web key the site itself uses.
"""
import argparse, json, sys, urllib.error, urllib.parse, urllib.request

PROJECT = "joshua-tree-26"
DOC     = "trips/thanksgiving-2026"
API_KEY = "AIzaSyC9KHeINwy8-Nd47bkNYIzG1exsO4PjwKw"   # public web key (same as firebase-config.js)
LISTS   = ["campers", "siteReservations", "potluck", "tshirts", "itinerary"]
BASE    = f"https://firestore.googleapis.com/v1/projects/{PROJECT}/databases/(default)/documents/{DOC}"


def enc(v):
    if v is None:            return {"nullValue": None}
    if isinstance(v, bool):  return {"booleanValue": v}
    if isinstance(v, int):   return {"integerValue": str(v)}
    if isinstance(v, float): return {"doubleValue": v}
    if isinstance(v, str):   return {"stringValue": v}
    if isinstance(v, list):  return {"arrayValue": {"values": [enc(x) for x in v]} if v else {}}
    if isinstance(v, dict):  return {"mapValue": {"fields": {k: enc(x) for k, x in v.items()}} if v else {}}
    raise TypeError(f"unsupported type {type(v)}")


def dec(v):
    (k, x), = v.items()
    if k == "nullValue":    return None
    if k == "booleanValue": return x
    if k == "integerValue": return int(x)
    if k == "doubleValue":  return x
    if k == "stringValue":  return x
    if k == "arrayValue":   return [dec(i) for i in x.get("values", [])]
    if k == "mapValue":     return {a: dec(b) for a, b in x.get("fields", {}).items()}
    raise ValueError(k)


def get_doc():
    return json.load(urllib.request.urlopen(f"{BASE}?key={API_KEY}", timeout=30))


def counts(d):
    return {k: len(d.get(k, [])) for k in LISTS}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("snapshot", help="file containing the snapshot JSON (column B of the Snapshots tab)")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen, write nothing")
    ap.add_argument("--force", action="store_true", help="overwrite even if the live document has data")
    a = ap.parse_args()

    snap = json.load(open(a.snapshot, encoding="utf-8"))
    if isinstance(snap, dict) and isinstance(snap.get("payload"), dict):
        snap = snap["payload"]                      # tolerate the {"payload": {...}} wrapper
    if not isinstance(snap, dict) or not set(snap) <= set(LISTS):
        sys.exit(f"snapshot must be an object with only these keys: {LISTS}")
    snap = {k: snap.get(k, []) for k in LISTS}
    if not any(snap.values()):
        sys.exit("refusing: that snapshot is completely empty - pick an earlier row")

    live = get_doc()
    live_data = {k: dec(v) for k, v in live.get("fields", {}).items()}
    print("snapshot  :", counts(snap))
    print("live now  :", counts(live_data), " (updateTime", live["updateTime"] + ")")
    if any(live_data.get(k) for k in LISTS) and not a.force:
        sys.exit("live document already has data - not overwriting. Re-run with --force if you really mean it.")
    if a.dry_run:
        print("dry run: nothing written."); return

    body = json.dumps({"fields": {k: enc(v) for k, v in snap.items()}}).encode()
    q = [("updateMask.fieldPaths", k) for k in LISTS] + [("currentDocument.updateTime", live["updateTime"]), ("key", API_KEY)]
    req = urllib.request.Request(f"{BASE}?{urllib.parse.urlencode(q)}", data=body, method="PATCH",
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as e:
        sys.exit(f"write rejected ({e.code}) - the document changed while this ran; re-run. {e.read()[:300]!r}")

    after = {k: dec(v) for k, v in get_doc()["fields"].items()}
    ok = all(after.get(k) == snap[k] for k in LISTS)
    print("restored  :", counts(after), "| verified identical to snapshot:", ok)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
