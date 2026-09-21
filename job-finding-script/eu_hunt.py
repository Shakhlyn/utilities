#!/usr/bin/env python3
"""
eu_hunt.py — poll ATS job boards directly, score roles, track what's new.

Zero third-party dependencies (stdlib only). Python 3.9+.

Supported ATS: greenhouse, lever, ashby, workable, recruitee, smartrecruiters

Usage
-----
    python eu_hunt.py init                 # write a starter companies.json
    python eu_hunt.py check                # validate every board token
    python eu_hunt.py run                  # fetch, score, print new roles
    python eu_hunt.py run --min-score 6 --md digest.md
    python eu_hunt.py list --days 7        # everything seen in last 7 days
    python eu_hunt.py export jobs.csv
    python eu_hunt.py stats

State lives in eu_hunt.db (SQLite) next to the script.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "companies.json")
DB_PATH = os.path.join(HERE, "eu_hunt.db")
UA = "eu-hunt/1.0 (personal job search)"
TIMEOUT = 20
SLEEP_BETWEEN = 0.7  # be polite; these are free public endpoints


# --------------------------------------------------------------------------
# scoring config — edit this block, it is the whole brain of the script
# --------------------------------------------------------------------------

SCORING = {
    # title keywords: the lane you are applying into
    "title_positive": {
        r"\bbackend\b": 4,
        r"\bback[- ]end\b": 4,
        r"\bpython\b": 4,
        r"\bfastapi\b": 5,
        r"\bplatform engineer\b": 3,
        r"\bfull[- ]?stack\b": 2,
        r"\bapi engineer\b": 3,
        r"\bidentity\b|\bauth\b|\biam\b": 4,
        r"\binfrastructure engineer\b": 2,
        r"\bsoftware engineer\b": 2,
        r"\bintegration engineer\b": 1,
    },
    # title killers: instant reject regardless of other signal
    "title_reject": [
        r"\bintern(ship)?\b",
        r"\bmanager\b|\bdirector\b|\bhead of\b|\bvp\b",
        r"\bstaff\b|\bprincipal\b|\bdistinguished\b",
        r"\bsales\b|\bmarketing\b|\brecruit\w*\b|\bdesigner\b|\bsupport\b",
        r"\bandroid\b|\bios\b|\bunity\b|\bgame\b",
        r"\bsalesforce\b|\bsap\b|\bworkday\b",
        r"\bdata scientist\b|\bml research\b",
    ],
    # body keywords: stack match
    "body_positive": {
        r"\bfastapi\b": 4,
        r"\bpython\b": 2,
        r"\bpostgres(ql)?\b": 2,
        r"\bkeycloak\b|\boauth2?\b|\boidc\b|\bopenid\b|\bsaml\b": 3,
        r"\btypescript\b": 1,
        r"\breact\b": 1,
        r"\bsqlalchemy\b": 2,
        r"\bnestjs\b|\bnext\.?js\b": 1,
        r"\bdocker\b|\bkubernetes\b": 1,
        r"\bcontractor\b|\bcontract basis\b|\bb2b\b|\bfreelance\b": 4,
        r"\basync(io)?\b": 1,
    },
    # body killers
    "body_reject": [
        r"\bsecurity clearance\b",
        r"\bmust (be|reside|live) (in|within)\b.{0,40}\b(us|united states|usa)\b",
        r"\bus citizen\b|\bgreen card\b",
        r"\bon[- ]?site only\b",
        r"\bno (remote|contractors)\b",
        r"\bvisa sponsorship (is )?(not|unavailable)\b",
    ],
    # location strings that mean "you can actually do this from Dhaka"
    "location_positive": {
        r"\bremote\b": 4,
        r"\banywhere\b|\bworldwide\b|\bglobal(ly)?\b": 5,
        r"\beurope\b|\bemea\b|\beu\b": 3,
        r"\buk\b|\bunited kingdom\b|\blondon\b": 2,
        r"\bsweden\b|\bdenmark\b|\bnorway\b|\bfinland\b|\bstockholm\b|\bcopenhagen\b|\bhelsinki\b|\boslo\b": 2,
        r"\bestonia\b|\btallinn\b|\blatvia\b|\blithuania\b|\briga\b|\bvilnius\b": 2,
        r"\bnetherlands\b|\bamsterdam\b|\butrecht\b": 2,
        r"\bireland\b|\bdublin\b|\bgermany\b|\bberlin\b": 1,
    },
    "location_reject": [
        r"\bunited states\b|\bnew york\b|\bsan francisco\b|\bcanada\b|\baustralia\b",
        r"\bhybrid\b|\bin[- ]office\b|\bon[- ]?site\b",
    ],
    "freshness_bonus": {2: 3, 7: 1},  # <=2 days old: +3, <=7 days: +1
}

DEFAULT_MIN_SCORE = 5


# --------------------------------------------------------------------------
# model
# --------------------------------------------------------------------------

@dataclass
class Job:
    source: str            # ats name
    company: str
    region: str
    external_id: str
    title: str
    location: str
    url: str
    posted_at: str | None  # ISO8601 or None
    body: str = ""
    score: int = 0
    reasons: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.company}:{self.external_id}"

    def age_days(self) -> float | None:
        if not self.posted_at:
            return None
        try:
            dt = datetime.fromisoformat(self.posted_at.replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() / 86400


# --------------------------------------------------------------------------
# http
# --------------------------------------------------------------------------

def fetch_json(url: str, retries: int = 2) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code in (404, 403, 401):
                raise
            last = e
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(1.5 * (attempt + 1))
    raise last  # type: ignore[misc]


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def iso(value: Any) -> str | None:
    """Normalize whatever timestamp shape an ATS hands back."""
    if value in (None, "", 0):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
    text = str(value).strip().replace(" ", "T", 1)
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


# --------------------------------------------------------------------------
# ATS adapters — each returns list[Job]
# --------------------------------------------------------------------------

def from_greenhouse(name: str, token: str, region: str) -> list[Job]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
    data = fetch_json(url)
    out = []
    for j in data.get("jobs", []):
        loc = (j.get("location") or {}).get("name") or ""
        offices = ", ".join(o.get("name", "") for o in j.get("offices", []) if o.get("name"))
        out.append(Job(
            source="greenhouse", company=name, region=region,
            external_id=str(j.get("id")),
            title=j.get("title", ""),
            location=" / ".join(x for x in (loc, offices) if x),
            url=j.get("absolute_url", ""),
            posted_at=iso(j.get("first_published") or j.get("updated_at")),
            body=strip_html(j.get("content")),
        ))
    return out


def from_lever(name: str, token: str, region: str) -> list[Job]:
    url = f"https://api.lever.co/v0/postings/{token}?mode=json"
    data = fetch_json(url)
    out = []
    for j in data if isinstance(data, list) else []:
        cats = j.get("categories") or {}
        parts = [
            cats.get("location") or "",
            cats.get("allLocations") and ", ".join(cats["allLocations"]) or "",
            j.get("workplaceType") or "",
            cats.get("commitment") or "",
        ]
        out.append(Job(
            source="lever", company=name, region=region,
            external_id=str(j.get("id")),
            title=j.get("text", ""),
            location=" / ".join(x for x in parts if x),
            url=j.get("hostedUrl", ""),
            posted_at=iso(j.get("createdAt")),
            body=strip_html(j.get("descriptionPlain") or j.get("description")),
        ))
    return out


def from_ashby(name: str, token: str, region: str) -> list[Job]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{urllib.parse.quote(token)}"
    data = fetch_json(url)
    out = []
    for j in data.get("jobs", []):
        secondary = [s.get("location", "") for s in (j.get("secondaryLocations") or [])]
        remote = "Remote" if j.get("isRemote") else ""
        out.append(Job(
            source="ashby", company=name, region=region,
            external_id=str(j.get("id")),
            title=j.get("title", ""),
            location=" / ".join(x for x in [j.get("location", ""), remote, *secondary] if x),
            url=j.get("jobUrl", "") or j.get("applyUrl", ""),
            posted_at=iso(j.get("publishedAt")),
            body=strip_html(j.get("descriptionHtml") or j.get("descriptionPlain")),
        ))
    return out


def from_workable(name: str, token: str, region: str) -> list[Job]:
    url = f"https://apply.workable.com/api/v1/widget/accounts/{token}?details=true"
    data = fetch_json(url)
    out = []
    for j in data.get("jobs", []):
        loc = " ".join(str(j.get(k) or "") for k in ("city", "state", "country"))
        if j.get("telecommuting") or j.get("workplace") == "remote":
            loc += " Remote"
        out.append(Job(
            source="workable", company=name, region=region,
            external_id=str(j.get("shortcode") or j.get("id")),
            title=j.get("title", ""),
            location=loc.strip(),
            url=j.get("url") or j.get("application_url", ""),
            posted_at=iso(j.get("published_on") or j.get("created_at")),
            body=strip_html(j.get("description", "") + " " + str(j.get("requirements") or "")),
        ))
    return out


def from_recruitee(name: str, token: str, region: str) -> list[Job]:
    url = f"https://{token}.recruitee.com/api/offers/"
    data = fetch_json(url)
    out = []
    for j in data.get("offers", []):
        loc = ", ".join(x for x in [j.get("city") or "", j.get("country") or ""] if x)
        if j.get("remote"):
            loc += " Remote"
        out.append(Job(
            source="recruitee", company=name, region=region,
            external_id=str(j.get("id")),
            title=j.get("title", ""),
            location=loc.strip(", "),
            url=j.get("careers_url") or j.get("careers_apply_url", ""),
            posted_at=iso(j.get("published_at")),
            body=strip_html(str(j.get("description") or "") + " " + str(j.get("requirements") or "")),
        ))
    return out


def from_smartrecruiters(name: str, token: str, region: str) -> list[Job]:
    url = f"https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100"
    data = fetch_json(url)
    out = []
    for j in data.get("content", []):
        loc_obj = j.get("location") or {}
        loc = ", ".join(x for x in [loc_obj.get("city", ""), loc_obj.get("country", "")] if x)
        if loc_obj.get("remote"):
            loc += " Remote"
        jid = str(j.get("id"))
        out.append(Job(
            source="smartrecruiters", company=name, region=region,
            external_id=jid,
            title=j.get("name", ""),
            location=loc.strip(", "),
            url=j.get("applyUrl") or f"https://jobs.smartrecruiters.com/{token}/{jid}",
            posted_at=iso(j.get("releasedDate")),
            body="",  # detail endpoint needed; title+location scoring only
        ))
    return out


ADAPTERS: dict[str, Callable[[str, str, str], list[Job]]] = {
    "greenhouse": from_greenhouse,
    "lever": from_lever,
    "ashby": from_ashby,
    "workable": from_workable,
    "recruitee": from_recruitee,
    "smartrecruiters": from_smartrecruiters,
}


# --------------------------------------------------------------------------
# discovery layer — find companies that are NOT in companies.json yet
# --------------------------------------------------------------------------

REGION_HINTS = {
    "UK": [r"\bunited kingdom\b", r"\buk\b", r"\blondon\b", r"\bmanchester\b", r"\bedinburgh\b",
           r"\bbristol\b", r"\bcambridge\b", r"\bengland\b", r"\bscotland\b"],
    "Nordics": [r"\bsweden\b", r"\bdenmark\b", r"\bnorway\b", r"\bfinland\b", r"\biceland\b",
                r"\bstockholm\b", r"\bcopenhagen\b", r"\bhelsinki\b", r"\boslo\b",
                r"\bmalm(o|ö)\b", r"\bgothenburg\b", r"\bnordic"],
    "Baltics": [r"\bestonia\b", r"\blatvia\b", r"\blithuania\b", r"\btallinn\b", r"\briga\b",
                r"\bvilnius\b", r"\bkaunas\b", r"\bbaltic"],
    "Netherlands": [r"\bnetherlands\b", r"\bamsterdam\b", r"\brotterdam\b", r"\butrecht\b",
                    r"\bthe hague\b", r"\beindhoven\b", r"\bdutch\b"],
    "Ireland": [r"\bireland\b", r"\bdublin\b", r"\bcork\b"],
    "Germany": [r"\bgermany\b", r"\bberlin\b", r"\bmunich\b", r"\bhamburg\b", r"\bcologne\b",
                r"\bm(u|ü)nchen\b"],
}


def guess_region(*texts: str) -> str:
    blob = " ".join(t or "" for t in texts).lower()
    for region, pats in REGION_HINTS.items():
        if any(re.search(p, blob) for p in pats):
            return region
    if re.search(r"\beurope\b|\bemea\b|\beu\b|\bcet\b|\bgmt\b|\bbst\b", blob):
        return "Europe (unspecified)"
    if re.search(r"\bworldwide\b|\banywhere\b|\bglobal(ly)?\b|\bany timezone\b", blob):
        return "Global remote"
    return "Other"


def scout_arbeitnow(pages: int = 3) -> list[Job]:
    """Europe-weighted aggregator, free JSON, no key. Best single scout source."""
    out = []
    for page in range(1, pages + 1):
        url = f"https://www.arbeitnow.com/api/job-board-api?page={page}"
        data = fetch_json(url)
        rows = data.get("data", [])
        if not rows:
            break
        for j in rows:
            loc = j.get("location") or ""
            if j.get("remote"):
                loc += " Remote"
            tags = " ".join(j.get("tags") or []) + " " + " ".join(j.get("job_types") or [])
            out.append(Job(
                source="scout:arbeitnow",
                company=j.get("company_name", "unknown"),
                region=guess_region(loc, j.get("description", "")[:400]),
                external_id=str(j.get("slug")),
                title=j.get("title", ""),
                location=loc.strip(),
                url=j.get("url", ""),
                posted_at=iso(j.get("created_at")),
                body=strip_html(j.get("description")) + " " + tags,
            ))
        time.sleep(SLEEP_BETWEEN)
    return out


def scout_remotive() -> list[Job]:
    url = "https://remotive.com/api/remote-jobs?category=software-dev&limit=100"
    data = fetch_json(url)
    out = []
    for j in data.get("jobs", []):
        loc = j.get("candidate_required_location") or "Remote"
        out.append(Job(
            source="scout:remotive",
            company=j.get("company_name", "unknown"),
            region=guess_region(loc),
            external_id=str(j.get("id")),
            title=j.get("title", ""),
            location=loc,
            url=j.get("url", ""),
            posted_at=iso(j.get("publication_date")),
            body=strip_html(j.get("description")),
        ))
    return out


def scout_himalayas() -> list[Job]:
    url = "https://himalayas.app/jobs/api?limit=100"
    data = fetch_json(url)
    out = []
    for j in data.get("jobs", []):
        loc = ", ".join(j.get("locationRestrictions") or []) or "Remote"
        out.append(Job(
            source="scout:himalayas",
            company=j.get("companyName", "unknown"),
            region=guess_region(loc),
            external_id=str(j.get("guid") or j.get("applicationLink") or j.get("title")),
            title=j.get("title", ""),
            location=loc,
            url=j.get("applicationLink") or j.get("guid", ""),
            posted_at=iso(j.get("pubDate")),
            body=strip_html(j.get("description") or j.get("excerpt")),
        ))
    return out


def scout_remoteok() -> list[Job]:
    data = fetch_json("https://remoteok.com/api")
    out = []
    for j in data if isinstance(data, list) else []:
        if not j.get("position"):
            continue  # first element is a legal notice
        loc = j.get("location") or "Remote"
        out.append(Job(
            source="scout:remoteok",
            company=j.get("company", "unknown"),
            region=guess_region(loc, " ".join(j.get("tags") or [])),
            external_id=str(j.get("id")),
            title=j.get("position", ""),
            location=loc,
            url=j.get("apply_url") or j.get("url", ""),
            posted_at=iso(j.get("date") or j.get("epoch")),
            body=strip_html(j.get("description")) + " " + " ".join(j.get("tags") or []),
        ))
    return out


def scout_hn_hiring() -> list[Job]:
    """Latest 'Ask HN: Who is hiring?' thread. Startups post here before the ATS syndicates."""
    search = ("https://hn.algolia.com/api/v1/search_by_date?"
              "query=Ask%20HN%3A%20Who%20is%20hiring&tags=story&hitsPerPage=10")
    hits = fetch_json(search).get("hits", [])
    thread = next((h for h in hits if "who is hiring" in (h.get("title") or "").lower()
                   and "wants to be hired" not in (h.get("title") or "").lower()), None)
    if not thread:
        return []
    item = fetch_json(f"https://hn.algolia.com/api/v1/items/{thread['objectID']}")
    posted = iso(thread.get("created_at"))
    out = []
    for child in item.get("children", []):
        text = strip_html(child.get("text"))
        if not text or len(text) < 40:
            continue
        first = text.split("|")[0].strip()[:80]
        headline = " | ".join(text.split("|")[:4])[:160]
        links = re.findall(r"https?://[^\s<>\"']+", text)
        out.append(Job(
            source="scout:hn",
            company=first or "unknown",
            region=guess_region(headline, text[:400]),
            external_id=str(child.get("id")),
            title=headline,
            location=headline,
            url=next((u for u in links if parse_careers_url(u)), links[0] if links else
                     f"https://news.ycombinator.com/item?id={child.get('id')}"),
            posted_at=posted,
            body=text,
        ))
    return out


SCOUTS: dict[str, Callable[[], list[Job]]] = {
    "arbeitnow": scout_arbeitnow,
    "remotive": scout_remotive,
    "himalayas": scout_himalayas,
    "remoteok": scout_remoteok,
    "hn": scout_hn_hiring,
}


# slug variants tried by `guess`
def slug_variants(name: str) -> list[str]:
    base = re.sub(r"[^\w\s-]", "", name.lower()).strip()
    base = re.sub(r"\b(inc|ltd|limited|gmbh|ab|as|oy|bv|b\.v|technologies|technology|labs|group)\b",
                  "", base).strip()
    words = base.split()
    joined = "".join(words)
    variants = [joined, "-".join(words), "_".join(words), words[0] if words else ""]
    variants += [joined + "labs", joined + "hq", joined + "io"]
    seen, out = set(), []
    for v in variants:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


# --------------------------------------------------------------------------
# scoring
# --------------------------------------------------------------------------

def score_job(job: Job) -> Job:
    title = job.title.lower()
    body = job.body.lower()
    loc = job.location.lower()
    score = 0
    reasons: list[str] = []

    for pat in SCORING["title_reject"]:
        if re.search(pat, title):
            job.score, job.reasons = -100, [f"title reject: {pat}"]
            return job
    for pat in SCORING["body_reject"]:
        if body and re.search(pat, body):
            job.score, job.reasons = -100, [f"body reject: {pat}"]
            return job

    for pat, pts in SCORING["title_positive"].items():
        if re.search(pat, title):
            score += pts
            reasons.append(f"title~{pat}(+{pts})")
    for pat, pts in SCORING["body_positive"].items():
        if body and re.search(pat, body):
            score += pts
            reasons.append(f"body~{pat}(+{pts})")
    for pat, pts in SCORING["location_positive"].items():
        if re.search(pat, loc) or (body and re.search(pat, body[:1500])):
            score += pts
            reasons.append(f"loc~{pat}(+{pts})")
    for pat in SCORING["location_reject"]:
        if re.search(pat, loc) and not re.search(r"\bremote\b|\banywhere\b", loc):
            score -= 4
            reasons.append(f"loc penalty {pat}(-4)")

    age = job.age_days()
    if age is not None:
        for days, pts in sorted(SCORING["freshness_bonus"].items()):
            if age <= days:
                score += pts
                reasons.append(f"fresh<={days}d(+{pts})")
                break

    job.score, job.reasons = score, reasons
    return job


# --------------------------------------------------------------------------
# storage
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    key         TEXT PRIMARY KEY,
    source      TEXT, company TEXT, region TEXT, external_id TEXT,
    title       TEXT, location TEXT, url TEXT,
    posted_at   TEXT, score INTEGER, reasons TEXT,
    first_seen  TEXT, last_seen TEXT,
    status      TEXT DEFAULT 'new'      -- new|applied|skipped|closed
);
CREATE INDEX IF NOT EXISTS idx_first_seen ON jobs(first_seen);
CREATE INDEX IF NOT EXISTS idx_score ON jobs(score);
CREATE TABLE IF NOT EXISTS boards (
    board_key    TEXT PRIMARY KEY,      -- ats:token
    name         TEXT, region TEXT,
    scans        INTEGER DEFAULT 0,
    fails        INTEGER DEFAULT 0,
    last_ok      TEXT, last_error TEXT,
    open_roles   INTEGER DEFAULT 0,     -- most recent scan
    onlane_total INTEGER DEFAULT 0,     -- cumulative roles above threshold
    last_onlane  TEXT
);
"""


