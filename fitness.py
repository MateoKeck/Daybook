"""Private fitness summaries for Daybook. Only selected daily totals leave the importer."""
import argparse
from datetime import date, datetime
import json
import math
import os
from pathlib import Path
import re
import sqlite3
from contextlib import closing, contextmanager
import http.client
import zipfile
from xml.parsers import expat

MAX_XML = 1024**3
BRIEF = {"fitness brief", "my fitness brief", "show my fitness brief", "show me my fitness brief", "what's my fitness brief",
         "what is my fitness brief", "give me my fitness brief"}


def is_request(text):
    return isinstance(text,str) and text.strip().casefold().replace("’","'").rstrip(".!?") in BRIEF


def valid_date(value):
    if not isinstance(value,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):
        raise ValueError("Use a date in YYYY-MM-DD format.")
    date.fromisoformat(value)
    return value


def number(value, maximum):
    if isinstance(value,bool):
        raise ValueError("Invalid activity total.")
    n = float(value)
    if not math.isfinite(n) or not 0 <= n <= maximum:
        raise ValueError("Invalid activity total.")
    return round(n,2)


@contextmanager
def selected_export(path):
    if path.suffix.casefold() != ".zip":
        with path.open("rb") as stream:
            yield stream
        return
    with zipfile.ZipFile(path) as archive:
        candidates = [m for m in archive.infolist() if m.filename.rsplit("/",1)[-1] == "export.xml"]
        if len(candidates) != 1 or candidates[0].file_size > MAX_XML:
            raise ValueError("Choose an Apple Health export containing one export.xml under 1 GiB.")
        with archive.open(candidates[0]) as stream:
            yield stream


def read_rings(stream):
    parser = expat.ParserCreate()
    days = {}
    depth = 0
    def start(tag, attributes):
        nonlocal depth
        depth += 1
        if depth == 1 and tag != "HealthData":
            raise ValueError("Choose an Apple Health export.")
        if depth != 2 or tag != "ActivitySummary":
            return
        day = valid_date(attributes.get("dateComponents"))
        result = {}
        if attributes.get("appleExerciseTime") is not None:
            result["exercise_minutes"] = number(attributes["appleExerciseTime"],1440)
        if attributes.get("appleStandHours") is not None:
            result["stand_hours"] = number(attributes["appleStandHours"],24)
        if result:
            days[day] = result
            if len(days) > 7:
                del days[min(days)]
    def end(_tag):
        nonlocal depth
        depth -= 1
    def no_entities(*_):
        raise ValueError("Choose a standard Apple Health export without XML entity declarations.")
    parser.StartElementHandler, parser.EndElementHandler = start,end
    parser.EntityDeclHandler = parser.ExternalEntityRefHandler = no_entities
    size = 0
    while chunk := stream.read(65536):
        size += len(chunk)
        if size > MAX_XML:
            raise ValueError("The selected export exceeds 1 GiB.")
        parser.Parse(chunk,False)
    parser.Parse(b"",True)
    if not days:
        raise ValueError("No Apple activity ring summaries were found in this export.")
    return [(day,days[day]) for day in sorted(days,reverse=True)[:7]]


def store_path():
    return Path(os.getenv("DAYBOOK_DATA_DIR", Path.home()/".daybook"))/"fitness.sqlite3"


def import_apple(path):
    with selected_export(path) as stream:
        rows = read_rings(stream)
    return len(save_days(rows))


