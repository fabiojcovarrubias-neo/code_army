"""Which messages in a session's transcript are the user's own.

INTENT: One answer to "did the user write this, and when", for replies and quoted rules alike, so
    another author's words are never taken for theirs.
OWNS: The shapes in which Claude Code records a message, and in which a project server copies the
    user's messages into a relay or a thread's wake.
INPUTS: Transcript records (parsed JSONL lines).
OUTPUTS: `OwnMessage` values. Nothing is written.
INVARIANTS: The origin Claude Code gave a record decides; its text never does. A relay or a wake
    holds the user's words only inside the server's own tags. Quoted text cannot pass for a tag:
    both escape it, and a relay indents it deeper than its tags. A message's time is when the user
    sent it, not when it was delivered. Text the harness adds to a message (`<system-reminder>`)
    is not the user's.
EXCLUDES: Reading the transcript file; judging what a message means.
DEPENDS_ON: The standard library.
SOURCE_OF_TRUTH: SKILL.md "Flow" step 3 and "Standing rule"; the shapes are those of Claude
    Code's local transcripts, seen on 2026-12-25.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape

SYSTEM_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.DOTALL)
RELAY = {"kind": "task-notification", "subkind": "projects-relay"}
CITED = re.compile(r'^  <cited id="([^"\n]+)" author="user"[^>\n]* at="([^"\n]+)"[^>\n]*>\n'
                   r"((?: {6}.*\n|\n)+)  </cited>$", re.MULTILINE)
WAKE_TAG = re.compile(r"^ {4,6}<message ([^>\n]*)>", re.MULTILINE)
WAKE_USER = 'from="human" trust="principal"'
WAKE_ID = re.compile(r' id="([^"\n]+)"')
WAKE_SENT_AT = re.compile(r' sent-at="([^"\n]+)"')


@dataclass(frozen=True)
class OwnMessage:
    """A message the user wrote. `mixed`: its text may hold other authors' words too. `relayed`:
    a server copied it in, so it may answer something other than this session's report."""

    id: str
    sent_at: datetime
    text: str
    mixed: bool = False
    relayed: bool = False


def own_messages(records: Iterable[dict]) -> Iterator[OwnMessage]:
    """Every message of the user's: typed in the session, or copied in by the server."""
    for record in records:
        origin = origin_of(record)
        if origin == RELAY:
            yield from relayed_messages(message_text(record))
        elif origin.get("kind") == "human" and message_text(record).startswith("<wake"):
            yield from wake_messages(record)
        elif origin.get("kind") == "human":
            yield OwnMessage(record["uuid"], recorded_at(record), message_text(record))


def origin_of(record: dict) -> dict:
    """Who sent it, as Claude Code marks every message it delivers. A message that arrives while
    Claude works is an attachment, which holds the origin itself."""
    return (record.get("attachment") or record).get("origin") or {}


def message_text(record: dict) -> str:
    """The message without what the harness added to it."""
    content = (record.get("attachment") or {}).get("prompt") \
        or (record.get("message") or {}).get("content") or ""
    if isinstance(content, list):
        content = "\n".join(block.get("text", "") for block in content)
    return SYSTEM_REMINDER.sub("", content).lstrip("\n")


def _moment(stamp: str) -> datetime:
    """Python 3.10 does not read the `Z` of a transcript time."""
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def recorded_at(record: dict) -> datetime:
    """When it was sent; a queued message reaches the transcript later than that."""
    if record.get("sentAtMs"):
        return datetime.fromtimestamp(record["sentAtMs"] / 1000, timezone.utc)
    return _moment(record["timestamp"])


def server_time(stamp: str) -> datetime:
    return _moment(stamp).astimezone(timezone.utc)


def relayed_messages(text: str) -> Iterator[OwnMessage]:
    """The user's messages the server copied into a coordinator's relay."""
    for message_id, sent_at, body in CITED.findall(text):
        yield OwnMessage(message_id, server_time(sent_at), unescape(body), relayed=True)


def wake_messages(record: dict) -> Iterator[OwnMessage]:
    """The user's message in a project thread's wake, if there is one. A wake can quote others
    too; then its words are kept whole and marked mixed, since none can be shown to be theirs."""
    text = message_text(record)
    tags = WAKE_TAG.findall(text)
    theirs = [tag for tag in tags if WAKE_USER in tag]
    if not theirs:
        return
    times = [server_time(stamp) for tag in theirs for stamp in WAKE_SENT_AT.findall(tag)]
    sent_at = max(times, default=recorded_at(record))
    ids = WAKE_ID.findall(theirs[0])
    if len(tags) > 1 or not ids:
        yield OwnMessage(record["uuid"], sent_at, unescape(text), mixed=True)
        return
    body = text[WAKE_TAG.search(text).end():].rsplit("</message>", 1)[0]
    yield OwnMessage(ids[0], sent_at, unescape(body))
