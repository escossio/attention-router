"""Read-only manual attempt correlation, never an execution-health signal."""
import datetime as dt
import json
import re

MAX_ISSUES = 8
MAX_COMMENTS = 100
CHECKPOINT_TTL = 120
CI_TTL = 60
MARKER = "andy-manual-presence-v1"
ATTEMPT = re.compile(r"[0-9a-f]{32}")
SHA = re.compile(r"[0-9a-f]{40}")
PHASES = ("progress", "waiting_ci", "waiting_dependency")


def utc(value):
    t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.utcoffset() != dt.timedelta(0):
        raise ValueError("utc")
    return t


def parse(body):
    # Exact fenced record, optionally following the canonical prose claim.
    matches = re.findall(r"(?m)^\x60\x60\x60andy-manual-presence-v1\n([^\n]{1,1024})\n\x60\x60\x60$", body)
    if len(matches) != 1:
        raise ValueError("record")
    def unique(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise ValueError("duplicate key")
            out[key] = value
        return out
    return json.loads(matches[0], object_pairs_hook=unique)


def unknown(n, reason):
    return {"issue": n, "attempt": None, "activity": "unknown", "reason": reason,
            "phase": None, "checkpoint_at": None, "comment_id": None,
            "valid_until": None, "dependency": None, "dependency_state": None,
            "ci": "unknown", "ci_valid_until": None}


def correlate(n, comments, repo, owner, now, states):
    row = unknown(n, "unbound")
    active = None
    decision = None
    last_id = 0
    last_time = None
    seen_refs = set()
    started_attempts = set()
    last_observed = None
    legacy_claim = False
    try:
        for c in comments:
            cid = c["id"]
            if type(cid) is not int or cid <= last_id or cid > 2**53-1:
                return unknown(n, "incomplete")
            last_id = cid
            body = c["body"]
            if not isinstance(body, str):
                return unknown(n, "incomplete")
            audit = bool(re.match(r"^(?:#{1,6} )?AUDITORIA\b", body))
            claim = bool(re.match(r"^(?:#{1,6} )?EXECUÇÃO\b", body))
            structured = MARKER in body
            if not (audit or claim or structured):
                continue
            stamp = utc(c["created_at"])
            if stamp > now or (last_time and stamp < last_time):
                return unknown(n, "invalid_event")
            last_time = stamp
            if c["user"]["login"] != owner or utc(c["updated_at"]) != stamp:
                return unknown(n, "invalid_event")
            if audit:
                decision = cid
                legacy_claim = False
                if active:
                    active = None
                    row = unknown(n, "unbound")
                continue
            if not structured:
                # Existing historical prose cannot establish a technical binding.
                active = None
                legacy_claim = True
                row = unknown(n, "conflict" if row["attempt"] else "unbound")
                continue
            if not claim:
                return unknown(n, "invalid_event")
            record = parse(body)
            if not isinstance(record, dict) or set(record) != {
                    "repo", "issue", "attempt", "decision", "kind", "previous",
                    "phase", "dependency", "pr", "sha", "observed_at", "evidence_ref"}:
                return unknown(n, "invalid_event")
            attempt = record["attempt"]
            if (record["repo"] != repo or type(record["issue"]) is not int or record["issue"] != n
                    or not isinstance(attempt, str) or not ATTEMPT.fullmatch(attempt)
                    or type(record["decision"]) is not int or not decision
                    or record["decision"] != decision):
                return unknown(n, "invalid_event")
            observed = utc(record["observed_at"])
            ref = record["evidence_ref"]
            if (not isinstance(ref, str) or not ATTEMPT.fullmatch(ref) or ref in seen_refs
                    or not 0 <= (stamp - observed).total_seconds() <= 60
                    or (last_observed and observed <= last_observed)):
                return unknown(n, "invalid_event")
            seen_refs.add(ref)
            last_observed = observed
            if legacy_claim:
                return unknown(n, "conflict")
            kind = record["kind"]
            if kind == "claim":
                if active or record["previous"] is not None or attempt in started_attempts:
                    return unknown(n, "conflict")
                started_attempts.add(attempt)
                active = attempt
            elif kind == "checkpoint":
                if not active or attempt != active or record["previous"] is not None:
                    return unknown(n, "conflict")
            elif kind == "resume":
                if not active or record["previous"] != active or attempt in started_attempts:
                    return unknown(n, "conflict")
                started_attempts.add(attempt)
                active = attempt
            else:
                return unknown(n, "invalid_event")
            phase, dep = record["phase"], record["dependency"]
            if phase not in PHASES or (dep is not None and (
                    phase != "waiting_dependency" or type(dep) is not int or not 0 < dep <= 2**53-1 or dep == n)):
                return unknown(n, "invalid_event")
            pr, sha = record["pr"], record["sha"]
            if (pr is None) != (sha is None) or (pr is not None and (
                    type(pr) is not int or not 0 < pr <= 2**53-1 or not isinstance(sha, str) or not SHA.fullmatch(sha))):
                return unknown(n, "invalid_event")
            valid = observed + dt.timedelta(seconds=CHECKPOINT_TTL)
            row = dict(unknown(n, "checkpoint"), attempt=attempt,
                       activity="recent" if now < valid else "unknown",
                       reason="checkpoint" if now < valid else "expired",
                       phase=phase, dependency=dep, dependency_state=states.get(dep),
                       checkpoint_at=observed.isoformat(), comment_id=cid,
                       valid_until=valid.isoformat())
            # Binding kept in memory only; not published in the snapshot.
            row["_pr"], row["_sha"] = pr, sha
        return row
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return unknown(n, "invalid_event")


def collect(github, items, config, clock):
    if items is None:
        return {"status": "unavailable", "rows": []}
    states = {n: v[1] for n, v in items.items()}
    numbers = sorted(n for n, state in states.items() if state == "Em execução")
    # No silent partial inventory: overflow yields explicit unbound rows, no API fanout.
    if len(numbers) > MAX_ISSUES:
        return {"status": "overflow", "rows": [unknown(n, "incomplete") for n in numbers] if len(numbers) <= 256 else []}
    rows = []
    for n in numbers:
        try:
            info, comments = github.issue(n, max_comments=MAX_COMMENTS)
            if info.get("number") != n or info.get("state") != "open" or "pull_request" in info:
                raise ValueError("issue mismatch")
            row = correlate(n, comments, config["repo"], config["authority"], clock(), states)
            pr, sha = row.pop("_pr", None), row.pop("_sha", None)
            if pr and row["activity"] == "recent":
                try:
                    row["ci"] = github.manual_ci(pr, sha)
                    if row["ci"] != "unknown":
                        row["ci_valid_until"] = (clock() + dt.timedelta(seconds=CI_TTL)).isoformat()
                except Exception:
                    pass
        except Exception:
            row = unknown(n, "incomplete")
        rows.append(row)
    return {"status": "ok", "rows": rows}