def record_board(conn: sqlite3.Connection, c: dict, *, open_roles: int = 0,
                 onlane: int = 0, error: str | None = None) -> None:
    key = f"{c['ats']}:{c['token']}"
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR IGNORE INTO boards (board_key,name,region) VALUES (?,?,?)",
        (key, c["name"], c.get("region", "")),
    )
    if error:
        conn.execute("UPDATE boards SET scans=scans+1, fails=fails+1, last_error=? "
                     "WHERE board_key=?", (error, key))
    else:
        conn.execute(
            "UPDATE boards SET scans=scans+1, last_ok=?, open_roles=?, "
            "onlane_total=onlane_total+?, last_onlane=COALESCE(?, last_onlane) "
            "WHERE board_key=?",
            (now, open_roles, onlane, now if onlane else None, key),
        )
    conn.commit()


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def upsert(conn: sqlite3.Connection, jobs: Iterable[Job]) -> list[Job]:
    now = datetime.now(timezone.utc).isoformat()
    fresh: list[Job] = []
    for j in jobs:
        row = conn.execute("SELECT key FROM jobs WHERE key=?", (j.key,)).fetchone()
        if row:
            conn.execute(
                "UPDATE jobs SET last_seen=?, score=?, title=?, location=?, url=? WHERE key=?",
                (now, j.score, j.title, j.location, j.url, j.key),
            )
        else:
            conn.execute(
                "INSERT INTO jobs (key,source,company,region,external_id,title,location,url,"
                "posted_at,score,reasons,first_seen,last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (j.key, j.source, j.company, j.region, j.external_id, j.title, j.location,
                 j.url, j.posted_at, j.score, "; ".join(j.reasons), now, now),
            )
            fresh.append(j)
    conn.commit()
    return fresh


