#!/usr/bin/env python3
"""Deterministic helpers for the /hunt skill (stdlib only).

The skill (the model) does the judgment work: reading employer postings, opening
forms in a browser, and writing to Notion. This script does everything that
should be repeatable and cheap: fetching feeds, extracting links, canonical URLs
and requisition IDs, deduplication, an eligibility pre-check, the per-run plan,
the retry-safe ledger, and the two outputs.

Commands (all JSON in, JSON out):
  fetch      --run DIR                       fetch Simplify README + DC sitemap, list DC issues to read
  extract    simplify FILE | dc FILE...       turn a source into candidate listings
  prefilter  --config C [overrides] FILE      drop listings that cannot match the search
  canon      URL...                           canonical URL, employer, requisition ID, dedupe keys
  dedupe     --tracker T [--ledger L] FILE    merge feeds, match the tracker and ledger
  eligibility [--config C] FILE|-             classify posting text: term and degree/graduation rules
  plan       --config C --tracker T --verified V [--ledger L] [--save-only] --run-id R
  ledger     creating|created|seen ...        record progress so retries stay idempotent
  posting    --candidates C --out DIR [--limit N] [--source simplify]   read postings via ATS APIs
  report     --plan P [--ledger L] [--tracker T] [--save-only]   summary + structured results
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PRIVATE = os.path.join(ROOT, ".private", "hunt")
DEFAULT_CONFIG = os.path.join(PRIVATE, "config.json")
EXAMPLE_CONFIG = os.path.join(os.path.dirname(__file__), "config.example.json")
DEFAULT_LEDGER = os.path.join(PRIVATE, "ledger.json")

SIMPLIFY_RAW = "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/README.md"
SIMPLIFY_PAGE = "https://github.com/SimplifyJobs/Summer2027-Internships/blob/dev/README.md"
DC_SITEMAP = "https://directconsideration.com/sitemap.xml"

SECTION_IDS = {
    "software engineering": "swe",
    "product management": "pm",
    "data science": "data",
    "quantitative finance": "quant",
    "hardware engineering": "hardware",
}
HEALTH_WORDS = r"health|medic|clinic|bio|pharma|hospital|patient|genom|therap|care\b|diagnos|life ?science|drug|oncolog|neuro"
DATA_WORDS = r"\bdata\b|analytics|machine learning|\bml\b|\bai\b|scientist|statistic"
SWE_WORDS = r"software|engineer|developer|full[- ]?stack|backend|front[- ]?end|platform|infrastructure|mobile"


# ---------------------------------------------------------------- utilities
def load_json(path, default=None):
    if path and os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def dump_json(obj, path=None):
    text = json.dumps(obj, indent=2, ensure_ascii=False)
    if path:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.write(text + "\n")
        os.replace(tmp, path)
    else:
        print(text)


def load_config(path=None):
    path = path or (DEFAULT_CONFIG if os.path.exists(DEFAULT_CONFIG) else EXAMPLE_CONFIG)
    cfg = load_json(path)
    if cfg is None:
        sys.exit(f"config not found: {path}")
    return cfg


def curl(url, out):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    r = subprocess.run(
        ["curl", "-sSL", "--max-time", "60", "-o", out, "-w", "%{http_code}", url],
        capture_output=True, text=True,
    )
    return int(r.stdout or 0)


def strip_tags(s):
    s = re.sub(r"<br\s*/?>", "; ", s)
    s = re.sub(r"<summary>.*?</summary>", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def slug(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def norm_name(s):
    s = html.unescape(s or "").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


# ---------------------------------------------------- canonical URLs and IDs
DROP_PARAMS = re.compile(r"^(utm_.*|ref|refid|source|src|gh_src|lever-source.*|trk|referrer|_ga|mode|codes)$", re.I)
KEEP_PARAMS = re.compile(r"^(gh_jid|jid|job|jobid|job_id|id|req|reqid|pid|token)$", re.I)
APPLY_SUFFIX = re.compile(r"/(apply(/.*)?|application|applynow|autofillwithresume)$", re.I)
LOCALE_SEG = re.compile(r"^[a-z]{2}(-[A-Za-z]{2})?$")


def registrable_label(host):
    parts = host.split(".")
    if len(parts) >= 2:
        return parts[-2] if parts[-2] not in ("co", "com") or len(parts) < 3 else parts[-3]
    return host


def canon(url):
    """Return {url, canonical, employer, req_id, ats, keys} for an application URL."""
    if not url or not re.match(r"https?://", url.strip()):
        return {"url": url, "canonical": None, "employer": None, "req_id": None, "ats": None, "keys": []}
    u = urllib.parse.urlsplit(url.strip())
    host = u.hostname.lower().removeprefix("www.")
    path = urllib.parse.unquote(u.path)
    params = urllib.parse.parse_qsl(u.query, keep_blank_values=False)
    kept = [(k, v) for k, v in params if KEEP_PARAMS.match(k) and not DROP_PARAMS.match(k)]
    segs = [s for s in path.split("/") if s]
    ats, employer, req = None, None, None

    if "myworkdayjobs.com" in host:
        ats, employer = "workday", host.split(".")[0]
        segs = [s for s in segs if not LOCALE_SEG.match(s)]
        path = "/" + "/".join(segs)
        path = APPLY_SUFFIX.sub("", path)
        m = re.search(r"_((?:J?R|REQ|R-)?[-]?\d[\w-]*)$", path)
        req = m.group(1) if m else None
    elif host.endswith("greenhouse.io"):
        ats = "greenhouse"
        m = re.search(r"/([^/]+)/jobs/(\d+)", path)
        if m:
            employer, req = m.group(1), m.group(2)
        req = req or dict(params).get("gh_jid") or dict(params).get("token")
        employer = employer or dict(params).get("for")
    elif host == "jobs.lever.co":
        ats = "lever"
        if len(segs) >= 2:
            employer, req = segs[0], segs[1]
        path = "/" + "/".join(segs[:2])
    elif host == "jobs.ashbyhq.com":
        ats = "ashby"
        if len(segs) >= 2:
            employer, req = segs[0], segs[1]
        path = "/" + "/".join(segs[:2])
    elif host == "jobs.smartrecruiters.com":
        ats = "smartrecruiters"
        if len(segs) >= 2:
            employer = segs[0]
            m = re.match(r"(\d+)", segs[1])
            req = m.group(1) if m else segs[1]
    elif host.endswith("icims.com"):
        ats = "icims"
        employer = host.split(".")[0].removeprefix("careers-").removeprefix("jobs-")
        m = re.search(r"/jobs/(\d+)", path)
        req = m.group(1) if m else None
    elif host.endswith("bamboohr.com"):
        ats, employer = "bamboohr", host.split(".")[0]
        m = re.search(r"/careers/(\d+)", path)
        req = m.group(1) if m else None
    elif host == "amazon.jobs":
        ats, employer = "amazon", "amazon"
        m = re.search(r"/jobs/(\d+)", path)
        req = m.group(1) if m else None
    elif host == "metacareers.com":
        ats, employer = "meta", "meta"
        m = re.search(r"/(\d{6,})", path)
        req = m.group(1) if m else None

    if employer is None:
        employer = registrable_label(host)
    if req is None:
        gh = dict(params).get("gh_jid")
        if gh:
            ats, req = ats or "greenhouse", gh
        else:
            m = re.search(r"(?:^|[/_-])((?:J?R|REQ)[-_]?\d{3,}|\d{5,})(?:[/_-]|$)", path, re.I)
            req = m.group(1) if m else None

    path = APPLY_SUFFIX.sub("", path).rstrip("/") or "/"
    query = urllib.parse.urlencode(sorted(kept))
    canonical = f"https://{host}{path}" + (f"?{query}" if query else "")
    emp = slug(employer)
    keys = []
    if req:
        keys.append(f"req:{emp}:{req.lower()}")
    keys.append(f"url:{canonical.lower()}")
    return {"url": url, "canonical": canonical, "employer": emp, "req_id": req, "ats": ats, "keys": keys}


def candidate_keys(c):
    info = canon(c.get("apply_url"))
    keys = list(info["keys"])
    if info["req_id"] and c.get("company"):
        k = f"req:{slug(c['company'])}:{info['req_id'].lower()}"
        if k not in keys:
            keys.insert(1, k)
    return info, keys


# ---------------------------------------------------------------- extractors
def extract_simplify(text):
    out = []
    sections = re.split(r"^## ", text, flags=re.M)
    for sec in sections[1:]:
        header = sec.split("\n", 1)[0]
        sid = next((v for k, v in SECTION_IDS.items() if k in header.lower()), None)
        if not sid:
            continue
        company = None
        for row in re.findall(r"<tr>(.*?)</tr>", sec, flags=re.S):
            cells = re.findall(r"<td>(.*?)</td>", row, flags=re.S)
            if len(cells) < 4:
                continue
            ctext = strip_tags(cells[0])
            if ctext != "↳":
                company = ctext
            company_clean = re.sub(r"[🔥🛂🇺🇸🎓🔒]", "", company or "").strip()
            role = strip_tags(cells[1])
            loc = strip_tags(cells[2])
            app = cells[3]
            apply_m = re.search(r'<a href="([^"]+)"[^>]*>\s*<img[^>]*alt="Apply"', app)
            simp_m = re.search(r'href="(https://simplify\.jobs/p/[^"?]+)', app)
            flags = [f for f, ch in (("faang", "🔥"), ("no_sponsorship", "🛂"), ("us_citizenship", "🇺🇸"),
                                     ("advanced_degree", "🎓"), ("closed", "🔒")) if ch in row]
            out.append({
                "company": company_clean,
                "title": re.sub(r"[🔥🛂🇺🇸🎓🔒]", "", role).strip(),
                "location": loc,
                "apply_url": apply_m.group(1) if apply_m else None,
                "section": sid,
                "flags": flags,
                "age": strip_tags(cells[4]) if len(cells) > 4 else None,
                "sources": [{"name": "Simplify Summer 2027",
                             "url": simp_m.group(1) if simp_m else SIMPLIFY_PAGE}],
            })
    return out


def extract_dc(issue):
    out = []
    for it in issue.get("items", []):
        lt = it.get("link_text", "")
        m = re.match(r"Apply (?:to|at)\s+(.+?)\s*→?$", lt)
        company = m.group(1).strip() if m else None
        heading = it.get("heading", "")
        if not company:
            emp = canon(it.get("url"))["employer"] or ""
            words, acc = heading.split(), ""
            for i, w in enumerate(words):
                acc += slug(w)
                if acc == emp:
                    company = " ".join(words[: i + 1])
                    break
                if not emp.startswith(acc):
                    break
            company = company or emp.title()
        out.append({
            "company": company,
            "title": heading,
            "location": it.get("blurb", ""),
            "apply_url": it.get("url"),
            "section": None,
            "cohort": it.get("cohort", ""),
            "blurb": it.get("blurb", ""),
            "link_text": lt,
            "flags": [],
            "sources": [{"name": issue.get("title") or "Direct Consideration", "url": issue.get("issue_url")}],
        })
    return out


# ---------------------------------------------------------------- prefilter
LOC_PATTERNS = {
    "NY": r"\bNYC\b|New York|\bNY\b|Brooklyn|Manhattan",
    "CA": r"\bCA\b|California|\bSF\b|San Francisco|(?<!USA )(?<!US )\bLA\b(?!\s+[A-Z][a-z]+ City)|Los Angeles|San Jose|Santa Clara|Sunnyvale|Mountain View|Palo Alto|Menlo Park|Cupertino|San Diego|Irvine|Oakland|Berkeley|Redwood City|San Mateo|Foster City|South San Francisco|Pasadena|Santa Monica|Emeryville",
    "remote-us": r"Remote(?! in Canada)(?! - Canada)|Remote in USA|United States - Remote|US Remote",
}


def location_status(text, wanted, freeform=False):
    if not text or not text.strip():
        return "missing"
    hits = [k for k in wanted if re.search(LOC_PATTERNS.get(k, re.escape(k)), text, re.I)]
    if hits:
        return "match"
    if freeform and not re.search(r"\b(?:in|based in|located in|on-site in|onsite in|hybrid in|remote in|at their)\s+(?:the\s+)?[A-Z][a-z]", text):
        return "missing"
    us = r"\b(?:United States(?: of America)?|U\.S\.A?\.?|USA|US)\b"
    if re.search(us, text) and not re.sub(us + r"|[\s,;/()-]|remote|anywhere|in the", "", text, flags=re.I):
        return "missing"  # only says "US"; the posting must say where
    return "mismatch"


def focus_match(c, focus):
    hay = f"{c.get('company','')} {c.get('title','')} {c.get('blurb','')}"
    sec = c.get("section")
    ok = []
    if "swe" in focus and (sec == "swe" or (sec is None and re.search(SWE_WORDS, hay, re.I))):
        ok.append("swe")
    if "data" in focus and (sec == "data" or re.search(DATA_WORDS, c.get("title", ""), re.I)):
        ok.append("data")
    if "health" in focus and re.search(HEALTH_WORDS, hay, re.I):
        ok.append("health")
    for kw in focus:
        if kw not in ("swe", "data", "health") and re.search(re.escape(kw), hay, re.I):
            ok.append(kw)
    return ok


def prefilter(cands, cfg):
    term = cfg["term"]
    year = str(term["year"])
    kept, dropped = [], []
    for c in cands:
        why = []
        title = c.get("title", "")
        cohort = c.get("cohort", "")
        if "closed" in c.get("flags", []):
            why.append("closed on source")
        if "advanced_degree" in c.get("flags", []):
            why.append("advanced degree required (source flag)")
        if re.search(r"phd|doctoral", cohort, re.I) or (
                re.search(r"new grad|full[- ]time", cohort, re.I) and not re.search(r"intern", cohort, re.I)):
            why.append(f"cohort: {cohort}")
        if c["section"] is None and not re.search(r"intern|co-?op", f"{title} {cohort}", re.I):
            why.append("not an internship")
        years = set(re.findall(r"\b20\d\d\b", f"{title} {c.get('blurb','')}"))
        if years and year not in years:
            why.append(f"term year {sorted(years)}")
        if re.search(r"\b(fall|spring|winter)\b", title, re.I) and not re.search(r"summer", title, re.I):
            why.append("not a summer term")
        loc = location_status(c.get("location", ""), cfg["locations"], freeform=c.get("section") is None)
        if loc == "mismatch":
            why.append(f"location: {c.get('location')}")
        c["location_status"] = loc
        fm = focus_match(c, cfg["focus"])
        if not fm:
            why.append("outside focus")
        c["focus"] = fm
        (dropped if why else kept).append({**c, "drop_reasons": why} if why else c)
    return {"kept": kept, "dropped": dropped}


# ------------------------------------------------------------------ tracker
def page_id_from(url):
    m = re.search(r"([0-9a-f]{32})", (url or "").replace("-", ""))
    if not m:
        return url
    h = m.group(1)
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def index_tracker(rows):
    """rows: [{url, Name, Link, Status, Stage, applied}] from the Notion data source."""
    by_key, no_link = {}, []
    for r in rows or []:
        pid = page_id_from(r.get("url") or r.get("page_id"))
        info = canon(r.get("Link"))
        row = {**r, "page_id": pid}
        if info["canonical"]:
            for k in info["keys"]:
                by_key.setdefault(k, row)
        else:
            no_link.append(row)
        for k in r.get("hunt_keys") or []:
            by_key.setdefault(k, row)
    return by_key, no_link


def name_match(c, no_link_rows):
    cn = norm_name(c.get("company"))
    tn = set(norm_name(c.get("title")).split()) - {"intern", "internship", "summer", "2027", "the", "and"}
    for r in no_link_rows:
        rn = norm_name(r.get("Name"))
        if cn and cn in rn and tn and tn <= set(rn.split()):
            return r
    return None


# ------------------------------------------------------------------- ledger
def load_ledger(path):
    return load_json(path, {"version": 1, "jobs": {}, "dc_issues": {}})


def ledger_find(ledger, keys):
    for jk, e in ledger["jobs"].items():
        if set(keys) & set(e.get("keys", [])):
            return jk, e
    return None, None


def dedupe(cands, tracker_rows, ledger):
    by_key, no_link = index_tracker(tracker_rows)
    merged = []
    key_to_idx = {}
    for c in cands:
        info, keys = candidate_keys(c)
        c = {**c, "canonical_url": info["canonical"], "employer": info["employer"],
             "req_id": info["req_id"], "ats": info["ats"], "keys": keys}
        hit = next((key_to_idx[k] for k in keys if k in key_to_idx), None)
        if hit is not None:
            m = merged[hit]
            for s in c["sources"]:
                if s not in m["sources"]:
                    m["sources"].append(s)
            for k in keys:
                if k not in m["keys"]:
                    m["keys"].append(k)
                key_to_idx[k] = hit
            m["merged_from"] = m.get("merged_from", 1) + 1
            continue
        key_to_idx.update({k: len(merged) for k in keys})
        merged.append(c)

    def age_days(c):
        m = re.match(r"(\d+)\s*(d|w|mo|y)", (c.get("age") or "0d").strip())
        return int(m.group(1)) * {"d": 1, "w": 7, "mo": 30, "y": 365}[m.group(2)] if m else 0

    merged.sort(key=age_days)  # newest first, so capped runs verify recent postings first
    for c in merged:
        c["job_key"] = c["keys"][0]
        trow = next((by_key[k] for k in c["keys"] if k in by_key), None)
        via = "req" if trow and any(k.startswith("req:") and k in by_key for k in c["keys"]) else ("url" if trow else None)
        if not trow:
            trow = name_match(c, no_link)
            via = "name" if trow else None
        jk, entry = ledger_find(ledger, c["keys"])
        if entry:
            c["job_key"] = jk
        match = {"kind": "none", "page_id": None, "origin": None, "via": via}
        if trow:
            hunt_made = bool(entry) and (entry.get("page_id") in (None, trow["page_id"]))
            match = {"kind": "tracker", "page_id": trow["page_id"], "via": via,
                     "origin": "hunt" if hunt_made else "manual",
                     "row": {k: trow.get(k) for k in ("Name", "Link", "Status", "Stage", "applied")}}
        elif entry and entry.get("page_id"):
            match = {"kind": "ledger", "page_id": entry["page_id"], "origin": "hunt", "via": "ledger"}
        elif entry:
            match = {"kind": "ledger-pending", "page_id": None, "origin": "hunt", "via": "ledger"}
        c["match"] = match
    return merged


# -------------------------------------------------------------- eligibility
GRAD_RE = re.compile(
    r"(?:graduat\w*|class of|expected (?:graduation|to graduate)|degree (?:completion|conferral)|conferral date|expected conferral)"
    r"[^.\n;]{0,90}?\b(20\d\d)\b(?:[^.\n;]{0,50}?\b(20\d\d)\b)?", re.I)
STANDING_RE = re.compile(r"rising\s+((?:(?:sophomore|junior|senior)s?(?:\s*(?:,|or|and|/)\s*)?)+)", re.I)
FINAL_RE = re.compile(r"\b(final[- ]year|penultimate[- ]year|last year of (?:your|their) (?:degree|studies))\b", re.I)
ADV_RE = re.compile(r"(?:pursuing|enrolled in|candidate for|working towards?)[^.\n]{0,40}?\b(master['’]?s|m\.s\.|ph\.?d|doctoral|mba)\b", re.I)
PHD_ONLY_RE = re.compile(r"\bph\.?d\.?\s+(?:students?|candidates?|interns?)\b", re.I)
OPEN_RE = re.compile(
    r"undergraduate|bachelor['’]?s|\bB\.?S\.?\b(?!/)|BS/MS|all class (?:years|levels)|any (?:class )?year|"
    r"freshm[ae]n|first[- ]year|sophomores?|currently enrolled|pursuing a (?:bachelor|degree|university)|"
    r"college students|university students|enrolled in an? (?:accredited )?(?:college|university|degree)", re.I)
TERM_RE = re.compile(r"\b(summer|fall|spring|winter)\b[^.\n]{0,30}?\b(20\d\d)\b|\b(20\d\d)\b[^.\n]{0,12}?\b(summer|fall|spring|winter)\b", re.I)


def quote(text, m, pad=60):
    s, e = max(0, m.start() - pad), min(len(text), m.end() + pad)
    return " ".join(text[s:e].split())


def classify(text, cfg):
    text = text or ""
    grad_year = int(cfg["student"]["graduation"][:4])
    standing = cfg["student"]["standing_during_term"].split()[-1].lower()  # e.g. "junior"
    ev, oks = [], []

    for m in GRAD_RE.finditer(text):
        y1, y2 = int(m.group(1)), int(m.group(2)) if m.group(2) else None
        seg = m.group(0).lower()
        if y2:
            ok = min(y1, y2) <= grad_year <= max(y1, y2)
        elif re.search(r"\bby\b|before|no later than|prior to", seg):
            ok = grad_year <= y1
        elif re.search(r"\bafter\b|or later", seg):
            ok = grad_year >= y1
        else:
            ok = grad_year == y1
        ev.append({"kind": "graduation", "quote": quote(text, m), "kyra_ok": ok})
        oks.append(ok)
    for m in STANDING_RE.finditer(text):
        listed = re.findall(r"sophomore|junior|senior", m.group(1).lower())
        ok = standing in listed
        ev.append({"kind": "class standing", "quote": quote(text, m), "kyra_ok": ok})
        oks.append(ok)
    for m in FINAL_RE.finditer(text):
        ev.append({"kind": "class standing", "quote": quote(text, m), "kyra_ok": False})
        oks.append(False)
    for rx in (ADV_RE, PHD_ONLY_RE):
        for m in rx.finditer(text):
            near = text[max(0, m.start() - 80): m.end() + 80]
            if re.search(r"bachelor|undergraduate|\bBS\b|B\.S\.", near, re.I):
                continue  # bachelor's listed alongside: an open statement, not a restriction
            ev.append({"kind": "degree level", "quote": quote(text, m), "kyra_ok": False})
            oks.append(False)
    opens = [{"kind": "open statement", "quote": quote(text, m)} for m in OPEN_RE.finditer(text)][:3]

    if oks:
        status = "restricted"
        kyra_ok = False if False in oks else True
    elif opens:
        status, kyra_ok = "open", True
    else:
        status, kyra_ok = "missing", None

    want = (cfg["term"]["season"].lower(), int(cfg["term"]["year"]))
    terms = []
    for m in TERM_RE.finditer(text):
        season = (m.group(1) or m.group(4)).lower()
        year = int(m.group(2) or m.group(3))
        terms.append({"season": season, "year": year, "quote": quote(text, m, 40)})
    if any((t["season"], t["year"]) == want for t in terms):
        term = {"status": "match", "quote": next(t["quote"] for t in terms if (t["season"], t["year"]) == want)}
    elif terms:
        term = {"status": "mismatch", "quote": terms[0]["quote"]}
    else:
        term = {"status": "missing", "quote": None}

    return {"status": status, "kyra_ok": kyra_ok, "evidence": ev + opens, "term": term}


# --------------------------------------------------------------------- plan
def decide(v, cfg):
    """v: a verified record. Returns (decision, reasons)."""
    skip, review, good = [], [], []
    term = (v.get("term") or {}).get("status", "missing")
    loc = (v.get("location") or {}).get("status", "missing")
    opn = (v.get("open") or {}).get("status", "unknown")
    elig = v.get("eligibility") or {"status": "missing", "kyra_ok": None}

    {"match": good, "mismatch": skip, "missing": review}[term].append(f"term {term}")
    {"match": good, "mismatch": skip, "missing": review}[loc].append(f"location {loc}")
    if (v.get("location") or {}).get("remote_restriction"):
        review.append("remote restriction: " + v["location"]["remote_restriction"])
    {"open": good, "closed": skip, "unknown": review}.get(opn, review).append(f"application {opn}")
    if elig.get("kyra_ok") is False:
        skip.append(f"eligibility {elig['status']}: excludes May {cfg['student']['graduation'][:4]} graduate")
    elif elig.get("kyra_ok") is True:
        good.append(f"eligibility {elig['status']}")
    else:
        review.append("eligibility not stated")
    grad_year = int(cfg["student"]["graduation"][:4])
    for q in v.get("questions") or []:
        qt = q.get("text", "")
        if re.search(r"graduat|class of|full[- ]time (?:role|position|employment|job|offer|opportunit)|expected (?:graduation|to graduate)", qt, re.I):
            early = [y for y in map(int, re.findall(r"\b(20\d\d)\b", qt)) if y < grad_year]
            if early:
                review.append(f"application question implies graduating by {min(early)}: \"{qt[:120]}\"")
    if v.get("citizenship_required") and cfg["student"].get("us_citizen") is not True:
        review.append("requires U.S. citizenship; citizenship not set in config")
    if not v.get("focus"):
        skip.append("outside focus")
    skip += v.get("skip_reasons") or []      # judgment calls recorded during verification
    review += v.get("review_reasons") or []
    skip, review = list(dict.fromkeys(skip)), list(dict.fromkeys(review))
    if skip:
        return "skip", skip
    if review:
        return "review", review
    return "qualified", good


def make_plan(verified, tracker_rows, ledger, cfg, save_only, run_id):
    deduped = {c["job_key"]: c for c in dedupe(verified, tracker_rows, ledger)}
    entries = []
    for c in deduped.values():
        m = c["match"]
        led = ledger["jobs"].get(c["job_key"]) or {}
        if c.get("verified") is not True and m.get("origin") == "hunt" and led.get("decision"):
            decision, reasons = led["decision"], led.get("reasons", [])  # saved earlier; not re-read
        elif c.get("verified") is not True and m.get("origin") == "manual":
            decision, reasons = "existing", ["saved manually; not re-checked"]
        elif c.get("verified") is not True:
            decision, reasons = "review", ["posting not verified this run"]
        else:
            decision, reasons = decide(c, cfg)
        if m["kind"] == "tracker" and m["origin"] == "manual":
            action = "none"
            note = "already in tracker (saved manually)" if m["via"] != "name" else "possible match to a tracker row without a link"
        elif m["kind"] in ("tracker", "ledger"):
            action, note = "reuse", "already saved by /hunt"
        elif decision == "skip" or c.get("verified") is not True:
            action, note = "none", "not saved" if decision == "skip" else "not verified; left for the next run"
        else:
            action, note = "create", "new row"
        entries.append({
            "job_key": c["job_key"], "keys": c["keys"], "company": c.get("company"), "title": c.get("title"),
            "apply_url": c.get("canonical_url") or c.get("apply_url"), "posting_url": c.get("posting_url"),
            "req_id": c.get("req_id"), "sources": c.get("sources", []), "decision": decision,
            "reasons": reasons, "action": action, "note": note, "match": m,
            "deadline": c.get("deadline"), "summary": c.get("summary"),
            "handoff_allowed": decision == "qualified" and not save_only and m.get("origin") != "manual",
        })
    return {"run_id": run_id, "mode": "save-only" if save_only else "normal", "created_at": now(), "entries": entries}


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------- report
def untouched(row):
    return (row or {}).get("Status") in (None, "Inbox") and not (row or {}).get("Stage") and not (row or {}).get("applied")


def report(plan, ledger, tracker_rows, save_only):
    by_pid = {page_id_from(r.get("url")): r for r in tracker_rows or []}
    handoffs, saved, review, existing, skipped, pending = [], [], [], [], [], []
    for e in plan["entries"]:
        led = ledger["jobs"].get(e["job_key"]) or ledger_find(ledger, e["keys"])[1] or {}
        pid = e["match"].get("page_id") or led.get("page_id")
        item = {"company": e["company"], "title": e["title"], "decision": e["decision"],
                "reasons": e["reasons"], "notion_page_id": pid, "employer_url": e["apply_url"],
                "job_id": e["req_id"] or e["apply_url"], "sources": [s["url"] for s in e["sources"]]}
        if e["action"] == "create" and not pid:
            pending.append(item)
            continue
        if e["decision"] == "skip":
            skipped.append(item)
        elif e["match"].get("origin") == "manual":
            existing.append(item)
        elif e["decision"] == "review":
            review.append(item)
        else:
            saved.append(item)
        row = by_pid.get(pid)
        if (e["decision"] == "qualified" and not save_only and e["match"].get("origin") != "manual"
                and led.get("origin") == "hunt" and led.get("handoff_allowed", True) and pid
                and (row is None or untouched(row))):
            handoffs.append({
                "notion_page_id": pid,
                "employer_url": e["apply_url"],
                "job_id": f"{canon(e['apply_url'])['employer']}:{e['req_id']}" if e["req_id"] else e["apply_url"],
                "company": e["company"],
                "role": e["title"],
                "reason": "; ".join(e["reasons"]),
            })
    results = {
        "run_id": plan["run_id"], "mode": "save-only" if save_only else plan["mode"], "generated_at": now(),
        "counts": {"qualified_saved": len(saved), "review_saved": len(review), "already_tracked": len(existing),
                   "skipped": len(skipped), "pending": len(pending), "handoffs": len(handoffs)},
        "handoffs": [] if save_only else handoffs,
        "saved": saved, "review": review, "already_tracked": existing, "skipped": skipped, "pending": pending,
    }
    lines = [f"/hunt {results['mode']} run {plan['run_id']}: "
             f"{len(saved)} qualified, {len(review)} need review, {len(existing)} already tracked, "
             f"{len(skipped)} skipped, {len(results['handoffs'])} handoffs."]
    for i in saved:
        lines.append(f"- Saved: {i['company']} {i['title']}")
    for i in review:
        lines.append(f"- Review: {i['company']} {i['title']} ({'; '.join(r for r in i['reasons'] if 'match' not in r)})")
    if pending:
        lines.append(f"- {len(pending)} rows were planned but not saved yet; rerun to finish.")
    return results, "\n".join(lines)


# ------------------------------------------------------------ posting fetch
def http_json(url, data=None):
    args = ["curl", "-sSL", "--max-time", "40", "-A", "Mozilla/5.0 (Macintosh)", "-w", "\n%{http_code}"]
    if data is not None:
        args += ["-H", "Content-Type: application/json", "--data-binary", json.dumps(data)]
    r = subprocess.run(args + [url], capture_output=True, text=True)
    body, _, code = r.stdout.rpartition("\n")
    try:
        return int(code or 0), json.loads(body) if body.strip().startswith(("{", "[")) else body
    except ValueError:
        return int(code or 0), body


def html_text(h):
    h = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", h or "", flags=re.S | re.I)
    h = re.sub(r"<br\s*/?>|</p>|</li>|</div>|</h\d>", "\n", h, flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", h))
    return "\n".join(" ".join(line.split()) for line in t.splitlines() if line.strip())


def fetch_posting(url):
    """Read a posting through the ATS's public API when there is one.
    Returns {ats, status, open, title, location, text, questions, questions_note, posting_url}."""
    info = canon(url)
    ats, emp, req, can = info["ats"], info["employer"], info["req_id"], info["canonical"]
    out = {"url": url, "canonical": can, "ats": ats, "employer": emp, "req_id": req, "status": None, "open": "unknown",
           "title": None, "location": None, "text": "", "questions": None, "questions_note": None, "posting_url": can}
    u = urllib.parse.urlsplit(url)
    try:
        if ats == "greenhouse" or "gh_jid=" in url:
            org = emp
            m = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([^/?&]+)", url)
            if m and "greenhouse.io" in u.netloc:
                org = m.group(1)
            code, d = http_json(f"https://boards-api.greenhouse.io/v1/boards/{org}/jobs/{req}?questions=true")
            out["status"] = code
            if code == 200 and isinstance(d, dict):
                out.update(open="open", title=d.get("title"), location=(d.get("location") or {}).get("name"),
                           text=html_text(html.unescape(d.get("content", ""))),
                           posting_url=f"https://job-boards.greenhouse.io/{org}/jobs/{req}")
                qs = []
                for q in d.get("questions", []):
                    f = q["fields"][0]
                    if f["name"] in ("first_name", "last_name", "preferred_name", "email", "phone", "resume", "resume_text",
                                     "cover_letter", "cover_letter_text") or re.search(r"linkedin|website|github|portfolio", q["label"], re.I):
                        continue
                    qs.append({"text": " ".join(q["label"].split()), "type": f["type"], "required": q["required"],
                               "choices": [v["label"] for v in f.get("values", [])], "limit": None})
                out["questions"], out["questions_note"] = qs, "full form read from the Greenhouse job board API"
            elif code == 404:
                out["open"] = "closed?"
        elif ats == "lever":
            code, d = http_json(f"https://api.lever.co/v0/postings/{emp}/{req}")
            out["status"] = code
            if code == 200 and isinstance(d, dict):
                cat = d.get("categories") or {}
                lists = "\n".join(f"{l.get('text')}\n{html_text(l.get('content'))}" for l in d.get("lists", []))
                out.update(open="open", title=d.get("text"), location=cat.get("location"),
                           text="\n".join([cat.get("commitment") or "", d.get("descriptionPlain") or "", lists, d.get("additionalPlain") or ""]),
                           posting_url=d.get("hostedUrl") or can)
                out["questions_note"] = "Lever form not exposed by the API; open the /apply page to read custom questions"
            elif code == 404:
                out["open"] = "closed?"
        elif ats == "ashby":
            code, d = http_json(f"https://api.ashbyhq.com/posting-api/job-board/{emp}?includeCompensation=true")
            out["status"] = code
            job = next((j for j in (d.get("jobs", []) if isinstance(d, dict) else []) if j.get("id") == req), None)
            if job:
                out.update(open="open", title=job.get("title"), location=job.get("location"),
                           text=f"Workplace: {job.get('workplaceType')}. Employment: {job.get('employmentType')}.\n" + (job.get("descriptionPlain") or ""),
                           posting_url=job.get("jobUrl") or can)
                out["questions_note"] = "Ashby form needs the browser (/application page)"
            elif code == 200:
                out["open"] = "closed?"
        elif ats == "workday":
            m = re.match(r"https://([^/]+)/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/(job/.+?)(?:/apply.*)?$", can.split("?")[0])
            if m:
                host, site, path = m.groups()
                tenant = host.split(".")[0]
                code, d = http_json(f"https://{host}/wday/cxs/{tenant}/{site}/{path}")
                out["status"] = code
                if code == 200 and isinstance(d, dict) and d.get("jobPostingInfo"):
                    j = d["jobPostingInfo"]
                    extra = ", ".join(j.get("additionalLocations") or [])
                    out.update(open="open" if j.get("canApply", True) else "closed", title=j.get("title"),
                               location=j.get("location") + (f"; also {extra}" if extra else ""),
                               text=f"Time type: {j.get('timeType')}. Start: {j.get('startDate')}. Posted: {j.get('postedOn')}. Req: {j.get('jobReqId')}.\n" + html_text(j.get("jobDescription")),
                               req_id=j.get("jobReqId") or req)
                    out["questions_note"] = "Workday application requires signing in or creating an account before questions appear"
                elif code in (404, 410) or (isinstance(d, dict) and not d.get("jobPostingInfo")):
                    out["open"] = "closed?"
        elif ats == "smartrecruiters":
            code, d = http_json(f"https://api.smartrecruiters.com/v1/companies/{emp}/postings/{req}")
            out["status"] = code
            if code == 200 and isinstance(d, dict):
                sec = (d.get("jobAd") or {}).get("sections") or {}
                loc = d.get("location") or {}
                out.update(open="open", title=d.get("name"), location=", ".join(x for x in (loc.get("city"), loc.get("region"), "remote" if loc.get("remote") else None) if x),
                           text="\n".join(html_text((v or {}).get("text")) for v in sec.values()))
                out["questions_note"] = "SmartRecruiters form needs the browser"
            elif code == 404:
                out["open"] = "closed?"
        if not out["text"]:
            code, body = http_json(url)
            out["status"] = out["status"] or code
            if isinstance(body, str):
                t = html_text(body)
                out["text"] = t[:20000]
                m = re.search(r"<title>(.*?)</title>", body, re.S | re.I)
                out["title"] = out["title"] or (html.unescape(m.group(1)).strip() if m else None)
                if re.search(r"no longer (accepting|available)|position (has been )?filled|job (is )?(closed|expired)", t, re.I):
                    out["open"] = "closed"
                elif code == 404:
                    out["open"] = "closed?"
                if len(t) < 400:
                    out["questions_note"] = "page needs JavaScript; open it in the browser"
    except Exception as e:  # keep batches going
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def cmd_posting(a):
    os.makedirs(a.out, exist_ok=True)
    cands = load_json(a.candidates)
    picked = [c for c in cands if c["match"]["kind"] in ("none", "ledger-pending")]
    if a.source:
        picked = [c for c in picked if any(a.source.lower() in s["name"].lower() for s in c["sources"])]
    picked = picked[a.skip: a.skip + a.limit]
    summary = []
    for i, c in enumerate(picked, start=a.skip):
        p = fetch_posting(c["apply_url"])
        p["job_key"] = c["job_key"]
        p["eligibility"] = classify(f"{p.get('title') or ''}. {p.get('location') or ''}. {p['text']}", load_config(a.config))
        dump_json(p, os.path.join(a.out, f"posting-{i:03d}.json"))
        summary.append({"n": i, "job_key": c["job_key"], "company": c["company"], "title": p.get("title") or c["title"],
                        "ats": p["ats"], "http": p["status"], "open": p["open"], "location": p.get("location"),
                        "term": p["eligibility"]["term"]["status"], "elig": p["eligibility"]["status"],
                        "kyra_ok": p["eligibility"]["kyra_ok"], "questions": None if p["questions"] is None else len(p["questions"]),
                        "chars": len(p["text"])})
    dump_json(summary)


# ---------------------------------------------------------------------- CLI
def cmd_fetch(a):
    cfg = load_config(a.config)
    ledger = load_ledger(a.ledger)
    os.makedirs(a.run, exist_ok=True)
    s1 = curl(SIMPLIFY_RAW, os.path.join(a.run, "simplify.md"))
    s2 = curl(DC_SITEMAP, os.path.join(a.run, "dc_sitemap.xml"))
    todo = []
    if s2 == 200:
        xml = open(os.path.join(a.run, "dc_sitemap.xml")).read()
        cutoff = (dt.date.today() - dt.timedelta(days=cfg.get("dc_lookback_days", 21))).isoformat()
        for loc, mod in re.findall(r"<loc>([^<]*/p/[^<]*)</loc>\s*<lastmod>([^<]*)</lastmod>", xml):
            if mod >= cutoff and ledger["dc_issues"].get(loc) != mod:
                todo.append({"url": loc, "lastmod": mod})
    dump_json({"simplify_status": s1, "dc_sitemap_status": s2, "dc_issues_to_read": todo})


def cmd_extract(a):
    if a.source == "simplify":
        dump_json(extract_simplify(open(a.files[0]).read()))
    else:
        out = []
        for f in a.files:
            data = load_json(f)
            for issue in (data if isinstance(data, list) else [data]):
                if isinstance(issue, str):
                    issue = json.loads(issue)
                out += extract_dc(issue)
        dump_json(out)


def apply_overrides(cfg, a):
    if getattr(a, "locations", None):
        cfg["locations"] = a.locations.split(",")
    if getattr(a, "focus", None):
        cfg["focus"] = a.focus.split(",")
    return cfg


def cmd_prefilter(a):
    cfg = apply_overrides(load_config(a.config), a)
    cands = []
    for f in a.files:
        cands += load_json(f)
    dump_json(prefilter(cands, cfg))


def cmd_canon(a):
    dump_json([canon(u) for u in a.urls])


def cmd_dedupe(a):
    cands = []
    for f in a.files:
        data = load_json(f)
        cands += data["kept"] if isinstance(data, dict) and "kept" in data else data
    dump_json(dedupe(cands, load_json(a.tracker, []), load_ledger(a.ledger)))


def cmd_eligibility(a):
    text = sys.stdin.read() if a.file == "-" else open(a.file).read()
    dump_json(classify(text, load_config(a.config)))


def cmd_plan(a):
    cfg = apply_overrides(load_config(a.config), a)
    plan = make_plan(load_json(a.verified), load_json(a.tracker, []), load_ledger(a.ledger), cfg, a.save_only, a.run_id)
    dump_json(plan, a.out)
    if a.out:
        print(json.dumps({e["job_key"]: [e["decision"], e["action"]] for e in plan["entries"]}, indent=1))


def cmd_ledger(a):
    ledger = load_ledger(a.ledger)
    if a.op == "seen":
        for spec in a.args:
            url, mod = spec.rsplit("@", 1)
            ledger["dc_issues"][url] = mod
    else:
        plan = load_json(a.plan)
        e = next(x for x in plan["entries"] if x["job_key"] == a.args[0])
        job = ledger["jobs"].setdefault(e["job_key"], {})
        job.update({"keys": e["keys"], "origin": "hunt", "company": e["company"], "title": e["title"],
                    "apply_url": e["apply_url"], "req_id": e["req_id"], "decision": e["decision"],
                    "reasons": e["reasons"], "run_id": plan["run_id"],
                    "handoff_allowed": job.get("handoff_allowed", plan["mode"] != "save-only")})
        if a.op == "creating":
            job.setdefault("state", "creating")
            job["started_at"] = now()
        elif a.op == "created":
            job.update({"state": "created", "page_id": page_id_from(a.args[1]), "created_at": now()})
    dump_json(ledger, a.ledger)
    print("ok")


def cmd_report(a):
    plan = load_json(a.plan)
    results, summary = report(plan, load_ledger(a.ledger), load_json(a.tracker, []), a.save_only or plan["mode"] == "save-only")
    if a.out:
        dump_json(results, a.out)
    print(summary)
    print("```json")
    print(json.dumps({"run_id": results["run_id"], "mode": results["mode"], "handoffs": results["handoffs"]}, indent=2, ensure_ascii=False))
    print("```")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config")
    p.add_argument("--ledger", default=DEFAULT_LEDGER)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("fetch"); s.add_argument("--run", required=True); s.set_defaults(fn=cmd_fetch)
    s = sub.add_parser("extract"); s.add_argument("source", choices=["simplify", "dc"]); s.add_argument("files", nargs="+"); s.set_defaults(fn=cmd_extract)
    s = sub.add_parser("prefilter"); s.add_argument("files", nargs="+"); s.add_argument("--locations"); s.add_argument("--focus"); s.set_defaults(fn=cmd_prefilter)
    s = sub.add_parser("canon"); s.add_argument("urls", nargs="+"); s.set_defaults(fn=cmd_canon)
    s = sub.add_parser("dedupe"); s.add_argument("files", nargs="+"); s.add_argument("--tracker"); s.set_defaults(fn=cmd_dedupe)
    s = sub.add_parser("eligibility"); s.add_argument("file"); s.set_defaults(fn=cmd_eligibility)
    s = sub.add_parser("plan"); s.add_argument("--verified", required=True); s.add_argument("--tracker"); s.add_argument("--save-only", action="store_true")
    s.add_argument("--run-id", required=True); s.add_argument("--out"); s.add_argument("--locations"); s.add_argument("--focus"); s.set_defaults(fn=cmd_plan)
    s = sub.add_parser("ledger"); s.add_argument("op", choices=["creating", "created", "seen"]); s.add_argument("args", nargs="*"); s.add_argument("--plan"); s.set_defaults(fn=cmd_ledger)
    s = sub.add_parser("posting"); s.add_argument("--candidates", required=True); s.add_argument("--out", required=True)
    s.add_argument("--limit", type=int, default=25); s.add_argument("--skip", type=int, default=0); s.add_argument("--source"); s.set_defaults(fn=cmd_posting)
    s = sub.add_parser("report"); s.add_argument("--plan", required=True); s.add_argument("--tracker"); s.add_argument("--save-only", action="store_true"); s.add_argument("--out"); s.set_defaults(fn=cmd_report)

    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
