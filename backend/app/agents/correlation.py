"""Cross-source correlation between GitHub items and Gmail threads.

Relationship levels (never assigned from word similarity alone):
  explicit  - hard identifier: GitHub issue/PR URL, `owner/repo#N`, commit SHA, or a Gmail thread link/id inside GitHub text
  probable  - bare `#N` reference with date support, subject quoted in GitHub text, or shared participant + shared
              distinctive terms + temporal proximity
  possible  - several rare shared terms AND temporal proximity (shown to the user as unconfirmed)
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.models.document import NormalizedDocument, parse_dt

LEVEL_SCORE = {"explicit": 3.0, "probable": 2.0, "possible": 1.0}
STOP = set("""about above after again also another because been before being below between both cannot could does doing
down during each every from further have having here hers herself himself into itself just more most myself other
over same should some such than that their theirs them then there these they this those through under until very
what when where which while whom will with would your yours please thanks thank regards hello team need needs
issue issues commit commits project update updates email message review pull request merge branch main master
state author labels assignees opened closed open last updated none comment comments subject date from sent""".split())

_TOKEN = re.compile(r"[a-z][a-z0-9_]{4,}")
_URL_REF = re.compile(r"github\.com/([\w.\-]+/[\w.\-]+)/(?:issues|pull)/(\d+)", re.I)
_QUAL_REF = re.compile(r"(?<![\w/])([\w.\-]+/[\w.\-]+)#(\d+)\b")
_BARE_REF = re.compile(r"(?<![\w/&])#(\d+)\b")
_SHA = re.compile(r"\b[0-9a-f]{7,40}\b")


@dataclass
class Relationship:
    github_doc_id: str
    email_doc_id: str
    level: str
    reasons: list[str] = field(default_factory=list)
    email_quote: str = ""
    github_quote: str = ""
    score: float = 0.0


def _tokens(doc: NormalizedDocument) -> set[str]:
    return {t for t in _TOKEN.findall(f"{doc.title} {doc.content}".lower()) if t not in STOP and not t.isdigit()}


def _line_with(text: str, needle: str) -> str:
    needle_l = needle.lower()
    for line in text.splitlines():
        if needle_l in line.lower():
            return line.strip()[:220]
    return ""


def _first_line(doc: NormalizedDocument) -> str:
    return next((ln.strip() for ln in doc.content.splitlines() if ln.strip()), doc.title)[:220]


def _email_range(doc: NormalizedDocument) -> tuple[datetime | None, datetime | None]:
    return (parse_dt(doc.metadata.get("first_date")) or doc.timestamp,
            parse_dt(doc.metadata.get("last_date")) or doc.timestamp)


def _gap(gh: NormalizedDocument, mail: NormalizedDocument) -> timedelta | None:
    lo, hi = _email_range(mail)
    if not gh.timestamp or not lo or not hi:
        return None
    if lo <= gh.timestamp <= hi:
        return timedelta(0)
    return min(abs(gh.timestamp - lo), abs(gh.timestamp - hi))


def _add(rels: dict[tuple[str, str], Relationship], gh: NormalizedDocument, mail: NormalizedDocument,
         level: str, reason: str, email_quote: str = "", github_quote: str = "") -> None:
    key = (gh.doc_id, mail.doc_id)
    rel = rels.get(key)
    if rel is None:
        rels[key] = Relationship(gh.doc_id, mail.doc_id, level, [reason], email_quote or f"Subject: {mail.title}",
                                 github_quote or _first_line(gh), LEVEL_SCORE[level])
        return
    rel.reasons.append(reason)
    if LEVEL_SCORE[level] > LEVEL_SCORE[rel.level]:
        rel.level, rel.score = level, LEVEL_SCORE[level]
        rel.email_quote = email_quote or rel.email_quote
        rel.github_quote = github_quote or rel.github_quote


def find_relationships(gh_docs: list[NormalizedDocument], mail_docs: list[NormalizedDocument],
                       max_gap_days: int = 7) -> list[Relationship]:
    by_number: dict[int, list[NormalizedDocument]] = {}
    by_repo_number: dict[tuple[str, int], NormalizedDocument] = {}
    commits: list[NormalizedDocument] = []
    for d in gh_docs:
        if d.doc_type in ("issue", "pull_request") and d.metadata.get("number") is not None:
            by_number.setdefault(int(d.metadata["number"]), []).append(d)
            by_repo_number[(str(d.metadata.get("repo", "")).lower(), int(d.metadata["number"]))] = d
        elif d.doc_type == "commit":
            commits.append(d)

    all_docs = gh_docs + mail_docs
    df: Counter[str] = Counter()
    toks: dict[str, set[str]] = {}
    for d in all_docs:
        toks[d.doc_id] = _tokens(d)
        df.update(toks[d.doc_id])
    n_docs = max(len(all_docs), 1)

    rels: dict[tuple[str, str], Relationship] = {}
    for mail in mail_docs:
        text = mail.content
        lower = text.lower()
        # --- explicit: URL / qualified references ---
        for m in [*_URL_REF.finditer(text), *_QUAL_REF.finditer(text)]:
            repo, num = m.group(1), m.group(2)
            gh = by_repo_number.get((repo.lower(), int(num)))
            if gh:
                _add(rels, gh, mail, "explicit", f"Email references {repo}#{num}", _line_with(text, m.group(0)))
        # --- bare #N ---
        for num in set(_BARE_REF.findall(text)):
            for gh in by_number.get(int(num), []):
                gap = _gap(gh, mail)
                ok_date = gap is not None and gap <= timedelta(days=30)
                ambiguity = " (repository not stated)" if len(by_number[int(num)]) > 1 else ""
                _add(rels, gh, mail, "probable" if ok_date else "possible",
                     f"Email mentions #{num}{ambiguity}; "
                     + ("dates are within 30 days" if ok_date else "no date support"), _line_with(text, f"#{num}"))
        # --- commit SHAs ---
        for sha in {s for s in _SHA.findall(lower) if re.search(r"\d", s)}:
            for c in commits:
                if c.metadata.get("sha", "").startswith(sha):
                    _add(rels, c, mail, "explicit", f"Email cites commit {sha[:7]}", _line_with(text, sha))
        # --- reverse / subject references ---
        subject = re.sub(r"^((re|fwd?):\s*)+", "", mail.title.strip(), flags=re.I).lower()
        thread_id = str(mail.metadata.get("thread_id", ""))
        for gh in gh_docs:
            g_lower = gh.content.lower()
            if len(thread_id) >= 10 and thread_id.lower() in g_lower:
                _add(rels, gh, mail, "explicit", "GitHub text links to this Gmail thread", "",
                     _line_with(gh.content, thread_id))
            elif len(subject) >= 15 and subject in g_lower:
                _add(rels, gh, mail, "probable", "Email subject is quoted in the GitHub item", "",
                     _line_with(gh.content, subject))

        # --- contextual (weaker) ---
        senders = set(mail.metadata.get("senders", [])) | set(mail.metadata.get("recipients", []))
        mail_toks = toks[mail.doc_id]
        for gh in gh_docs:
            existing = rels.get((gh.doc_id, mail.doc_id))
            if existing and existing.level == "explicit":
                continue
            gap = _gap(gh, mail)
            if gap is None or gap > timedelta(days=max_gap_days):
                continue
            shared = {t for t in mail_toks & toks[gh.doc_id] if df[t] / n_docs <= 0.2 and df[t] >= 2}
            email = (gh.metadata.get("author_email") or "").lower()
            if email and email in senders and len(shared) >= 1:
                _add(rels, gh, mail, "probable",
                     f"Shared participant {email}; shared terms: {', '.join(sorted(shared)[:5])}; within {gap.days}d")
            elif len(shared) >= 3:
                _add(rels, gh, mail, "possible",
                     f"Shared distinctive terms: {', '.join(sorted(shared)[:6])}; within {gap.days}d (unconfirmed)")
    for r in rels.values():
        r.score += min(len(r.reasons) - 1, 3) * 0.1
    return sorted(rels.values(), key=lambda r: r.score, reverse=True)