# --------------------------------------------------------------------------
# config
# --------------------------------------------------------------------------

STARTER_CONFIG = {
    "_comment": "Verify every token with `python eu_hunt.py check` before trusting it. "
                "Find tokens by opening a company's careers page and reading the URL: "
                "boards.greenhouse.io/<token>, jobs.lever.co/<token>, jobs.ashbyhq.com/<token>, "
                "apply.workable.com/<token>, <token>.recruitee.com, jobs.smartrecruiters.com/<token>.",
    "companies": [
        {"name": "Grafana Labs", "ats": "greenhouse", "token": "grafanalabs", "region": "Nordics"},
        {"name": "Supabase", "ats": "ashby", "token": "supabase", "region": "Remote"},
        {"name": "Wise", "ats": "greenhouse", "token": "wise", "region": "UK"},
        {"name": "Monzo", "ats": "greenhouse", "token": "monzo", "region": "UK"},
        {"name": "Pleo", "ats": "greenhouse", "token": "pleo", "region": "Nordics"},
        {"name": "Bolt", "ats": "greenhouse", "token": "bolt", "region": "Baltics"},
        {"name": "Veriff", "ats": "greenhouse", "token": "veriff", "region": "Baltics"},
        {"name": "Adyen", "ats": "greenhouse", "token": "adyen", "region": "Netherlands"},
        {"name": "Mollie", "ats": "greenhouse", "token": "mollie", "region": "Netherlands"},
        {"name": "Hugging Face", "ats": "lever", "token": "huggingface", "region": "Remote"}
    ],
}