def save_days(rows):
    target = store_path()
    target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd = os.open(target, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(target)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS apple(day TEXT PRIMARY KEY, totals TEXT NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        for day, totals in rows:
            old = db.execute("SELECT totals FROM apple WHERE day=?", (day,)).fetchone()
            combined = {**(json.loads(old[0]) if old else {}), **totals}
            db.execute("INSERT OR REPLACE INTO apple VALUES(?,?)", (day,json.dumps(combined)))
        db.execute("DELETE FROM apple WHERE day NOT IN (SELECT day FROM apple ORDER BY day DESC LIMIT 7)")
        retained = {r[0] for r in db.execute("SELECT day FROM apple")}
        return {day for day,_ in rows if day in retained}


def save_phone(body):
    if set(body) != {"day","exercise_minutes"} or type(body["exercise_minutes"]) not in (int,float):
        raise ValueError("Send a day and a numeric total in exercise_minutes.")
    day = valid_date(body["day"])
    retained = save_days([(day,{"exercise_minutes":number(body["exercise_minutes"],1440)})])
    if day not in retained:
        raise ValueError("This date is older than the seven saved activity dates.")
    return {"saved":True,"day":day}


def apple_latest():
    path = store_path()
    if not path.exists():
        return None
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='apple'").fetchone():
            return None
        row = db.execute("SELECT day,totals FROM apple ORDER BY day DESC LIMIT 1").fetchone()
    return {"day":row[0],**json.loads(row[1])} if row else None


def readiness():
    try:
        imported = apple_latest() is not None
    except (OSError, sqlite3.Error, ValueError, TypeError):
        imported = False
    return {"apple_imported":imported, "whoop_token_configured":bool(os.getenv("DAYBOOK_WHOOP_ACCESS_TOKEN","").strip())}


def whoop_latest(token):
    if not re.fullmatch(r"[!-~]{1,8192}",token):
        return "Check your WHOOP access token."
    conn = http.client.HTTPSConnection("api.prod.whoop.com",timeout=5)
    try:
        conn.request("GET","/developer/v2/recovery?limit=1",headers={"Authorization":"Bearer "+token})
        response = conn.getresponse()
        if response.status in {401,403}:
            return "Renew your WHOOP access token with read:recovery permission."
        if response.status == 429:
            return "WHOOP rate limit reached. Try again later."
        if response.status != 200:
            return "WHOOP is unavailable."
        raw=response.read(65537)
        if len(raw)>65536:
            return "WHOOP returned an oversized response."
        records=json.loads(raw)["records"]
        if not isinstance(records,list):
            raise ValueError()
        if not records:
            return "WHOOP has no recovery record."
        record=records[0]
        stamp=datetime.fromisoformat(record["updated_at"].replace("Z","+00:00"))
        if stamp.tzinfo is None:
            raise ValueError()
        if record.get("score_state") != "SCORED":
            return "The latest WHOOP recovery has no published score."
        score=number(record["score"]["recovery_score"],100)
        return f"WHOOP recovery {score:g} percent. Updated {stamp.date().isoformat()} ({stamp.tzname()})."
    except (OSError,http.client.HTTPException,UnicodeError,ValueError,TypeError,OverflowError,KeyError,AttributeError):
        return "Could not read the latest WHOOP recovery."
    finally:
        conn.close()


def brief():
    lines=[]
    try:
        row = apple_latest()
    except (OSError, sqlite3.Error, ValueError, TypeError):
        row = None
        lines.append("Could not read the local Apple activity summary.")
    if row:
        stats=[]
        if "exercise_minutes" in row:
            stats.append(f"{row['exercise_minutes']:g} exercise minutes")
        if "stand_hours" in row:
            stats.append(f"{row['stand_hours']:g} stand hours")
        lines.append("Apple Health on "+row["day"]+": "+", ".join(stats)+".")
    token=os.getenv("DAYBOOK_WHOOP_ACCESS_TOKEN","").strip()
    if token:
        lines.append(whoop_latest(token))
    return " ".join(lines) or "No fitness sources are set up. Open Apps & agents for the fitness setup guide."


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    command=parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--import-apple",type=Path,metavar="EXPORT",help="Import up to seven dates of activity-ring totals from an Apple export ZIP or XML.")
    command.add_argument("--clear-apple",action="store_true",help="Remove all locally imported activity totals.")
    args=parser.parse_args()
    os.umask(0o077)
    try:
        if args.clear_apple:
            if store_path().exists():
                with closing(sqlite3.connect(store_path())) as db, db:
                    db.execute("PRAGMA secure_delete=ON")
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='apple'").fetchone():
                        db.execute("DELETE FROM apple")
            print("Local Apple activity totals cleared.")
            return
        count=import_apple(args.import_apple)
    except (OSError,ValueError,sqlite3.Error,expat.ExpatError,zipfile.BadZipFile) as exc:
        parser.exit(1,"Could not update the local activity summaries: "+str(exc)+"\n")
    print(f"Imported {count} daily summaries. Ask Daybook for your fitness brief.")


if __name__ == "__main__":
    main()