DEFAULT_SPLIT = {"UK": 0.40, "Nordics": 0.20, "Baltics": 0.15,
                 "Netherlands": 0.15, "Ireland": 0.05, "Germany": 0.05}


def load_full_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        sys.exit(f"No {CONFIG_PATH}. Run: python eu_hunt.py init")
    with open(CONFIG_PATH) as f:
        return json.load(f)


def load_config() -> list[dict]:
    return load_full_config().get("companies", [])


def save_config(cfg: dict) -> None:
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f, indent=2)


# Map a careers URL to (ats, token). Order matters — most specific first.
URL_PATTERNS = [
    ("greenhouse", r"(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_board\?for=)?([\w.-]+)"),
    ("greenhouse", r"greenhouse\.io/v1/boards/([\w.-]+)"),
    ("lever", r"jobs\.(?:eu\.)?lever\.co/([\w.-]+)"),
    ("ashby", r"jobs\.ashbyhq\.com/([\w%.-]+)"),
    ("workable", r"apply\.workable\.com/([\w.-]+)"),
    ("recruitee", r"([\w-]+)\.recruitee\.com"),
    ("smartrecruiters", r"jobs\.smartrecruiters\.com/([\w.-]+)"),
    ("smartrecruiters", r"careers\.smartrecruiters\.com/([\w.-]+)"),
]


def parse_careers_url(url: str) -> tuple[str, str] | None:
    for ats, pat in URL_PATTERNS:
        m = re.search(pat, url, re.I)
        if m:
            return ats, urllib.parse.unquote(m.group(1))
    return None


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

def cmd_init(_: argparse.Namespace) -> None:
    if os.path.exists(CONFIG_PATH):
        sys.exit(f"{CONFIG_PATH} already exists — not overwriting.")
    with open(CONFIG_PATH, "w") as f:
        json.dump(STARTER_CONFIG, f, indent=2)
    print(f"Wrote {CONFIG_PATH} with {len(STARTER_CONFIG['companies'])} seed companies.")
    print("Next: python eu_hunt.py check")


def cmd_check(args: argparse.Namespace) -> None:
    cfg = load_full_config()
    good: list[dict] = []
    dead: list[dict] = []
    for c in cfg.get("companies", []):
        if args.only_unverified and c.get("verified"):
            good.append(c)
            continue
        adapter = ADAPTERS.get(c.get("ats", ""))
        if not adapter:
            print(f"  ??  {c['name']:<28} unknown ats '{c.get('ats')}'")
            dead.append(c)
            continue
        try:
            jobs = adapter(c["name"], c["token"], c.get("region", ""))
            print(f"  OK  {c['name']:<28} {c['region']:<12} {c['ats']:<15} {len(jobs):>3} open")
            c["verified"] = True
            good.append(c)
        except Exception as e:  # noqa: BLE001
            print(f"  XX  {c['name']:<28} {c['region']:<12} {c['ats']:<15} {type(e).__name__}")
            dead.append(c)
        time.sleep(SLEEP_BETWEEN)

    print(f"\n{len(good)} live, {len(dead)} dead.")
    if args.prune:
        cfg["companies"] = good
        save_config(cfg)
        print(f"Pruned {len(dead)} entries from {CONFIG_PATH}.")
        if dead:
            path = os.path.join(HERE, "companies.dead.json")
            with open(path, "w") as f:
                json.dump(dead, f, indent=2)
            print(f"Dead entries kept in {path} — most just need the right token, "
                  f"not deletion. Re-add with `add`.")
    else:
        print("Re-run with --prune to remove the dead ones.")
    report_split(good, cfg.get("target_split", DEFAULT_SPLIT), "Board list")


def report_split(items: list[dict], target: dict[str, float], label: str) -> None:
    total = len(items) or 1
    counts: dict[str, int] = {}
    for c in items:
        counts[c.get("region", "Other")] = counts.get(c.get("region", "Other"), 0) + 1
    print(f"\n{label} vs target split")
    print(f"  {'Region':<14} {'have':>5} {'now':>7} {'target':>7} {'gap':>7}")
    for region in sorted(set(list(target) + list(counts))):
        have = counts.get(region, 0)
        now = have / total
        tgt = target.get(region, 0.0)
        gap = round((tgt - now) * total)
        arrow = f"{gap:+d}" if gap else "ok"
        print(f"  {region:<14} {have:>5} {now:>6.0%} {tgt:>7.0%} {arrow:>7}")


def cmd_add(args: argparse.Namespace) -> None:
    parsed = parse_careers_url(args.url)
    if not parsed:
        sys.exit("Could not recognise that URL. Supported hosts: boards.greenhouse.io, "
                 "jobs.lever.co, jobs.ashbyhq.com, apply.workable.com, *.recruitee.com, "
                 "jobs.smartrecruiters.com")
    ats, token = parsed
    cfg = load_full_config()
    for c in cfg["companies"]:
        if c["ats"] == ats and c["token"].lower() == token.lower():
            sys.exit(f"Already tracking {c['name']} ({ats}:{token}).")
    try:
        jobs = ADAPTERS[ats](args.name, token, args.region)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"{ats}:{token} did not respond ({type(e).__name__}) — check the URL.")
    cfg["companies"].append({"name": args.name, "ats": ats, "token": token,
                             "region": args.region, "verified": True})
    save_config(cfg)
    print(f"Added {args.name} — {ats}:{token} ({args.region}), {len(jobs)} open roles.")


def track(cfg: dict, name: str, ats: str, token: str, region: str) -> bool:
    """Append a company to the config if not already tracked. Returns True if added."""
    for c in cfg["companies"]:
        if c["ats"] == ats and c["token"].lower() == token.lower():
            return False
    cfg["companies"].append({"name": name, "ats": ats, "token": token,
                             "region": region, "verified": True})
    return True


def cmd_scout(args: argparse.Namespace) -> None:
    """Search open aggregators for roles at companies you are NOT yet tracking."""
    cfg = load_full_config()
    known_tokens = {(c["ats"], c["token"].lower()) for c in cfg["companies"]}
    known_names = {c["name"].lower() for c in cfg["companies"]}

    sources = args.sources or list(SCOUTS)
    found: list[Job] = []
    for name in sources:
        fn = SCOUTS.get(name)
        if not fn:
            print(f"[warn] unknown source '{name}'", file=sys.stderr)
            continue
        try:
            jobs = fn()
            print(f"  {name:<12} {len(jobs):>4} postings", file=sys.stderr)
            found.extend(jobs)
        except Exception as e:  # noqa: BLE001
            print(f"  {name:<12} FAILED {type(e).__name__}: {e}", file=sys.stderr)
        time.sleep(SLEEP_BETWEEN)

    scored = [score_job(j) for j in found]
    kept = [j for j in scored if j.score >= args.min_score]
    if args.in_region:
        kept = [j for j in kept if j.region != "Other"]
    if args.regions:
        wanted = {r.lower() for r in args.regions}
        kept = [j for j in kept if j.region.lower() in wanted]
    kept = [j for j in kept if j.company.lower() not in known_names]

    conn = db()
    new = upsert(conn, kept)
    new.sort(key=lambda j: -j.score)

    print(f"\nScouted {len(found)} postings — {len(kept)} on-lane — {len(new)} new.\n")
    promoted = 0
    for j in new:
        print(f"[{j.score:>2}] {j.company} — {j.title}")
        print(f"      {j.region} | {j.location or 'n/a'} | {j.url}")
        parsed = parse_careers_url(j.url)
        if args.promote and parsed and (parsed[0], parsed[1].lower()) not in known_tokens:
            if track(cfg, j.company, parsed[0], parsed[1], j.region):
                known_tokens.add((parsed[0], parsed[1].lower()))
                promoted += 1
                print(f"      -> tracking board {parsed[0]}:{parsed[1]}")
    if args.promote and promoted:
        save_config(cfg)
        print(f"\nAdded {promoted} new boards to {CONFIG_PATH}. "
              f"They are polled by `run` from now on.")
    elif args.promote:
        print("\nNo new ATS boards to promote — the rest link to aggregator pages.")


def find_board(name: str, region: str = "Other", pause: float = 0.25) -> tuple[str, str, int] | None:
    """Try slug variants across ATS platforms. Returns (ats, token, open_roles) or None."""
    for token in slug_variants(name):
        for ats in ("greenhouse", "lever", "ashby", "workable", "recruitee"):
            try:
                jobs = ADAPTERS[ats](name, token, region)
            except Exception:  # noqa: BLE001
                time.sleep(pause)
                continue
            if jobs:
                return ats, token, len(jobs)
            time.sleep(pause)
    return None


def cmd_guess(args: argparse.Namespace) -> None:
    """Given company names, find their ATS board by trying slug variants."""
    cfg = load_full_config()
    names = args.names
    if args.file:
        with open(args.file) as f:
            names += [line.strip() for line in f if line.strip()]
    added = 0
    for name in names:
        hit = find_board(name, args.region)
        if hit:
            ats, token, n = hit
            new = track(cfg, name, ats, token, args.region)
            added += new
            print(f"  OK  {name:<30} {ats}:{token} ({n} open){'  [added]' if new else '  [already tracked]'}")
        else:
            print(f"  --  {name:<30} no board found; check their careers page and use `add`")
    if added:
        save_config(cfg)
        print(f"\nAdded {added} companies to {CONFIG_PATH}.")


def cmd_audit(args: argparse.Namespace) -> None:
    """Which boards are dead weight, and which are carrying the pipeline."""
    cfg = load_full_config()
    conn = db()
    rows = {r["board_key"]: r for r in conn.execute("SELECT * FROM boards")}
    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)

    broken, silent, quiet, unscanned, live = [], [], [], [], []
    for c in cfg["companies"]:
        r = rows.get(f"{c['ats']}:{c['token']}")
        if not r or r["scans"] == 0:
            unscanned.append((c, None))
            continue
        if r["fails"] >= args.min_scans and r["fails"] == r["scans"]:
            broken.append((c, r))
        elif r["scans"] >= args.min_scans and r["onlane_total"] == 0:
            (silent if r["open_roles"] == 0 else quiet).append((c, r))
        else:
            last = r["last_onlane"]
            if last and datetime.fromisoformat(last) < cutoff:
                quiet.append((c, r))
            else:
                live.append((c, r))

    def show(label: str, items: list, note: str, limit: int = 15) -> None:
        if not items:
            return
        print(f"\n{label} ({len(items)}) — {note}")
        for c, r in items[:limit]:
            extra = ""
            if r:
                extra = f"scans={r['scans']} fails={r['fails']} open={r['open_roles']} onlane={r['onlane_total']}"
            print(f"  {c['name']:<28} {c['region']:<12} {c['ats']:<15} {extra}")
        if len(items) > limit:
            print(f"  ... and {len(items) - limit} more")

    show("BROKEN", broken, "failed every scan — wrong token, fix with `add` or drop")
    show("EMPTY", silent, "board responds but has posted nothing — hiring freeze, keep or drop")
    show("OFF-LANE", quiet, f"has roles but none matched your lane in {args.days}d")
    show("UNSCANNED", unscanned, "no data yet — run `run` first")
    print(f"\nLIVE: {len(live)} boards have produced on-lane roles recently.")

    if args.drop_broken and broken:
        keys = {f"{c['ats']}:{c['token']}" for c, _ in broken}
        cfg["companies"] = [c for c in cfg["companies"]
                            if f"{c['ats']}:{c['token']}" not in keys]
        save_config(cfg)
        print(f"\nDropped {len(keys)} broken boards.")
    print("\nTop producers:")
    for r in conn.execute("SELECT * FROM boards WHERE onlane_total>0 "
                          "ORDER BY onlane_total DESC LIMIT 10"):
        print(f"  {r['onlane_total']:>3}  {r['name']} ({r['region']})")


def cmd_drop(args: argparse.Namespace) -> None:
    cfg = load_full_config()
    before = len(cfg["companies"])
    needle = args.name.lower()
    kept = [c for c in cfg["companies"] if needle not in c["name"].lower()]
    removed = [c["name"] for c in cfg["companies"] if needle in c["name"].lower()]
    if not removed:
        sys.exit(f"No company matching '{args.name}'.")
    cfg["companies"] = kept
    save_config(cfg)
    print(f"Dropped {before - len(kept)}: {', '.join(removed)}")


def cmd_sync(args: argparse.Namespace) -> None:
    """Everything, unattended: repair -> discover -> scan -> prune -> report."""
    started = time.time()
    print(f"=== eu_hunt sync {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} ===")

    # ---- 1. repair broken boards -------------------------------------------
    cfg = load_full_config()
    conn = db()
    repaired = quarantined = 0
    for c in list(cfg["companies"]):
        adapter = ADAPTERS.get(c.get("ats", ""))
        alive = False
        if adapter:
            try:
                adapter(c["name"], c["token"], c.get("region", ""))
                alive = True
                c["verified"] = True
            except Exception:  # noqa: BLE001
                alive = False
        if alive:
            c.pop("fail_streak", None)
            continue
        hit = find_board(c["name"], c.get("region", "Other"))
        if hit and (hit[0], hit[1]) != (c["ats"], c["token"]):
            print(f"  repaired  {c['name']}: {c['ats']}:{c['token']} -> {hit[0]}:{hit[1]}")
            c["ats"], c["token"], c["verified"] = hit[0], hit[1], True
            c.pop("fail_streak", None)
            repaired += 1
        else:
            c["fail_streak"] = c.get("fail_streak", 0) + 1
            if c["fail_streak"] >= args.max_fail_streak:
                print(f"  dropped   {c['name']} (failed {c['fail_streak']} syncs, unrepairable)")
                cfg["companies"].remove(c)
                quarantined += 1
        time.sleep(SLEEP_BETWEEN)
    save_config(cfg)
    print(f"[1/5] repair: {repaired} fixed, {quarantined} dropped, "
          f"{len(cfg['companies'])} boards tracked")

    # ---- 2. discover new companies -----------------------------------------
    scout_args = argparse.Namespace(sources=None, min_score=args.min_score,
                                    in_region=True, regions=None, promote=True)
    try:
        cmd_scout(scout_args)
    except Exception as e:  # noqa: BLE001
        print(f"[warn] scout failed: {type(e).__name__}: {e}", file=sys.stderr)
    print("[2/5] discovery done")

    # ---- 3. scan every tracked board ---------------------------------------
    md = args.md or os.path.join(HERE, f"digest-{datetime.now().strftime('%Y-%m-%d')}.md")
    run_args = argparse.Namespace(min_score=args.min_score, md=md, verbose=False)
    cmd_run(run_args)
    print("[3/5] scan done")

    # ---- 4. prune dead weight ----------------------------------------------
    audit_args = argparse.Namespace(days=30, min_scans=args.min_scans,
                                    drop_broken=True)
    cmd_audit(audit_args)
    print("[4/5] audit done")

    # ---- 5. report ----------------------------------------------------------
    cmd_quota(argparse.Namespace(days=30))
    mins = (time.time() - started) / 60
    print(f"\n[5/5] sync complete in {mins:.1f} min. Digest: {md}")


TIMER_SERVICE = """[Unit]
Description=eu_hunt {label}

[Service]
Type=oneshot
WorkingDirectory={here}
ExecStart={python} {script} {cmd}
StandardOutput=append:{here}/eu_hunt.log
StandardError=append:{here}/eu_hunt.log
"""

TIMER_UNIT = """[Unit]
Description=eu_hunt {label} schedule

[Timer]
OnCalendar={oncalendar}
Persistent=true
RandomizedDelaySec=900

[Install]
WantedBy=timers.target
"""


def cmd_install_timer(args: argparse.Namespace) -> None:
    """Write systemd user units: daily scan + twice-weekly full sync."""
    unit_dir = os.path.expanduser("~/.config/systemd/user")
    os.makedirs(unit_dir, exist_ok=True)
    python = sys.executable or "/usr/bin/python3"
    script = os.path.abspath(__file__)

    plans = [
        ("scan", "daily scan", f"run --md {HERE}/digest-daily.md", "Mon..Fri 08:00"),
        ("sync", "full sync", "sync", args.sync_schedule),
    ]
    for slug, label, cmd, cal in plans:
        svc = os.path.join(unit_dir, f"eu-hunt-{slug}.service")
        tmr = os.path.join(unit_dir, f"eu-hunt-{slug}.timer")
        with open(svc, "w") as f:
            f.write(TIMER_SERVICE.format(label=label, here=HERE, python=python,
                                         script=script, cmd=cmd))
        with open(tmr, "w") as f:
            f.write(TIMER_UNIT.format(label=label, oncalendar=cal))
        print(f"  wrote {svc}")
        print(f"  wrote {tmr}")

    print("\nEnable with:")
    print("  systemctl --user daemon-reload")
    print("  systemctl --user enable --now eu-hunt-scan.timer eu-hunt-sync.timer")
    print("  systemctl --user list-timers 'eu-hunt*'")
    print(f"\nOutput is appended to {HERE}/eu_hunt.log")
    print("If the machine is a laptop that sleeps, also run:")
    print("  sudo loginctl enable-linger $USER")


def cmd_quota(args: argparse.Namespace) -> None:
    cfg = load_full_config()
    target = cfg.get("target_split", DEFAULT_SPLIT)
    report_split(cfg.get("companies", []), target, "Board list")

    conn = db()
    since = (datetime.now(timezone.utc) - timedelta(days=args.days)).isoformat()
    rows = conn.execute(
        "SELECT region FROM jobs WHERE status='applied' AND last_seen >= ?", (since,)
    ).fetchall()
    applied = [{"region": r["region"]} for r in rows]
    if applied:
        report_split(applied, target, f"Applications (last {args.days}d, n={len(applied)})")
    else:
        print(f"\nNo applications marked in the last {args.days} days. "
              f"Use `mark <company> applied` as you go, or this stays blind.")


def cmd_run(args: argparse.Namespace) -> None:
    conn = db()
    all_jobs: list[Job] = []
    for c in load_config():
        adapter = ADAPTERS.get(c.get("ats", ""))
        if not adapter:
            continue
        try:
            jobs = adapter(c["name"], c["token"], c.get("region", ""))
        except Exception as e:  # noqa: BLE001
            print(f"[warn] {c['name']}: {type(e).__name__}: {e}", file=sys.stderr)
            record_board(conn, c, error=f"{type(e).__name__}: {e}"[:200])
            continue
        scored = [score_job(j) for j in jobs]
        record_board(conn, c, open_roles=len(scored),
                     onlane=sum(1 for j in scored if j.score >= args.min_score))
        all_jobs.extend(scored)
        time.sleep(SLEEP_BETWEEN)

    kept = [j for j in all_jobs if j.score >= args.min_score]
    new = upsert(conn, kept)
    new.sort(key=lambda j: (-j.score, j.company))

    print(f"\nScanned {len(all_jobs)} postings — {len(kept)} above threshold — {len(new)} new since last run.\n")
    for j in new:
        age = j.age_days()
        age_s = f"{age:.0f}d" if age is not None else "?"
        flag = "  <<< APPLY TODAY" if age is not None and age <= 2 else ""
        print(f"[{j.score:>2}] {j.company} — {j.title}")
        print(f"      {j.location or 'n/a'} | posted {age_s} ago | {j.url}{flag}")
        if args.verbose:
            print(f"      {'; '.join(j.reasons)}")
    if args.md:
        write_markdown(new, args.md)
        print(f"\nDigest written to {args.md}")


def write_markdown(jobs: list[Job], path: str) -> None:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines = [f"# New roles — {today}", ""]
    if not jobs:
        lines.append("_Nothing new._")
    by_region: dict[str, list[Job]] = {}
    for j in jobs:
        by_region.setdefault(j.region or "Other", []).append(j)
    for region, items in sorted(by_region.items()):
        lines.append(f"## {region}")
        lines.append("")
        lines.append("| Score | Company | Role | Location | Age | Link |")
        lines.append("|---|---|---|---|---|---|")
        for j in items:
            age = j.age_days()
            lines.append(
                f"| {j.score} | {j.company} | {j.title} | {j.location or '—'} | "
                f"{f'{age:.0f}d' if age is not None else '—'} | [apply]({j.url}) |"
            )
        lines.append("")
    with open(path, "w") as f:
        f.write("\n".join(lines))


def cmd_list(args: argparse.Namespace) -> None:
    conn = db()
    since = (datetime.now(timezone.utc) - timedelta(days=args.days)).isoformat()
    rows = conn.execute(
        "SELECT * FROM jobs WHERE first_seen >= ? AND score >= ? ORDER BY score DESC, first_seen DESC",
        (since, args.min_score),
    ).fetchall()
    for r in rows:
        print(f"[{r['score']:>2}] {r['status']:<8} {r['company']} — {r['title']}")
        print(f"      {r['url']}")
    print(f"\n{len(rows)} roles in the last {args.days} days.")


def cmd_mark(args: argparse.Namespace) -> None:
    conn = db()
    cur = conn.execute("UPDATE jobs SET status=? WHERE key LIKE ?", (args.status, f"%{args.key}%"))
    conn.commit()
    print(f"Updated {cur.rowcount} row(s) to '{args.status}'.")


def cmd_export(args: argparse.Namespace) -> None:
    conn = db()
    rows = conn.execute("SELECT * FROM jobs ORDER BY first_seen DESC").fetchall()
    with open(args.path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(rows[0].keys() if rows else ["key"])
        for r in rows:
            w.writerow(list(r))
    print(f"Exported {len(rows)} rows to {args.path}")


def cmd_stats(_: argparse.Namespace) -> None:
    conn = db()
    total = conn.execute("SELECT COUNT(*) c FROM jobs").fetchone()["c"]
    print(f"Tracked roles: {total}")
    for row in conn.execute("SELECT status, COUNT(*) c FROM jobs GROUP BY status"):
        print(f"  {row['status']:<10} {row['c']}")
    print("\nBy region:")
    for row in conn.execute("SELECT region, COUNT(*) c FROM jobs GROUP BY region ORDER BY c DESC"):
        print(f"  {row['region'] or 'Other':<16} {row['c']}")
    week = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    n = conn.execute("SELECT COUNT(*) c FROM jobs WHERE first_seen>=?", (week,)).fetchone()["c"]
    print(f"\nNew in last 7 days: {n}")


# --------------------------------------------------------------------------

def main() -> None:
    p = argparse.ArgumentParser(description="Poll ATS job boards directly.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init").set_defaults(func=cmd_init)

    ck = sub.add_parser("check")
    ck.add_argument("--prune", action="store_true", help="delete dead entries from companies.json")
    ck.add_argument("--only-unverified", action="store_true", help="skip entries already verified")
    ck.set_defaults(func=cmd_check)

    a = sub.add_parser("add", help="add a company from its careers URL")
    a.add_argument("name")
    a.add_argument("url")
    a.add_argument("--region", default="Other")
    a.set_defaults(func=cmd_add)

    s = sub.add_parser("scout", help="find roles at companies not yet in companies.json")
    s.add_argument("--sources", nargs="*", choices=list(SCOUTS),
                   help="default: all (arbeitnow remotive himalayas remoteok hn)")
    s.add_argument("--min-score", type=int, default=DEFAULT_MIN_SCORE)
    s.add_argument("--in-region", action="store_true",
                   help="drop postings with no Europe/target-region/global-remote signal")
    s.add_argument("--regions", nargs="*",
                   help="keep only these regions, e.g. --regions UK Nordics Baltics")
    s.add_argument("--promote", action="store_true",
                   help="auto-add discovered ATS boards to companies.json")
    s.set_defaults(func=cmd_scout)

    g = sub.add_parser("guess", help="find a company's ATS board by trying slug variants")
    g.add_argument("names", nargs="*")
    g.add_argument("--file", help="newline-separated company names (e.g. from a funding round list)")
    g.add_argument("--region", default="Other")
    g.set_defaults(func=cmd_guess)

    sy = sub.add_parser("sync", help="unattended: repair, discover, scan, prune, report")
    sy.add_argument("--min-score", type=int, default=DEFAULT_MIN_SCORE)
    sy.add_argument("--md", help="digest path (default: digest-YYYY-MM-DD.md)")
    sy.add_argument("--max-fail-streak", type=int, default=3,
                    help="drop a board after this many unrepairable syncs")
    sy.add_argument("--min-scans", type=int, default=3)
    sy.set_defaults(func=cmd_sync)

    it = sub.add_parser("install-timer", help="write systemd user timers")
    it.add_argument("--sync-schedule", default="Mon,Thu 07:00",
                    help="systemd OnCalendar for the twice-weekly sync")
    it.set_defaults(func=cmd_install_timer)

    au = sub.add_parser("audit", help="find dead, empty, and off-lane boards")
    au.add_argument("--days", type=int, default=30, help="'quiet' window")
    au.add_argument("--min-scans", type=int, default=3,
                    help="ignore boards scanned fewer times than this")
    au.add_argument("--drop-broken", action="store_true",
                    help="remove boards that failed every scan")
    au.set_defaults(func=cmd_audit)

    d = sub.add_parser("drop", help="remove a company by name substring")
    d.add_argument("name")
    d.set_defaults(func=cmd_drop)

    q = sub.add_parser("quota", help="region split of the board list and your applications")
    q.add_argument("--days", type=int, default=30)
    q.set_defaults(func=cmd_quota)

    r = sub.add_parser("run")
    r.add_argument("--min-score", type=int, default=DEFAULT_MIN_SCORE)
    r.add_argument("--md", help="write a markdown digest to this path")
    r.add_argument("-v", "--verbose", action="store_true", help="show scoring reasons")
    r.set_defaults(func=cmd_run)

    l = sub.add_parser("list")
    l.add_argument("--days", type=int, default=7)
    l.add_argument("--min-score", type=int, default=DEFAULT_MIN_SCORE)
    l.set_defaults(func=cmd_list)

    m = sub.add_parser("mark")
    m.add_argument("key", help="substring of the job key, e.g. the company name")
    m.add_argument("status", choices=["new", "applied", "skipped", "closed"])
    m.set_defaults(func=cmd_mark)

    e = sub.add_parser("export")
    e.add_argument("path", nargs="?", default="jobs.csv")
    e.set_defaults(func=cmd_export)

    sub.add_parser("stats").set_defaults(func=cmd_stats)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
