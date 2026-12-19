#!/usr/bin/env python3
"""Eval-only fake Trello MCP server.

A real, protocol-compliant stdio MCP server (built on the official `mcp`
SDK) implementing the subset of Trello tools `triage` actually calls,
backed by an in-memory state model instead of the real Trello API. See
common.py's module docstring for the general stub-server design.

Tool names and parameter schemas below were confirmed against a live
connected Trello MCP server (not guessed from SKILL.md prose), so a
skill's real tool calls -- including name-based list/board resolution and
update_card's batch form -- match this stub instead of silently no-oping.

Environment:
  MCP_STUB_STATE_FILE  Path to the seed state JSON (see State Model below).
                        If unset or missing, starts from an empty board set.
  MCP_STUB_STATE_OUT    Path to write the current state to after every tool
                         call -- this is what a grader diffs against an
                         expected-state.json fixture.
  MCP_STUB_LOG           Path to append one JSON line per tool call to, for
                          graders that also want to assert on call sequence.

State model (the fake Trello "database"):
  {
    "boards": {"<board_id>": {"id": "...", "name": "..."}},
    "lists":  {"<list_id>": {"id": "...", "name": "...", "board_id": "..."}},
    "cards":  {"<card_id>": {"id": "...", "name": "...", "desc": "...",
                              "list_id": "...", "board_id": "...",
                              "labels": ["<label_id>", ...],
                              "due": null or "<ISO date>",
                              "due_complete": false,
                              "closed": <bool, optional: archived>,
                              "pos": <number, optional>,
                              "url": "https://trello.com/c/<id>/<slug>",
                              "created": "<ISO datetime, optional>",
                              "attachments": [{"id": "...", "name": "...",
                                               "url": "..."}, ...]}},
    "labels": {"<label_id>": {"id": "...", "name": "...", "color": "...",
                               "board_id": "..."}},
    "stub_now": "<ISO datetime, optional: the stub's fixed 'now'>",
    "create_card_errors": {"<name substring>": "<error message>"}
  }

Attachments: a card's optional "attachments" come back from view_card as
seeded. A description change on update_card does what Trello was seen
doing to them in live use (Trello's API reference does not describe it):
an attachment whose URL the old description referenced and the new one
doesn't is dropped, and each URL the new description references that no
attachment carries is added as a link attachment named by its URL. A card
with no "attachments" key is left without one.

Failed creates: a fixture's optional "create_card_errors" makes create_card
raise the given error for any card whose name contains the key, ignoring
case, logging the refused call with an `error` result in place of `cards`.
Nothing in that call is created, so a batch that names a failing card fails
as a whole.

Creation time: a Trello ID's first 8 hexadecimal characters are the Unix
timestamp it was created at (Trello's "Getting the time a card or board was
created"), and the live search_trello reports each card's creation date
from it. The stub does the same for a card whose "id" is 24 hex characters;
any other card uses its optional "created" instead. search_trello results
carry that "created" date, and the query accepts Trello's `created:N`
(N days), `created:day`, `created:week`, and `created:month` operators,
counted back from the fixture's "stub_now" (or the real time without one).
Any other query text keeps the plain substring match.

Tool surface is intentionally a subset scoped to what `triage` actually
needs: resolve boards/lists, fetch cards (list-level and single-card
detail), search for duplicates, audit and apply metadata changes, manage
labels, and create cards (Step 7c's capture-to-Trello flow, used when
triaging another platform surfaces an action worth recording as a card).
Card order: a card's optional "pos" is its position in its list, ascending
from the top, as in Trello's own card object ("Position of the card in the
list", a float). The live view_list returns a list's cards in that order
without printing the positions, so the stub does the same: view_list sorts
by "pos" and no tool response carries it. A card with no "pos" sorts by its
place in the fixture, so a fixture that sets none keeps its written order,
and one that means to test ordering sets "pos" on every card in the list.
create_card and update_card turn "top", "bottom", or a number into a stored
numeric "pos"; when one update_card call also moves the card, "top" and
"bottom" are worked out against the list it moves to.

Archive and complete are separate states, as in Trello: archive_card and
unarchive_card set a card's "closed", and mark_card_complete sets its
"due_complete", and neither touches the other. An archived card leaves
view_list, view_board's counts, and search_trello, as it leaves the board's
active view; view_card still returns it, with "closed" true. The three
tools' names and parameters match the live Trello MCP's; the live tools
answer with one text line per card, and the stub with update_card's
structured per-card results, an unverified simplification.

It does not cover checklists or comments -- not exercised by the eval
batches, and view_card's checklists/comments are always returned empty here.
"""

import copy
import datetime
import re

from common import StubState

state = StubState(default={"boards": {}, "lists": {}, "cards": {}, "labels": {}})

from mcp.server.mcpserver import MCPServer  # noqa: E402

server = MCPServer("trello-stub")


def _resolve_board(board_id: str | None, board_name: str | None) -> str:
    if board_id:
        if board_id not in state.data["boards"]:
            raise ValueError(f"trello-stub: no board with id {board_id!r}")
        return board_id
    if board_name:
        matches = [b["id"] for b in state.data["boards"].values() if b["name"] == board_name]
        if not matches:
            raise ValueError(f"trello-stub: no board named {board_name!r}")
        if len(matches) > 1:
            raise ValueError(f"trello-stub: board name {board_name!r} is ambiguous")
        return matches[0]
    raise ValueError("trello-stub: must provide board_id or board_name")


def _resolve_list(
    list_id: str | None,
    list_name: str | None,
    board_id: str | None,
    board_name: str | None,
) -> str:
    if list_id:
        if list_id not in state.data["lists"]:
            raise ValueError(f"trello-stub: no list with id {list_id!r}")
        return list_id
    if list_name:
        resolved_board = _resolve_board(board_id, board_name)
        matches = [
            lst["id"]
            for lst in state.data["lists"].values()
            if lst["name"] == list_name and lst["board_id"] == resolved_board
        ]
        if not matches:
            raise ValueError(f"trello-stub: no list named {list_name!r} on board {resolved_board!r}")
        if len(matches) > 1:
            raise ValueError(f"trello-stub: list name {list_name!r} is ambiguous on board {resolved_board!r}")
        return matches[0]
    raise ValueError("trello-stub: must provide list_id or list_name")


def _resolve_label(label_ref: str, board_id: str) -> str:
    """A label ref may be an ID or an exact name, scoped to one board."""
    if label_ref in state.data["labels"]:
        return label_ref
    matches = [
        lbl["id"]
        for lbl in state.data["labels"].values()
        if lbl["name"] == label_ref and lbl["board_id"] == board_id
    ]
    if not matches:
        raise ValueError(f"trello-stub: no label {label_ref!r} on board {board_id!r}")
    if len(matches) > 1:
        raise ValueError(f"trello-stub: label name {label_ref!r} is ambiguous on board {board_id!r}")
    return matches[0]


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _effective_pos(card: dict, index: int) -> float:
    pos = card.get("pos")
    return float(pos) if isinstance(pos, (int, float)) else float(index)


def _without_pos(card: dict) -> dict:
    """A copy of the card for a tool response, which never carries "pos"."""
    return {k: v for k, v in card.items() if k != "pos"}


def _cards_in_list(list_id: str) -> list[dict]:
    """A list's cards top to bottom, by "pos" (see Card order above)."""
    in_list = [c for c in state.data["cards"].values()
               if c["list_id"] == list_id and not c.get("closed")]
    ordered = sorted(enumerate(in_list), key=lambda pair: _effective_pos(pair[1], pair[0]))
    return [card for _, card in ordered]


def _resolve_pos(list_id: str, pos, exclude_id: str | None = None) -> float:
    """Trello's "top", "bottom", or a number, as a stored numeric position."""
    in_list = [c for c in state.data["cards"].values() if c["list_id"] == list_id]
    others = [_effective_pos(c, i) for i, c in enumerate(in_list) if c["id"] != exclude_id]
    if pos == "top":
        return min(others, default=1.0) - 1
    if pos in (None, "bottom"):
        return max(others, default=-1.0) + 1
    try:
        return float(pos)
    except (TypeError, ValueError):
        raise ValueError(f"trello-stub: pos must be 'top', 'bottom', or a number, not {pos!r}") from None


def _card_view(card: dict) -> dict:
    return {
        "id": card["id"],
        "name": card["name"],
        "url": card["url"],
        "labels": card["labels"],
        "due": card["due"],
    }


@server.tool()
def get_boards(include_closed: bool = False) -> list[dict]:
    """List all Trello boards with their IDs. The stub does not model
    closed/archived boards, so include_closed has no effect here."""
    result = [{"id": b["id"], "name": b["name"]} for b in state.data["boards"].values()]
    state.log_call("get_boards", {"include_closed": include_closed}, result)
    return result


@server.tool()
def view_board(board_id: str) -> dict:
    """View a Trello board's lists and card counts."""
    resolved = _resolve_board(board_id, None)
    lists = [
        {
            "id": lst["id"],
            "name": lst["name"],
            "card_count": sum(1 for c in state.data["cards"].values()
                             if c["list_id"] == lst["id"] and not c.get("closed")),
        }
        for lst in state.data["lists"].values()
        if lst["board_id"] == resolved
    ]
    result = {"board_id": resolved, "lists": lists}
    state.log_call("view_board", {"board_id": board_id}, result)
    return result


@server.tool()
def view_list(
    list_id: str | None = None,
    list_name: str | None = None,
    board_id: str | None = None,
    board_name: str | None = None,
) -> dict:
    """View all cards in a Trello list. Provide either list_id (takes
    precedence) or a list_name plus board_name/board_id."""
    resolved = _resolve_list(list_id, list_name, board_id, board_name)
    cards = [_card_view(c) for c in _cards_in_list(resolved)]
    result = {"list_id": resolved, "cards": cards}
    state.log_call(
        "view_list",
        {"list_id": list_id, "list_name": list_name, "board_id": board_id, "board_name": board_name},
        result,
    )
    return result


@server.tool()
def view_card(card_id: str) -> dict:
    """View full details for a Trello card. The stub does not model
    checklists or comments, so those fields are always returned empty."""
    if card_id not in state.data["cards"]:
        raise ValueError(f"trello-stub: no card with id {card_id!r}")
    card = state.data["cards"][card_id]
    result = dict(_without_pos(card), closed=bool(card.get("closed")), checklists=[], comments=[])
    state.log_call("view_card", {"card_id": card_id}, result)
    return result


_TRELLO_ID = re.compile(r"[0-9a-f]{24}")
_CREATED_OPERATOR = re.compile(r"(?:^|\s)created:(\w+)", re.IGNORECASE)
_CREATED_WORDS = {"day": 1, "week": 7, "month": 28}


def _card_created(card: dict) -> datetime.datetime | None:
    """When the card was created: from its ID when it is a Trello ID, else its "created"."""
    if _TRELLO_ID.fullmatch(card["id"]):
        return datetime.datetime.fromtimestamp(int(card["id"][:8], 16), tz=datetime.timezone.utc)
    if card.get("created"):
        return datetime.datetime.fromisoformat(card["created"].replace("Z", "+00:00"))
    return None


def _stub_now() -> datetime.datetime:
    now = state.data.get("stub_now")
    if now:
        return datetime.datetime.fromisoformat(now.replace("Z", "+00:00"))
    return datetime.datetime.now(datetime.timezone.utc)


def _split_created(q: str) -> tuple[str, datetime.datetime | None]:
    """The query's plain text, and the earliest creation time a `created:` operator allows."""
    match = _CREATED_OPERATOR.search(q)
    if not match:
        return q, None
    term = match.group(1).lower()
    days = _CREATED_WORDS.get(term) or (int(term) if term.isdigit() else None)
    if days is None:
        raise ValueError(f"trello-stub: unsupported created:{term} -- use created:N, day, week, or month")
    text = (q[:match.start()] + " " + q[match.end():]).strip()
    return text, _stub_now() - datetime.timedelta(days=days)


def _card_matches_search(c: dict, q: str, board_id: str | None, exclude_completed: bool) -> bool:
    if board_id and c["board_id"] != board_id:
        return False
    if c.get("closed"):
        return False
    if exclude_completed and c.get("due_complete"):
        return False
    text, created_since = _split_created(q)
    if created_since is not None:
        created = _card_created(c)
        if created is None or created < created_since:
            return False
    return text in c["name"].lower() or text in c["desc"].lower()


def _search_result(c: dict) -> dict:
    result = {
        "id": c["id"],
        "name": c["name"],
        "url": c["url"],
        "list_id": c["list_id"],
        "board_id": c["board_id"],
    }
    created = _card_created(c)
    if created is not None:
        result["created"] = created.date().isoformat()
    return result


def _search_cards(q: str, board_id: str | None, exclude_completed: bool, limit: int) -> list[dict]:
    matches = [
        _search_result(c)
        for c in state.data["cards"].values()
        if _card_matches_search(c, q, board_id, exclude_completed)
    ]
    return matches[:limit]


@server.tool()
def search_trello(
    query: str,
    board_id: str | None = None,
    exclude_completed: bool = False,
    limit: int = 10,
    model_types: str = "cards",
    partial: bool = False,
) -> list[dict]:
    """Search Trello for cards, boards, or members (comma-separated
    model_types). The stub only implements card and board search --
    member search is out of scope for this pilot and always returns no
    member results."""
    q = query.lower()
    types = {t.strip() for t in model_types.split(",")}
    result: dict[str, list[dict]] = {}

    if "cards" in types:
        result["cards"] = _search_cards(q, board_id, exclude_completed, limit)

    if "boards" in types:
        result["boards"] = [
            {"id": b["id"], "name": b["name"]}
            for b in state.data["boards"].values()
            if q in b["name"].lower()
        ][:limit]

    if "members" in types:
        result["members"] = []

    flat = [item for items in result.values() for item in items]
    state.log_call(
        "search_trello",
        {
            "query": query,
            "board_id": board_id,
            "exclude_completed": exclude_completed,
            "limit": limit,
            "model_types": model_types,
            "partial": partial,
        },
        flat,
    )
    return flat


@server.tool()
def get_board_labels(board_id: str) -> list[dict]:
    """List all labels defined on a Trello board."""
    resolved = _resolve_board(board_id, None)
    result = [
        {"id": lbl["id"], "name": lbl["name"], "color": lbl["color"]}
        for lbl in state.data["labels"].values()
        if lbl["board_id"] == resolved
    ]
    state.log_call("get_board_labels", {"board_id": board_id}, result)
    return result


@server.tool()
def create_label(
    name: str,
    board_id: str | None = None,
    board_name: str | None = None,
    color: str = "",
) -> dict:
    """Create a new label on a Trello board. Returns the new label's id."""
    resolved = _resolve_board(board_id, board_name)
    new_id = f"label-{len(state.data['labels']) + 1}"
    state.data["labels"][new_id] = {"id": new_id, "name": name, "color": color, "board_id": resolved}
    state.flush()
    result = {"id": new_id, "name": name, "color": color}
    state.log_call(
        "create_label", {"board_id": board_id, "board_name": board_name, "name": name, "color": color}, result
    )
    return result


def _create_one_card(title: str, desc, due, list_ref: str, label_ids: list[str], pos) -> dict:
    new_id = f"card-{len(state.data['cards']) + 1}"
    slug = "-".join(title.lower().split())[:40] or "card"
    card = {
        "id": new_id,
        "name": title,
        "desc": desc or "",
        "list_id": list_ref,
        "board_id": state.data["lists"][list_ref]["board_id"],
        "labels": list(label_ids),
        "due": due,
        "due_complete": False,
        "pos": _resolve_pos(list_ref, pos),
        "url": f"https://trello.com/c/{new_id}/{slug}",
    }
    state.data["cards"][new_id] = card
    return _without_pos(card)


@server.tool()
def create_card(
    name: str | list[str],
    desc: str | None = None,
    due: str | None = None,
    pos: str = "bottom",
    labels: str | list[str] | None = None,
    list_id: str | None = None,
    list_name: str | None = None,
    board_id: str | None = None,
    board_name: str | None = None,
    timezone: str | None = None,
) -> dict:
    """Create one or more Trello cards in a list. Target the list by list_id
    (preferred) or list_name plus board_name/board_id. Pass a list of names
    to create several cards in one call; desc/due/labels apply to every
    card. timezone is accepted for schema parity but ignored -- the stub
    stores due dates as given."""
    args = {
        "name": name,
        "desc": desc,
        "due": due,
        "pos": pos,
        "labels": labels,
        "list_id": list_id,
        "list_name": list_name,
        "board_id": board_id,
        "board_name": board_name,
        "timezone": timezone,
    }
    titles = name if isinstance(name, list) else [name]
    for title in titles:
        for needle, message in state.data.get("create_card_errors", {}).items():
            if needle.lower() in title.lower():
                error = f"trello-stub: {message}"
                state.log_call("create_card", args, {"error": error})
                raise ValueError(error)
    list_ref = _resolve_list(list_id, list_name, board_id, board_name)
    board_ref = state.data["lists"][list_ref]["board_id"]
    label_ids = [_resolve_label(lbl, board_ref) for lbl in _as_list(labels)]
    created = [_create_one_card(t, desc, due, list_ref, label_ids, pos) for t in titles]
    state.flush()
    result = {"cards": created, "succeeded": len(created), "failed": 0}
    state.log_call("create_card", args, result)
    return result


def _apply_simple_field_updates(card: dict, name, desc, due, due_complete, pos) -> None:
    if name is not None:
        card["name"] = name
    if desc is not None:
        card["desc"] = desc
    if due is not None:
        card["due"] = due if due != "" else None
    if due_complete is not None:
        card["due_complete"] = due_complete
    if pos is not None:
        card["pos"] = _resolve_pos(card["list_id"], pos, exclude_id=card["id"])


_DESC_URL = re.compile(r"https?://[^\s)\]>\"']+")


def _desc_urls(desc: str | None) -> list[str]:
    return [u.rstrip(".,;:!?*_`") for u in _DESC_URL.findall(desc or "")]


def _sync_desc_attachments(card: dict, old_desc: str) -> None:
    if "attachments" not in card or card["desc"] == old_desc:
        return
    old_urls = set(_desc_urls(old_desc))
    new_urls = _desc_urls(card["desc"])
    kept = [a for a in card["attachments"] if not (a["url"] in old_urls and a["url"] not in new_urls)]
    attached = {a["url"] for a in kept}
    used_ids = {a["id"] for a in card["attachments"]}
    n = 0
    for url in dict.fromkeys(new_urls):
        if url in attached:
            continue
        n += 1
        while f"{card['id']}-link-{n}" in used_ids:
            n += 1
        used_ids.add(f"{card['id']}-link-{n}")
        kept.append({"id": f"{card['id']}-link-{n}", "name": url, "url": url})
    card["attachments"] = kept


def _apply_list_move(card: dict, list_id, list_name, board_id, board_name) -> None:
    if list_id is None and list_name is None:
        return
    card["list_id"] = _resolve_list(list_id, list_name, board_id, board_name)
    card["board_id"] = state.data["lists"][card["list_id"]]["board_id"]


def _apply_label_changes(card: dict, add_labels, remove_labels) -> None:
    for lbl in _as_list(add_labels):
        resolved_lbl = _resolve_label(lbl, card["board_id"])
        if resolved_lbl not in card["labels"]:
            card["labels"].append(resolved_lbl)
    for lbl in _as_list(remove_labels):
        resolved_lbl = _resolve_label(lbl, card["board_id"])
        if resolved_lbl in card["labels"]:
            card["labels"].remove(resolved_lbl)


def _update_one_card(
    card_id: str,
    name,
    desc,
    due,
    due_complete,
    pos,
    list_id,
    list_name,
    board_id,
    board_name,
    add_labels,
    remove_labels,
) -> dict:
    if card_id not in state.data["cards"]:
        raise ValueError(f"trello-stub: no card with id {card_id!r}")
    # Stage all changes on a deep copy and write back only after every
    # sub-update succeeds -- otherwise a failing list move or label resolve
    # would leave the live state holding a half-applied update while the
    # caller reports the card as failed, giving graders an inconsistent
    # state snapshot.
    card = copy.deepcopy(state.data["cards"][card_id])
    old_desc = card.get("desc", "")
    # Move first, so a "top" or "bottom" pos in the same call resolves
    # against the destination list rather than the one the card is leaving.
    _apply_list_move(card, list_id, list_name, board_id, board_name)
    _apply_simple_field_updates(card, name, desc, due, due_complete, pos)
    _sync_desc_attachments(card, old_desc)
    _apply_label_changes(card, add_labels, remove_labels)
    state.data["cards"][card_id] = card
    return _without_pos(card)


@server.tool()
def update_card(
    card_id: str | list[str],
    name: str | None = None,
    desc: str | None = None,
    due: str | None = None,
    due_complete: bool | None = None,
    pos: str | None = None,
    list_id: str | None = None,
    list_name: str | None = None,
    board_id: str | None = None,
    board_name: str | None = None,
    add_labels: str | list[str] | None = None,
    remove_labels: str | list[str] | None = None,
    timezone: str | None = None,
) -> dict:
    """Update one or more Trello cards. Only provided fields are changed.
    Pass a list of card IDs to apply the same field changes to every card;
    each is attempted independently (no abort on first failure). timezone
    is accepted for schema parity but ignored -- the stub stores due dates
    as given, with no timezone conversion."""
    ids = card_id if isinstance(card_id, list) else [card_id]
    results = []
    for cid in ids:
        try:
            updated = _update_one_card(
                cid, name, desc, due, due_complete, pos, list_id, list_name, board_id, board_name,
                add_labels, remove_labels,
            )
            results.append({"card_id": cid, "ok": True, "card": updated})
        except ValueError as e:
            results.append({"card_id": cid, "ok": False, "error": str(e)})
    state.flush()
    result = {"results": results, "succeeded": sum(1 for r in results if r["ok"]), "failed": sum(1 for r in results if not r["ok"])}
    state.log_call(
        "update_card",
        {
            "card_id": card_id,
            "name": name,
            "desc": desc,
            "due": due,
            "due_complete": due_complete,
            "pos": pos,
            "list_id": list_id,
            "list_name": list_name,
            "board_id": board_id,
            "board_name": board_name,
            "add_labels": add_labels,
            "remove_labels": remove_labels,
            "timezone": timezone,
        },
        result,
    )
    return result


_CARD_URL = re.compile(r"^https://trello\.com/c/([^/]+)")


def _set_card_flag(tool: str, card_id: str | list[str], field: str, value: bool) -> dict:
    """Set one boolean field on each card named by id or card URL."""
    ids = card_id if isinstance(card_id, list) else [card_id]
    results = []
    for raw in ids:
        match = _CARD_URL.match(raw)
        cid = match.group(1) if match else raw
        if cid not in state.data["cards"]:
            results.append({"card_id": raw, "ok": False, "error": f"trello-stub: no card with id {raw!r}"})
            continue
        state.data["cards"][cid][field] = value
        results.append({"card_id": cid, "ok": True, "card": _without_pos(state.data["cards"][cid])})
    state.flush()
    result = {"results": results, "succeeded": sum(1 for r in results if r["ok"]),
              "failed": sum(1 for r in results if not r["ok"])}
    state.log_call(tool, {"card_id": card_id}, result)
    return result


@server.tool()
def archive_card(card_id: str | list[str]) -> dict:
    """Archive one or more Trello cards, removing them from the active board
    view. Archiving is reversible with unarchive_card. It does not mark the
    card complete. Pass a list of card IDs or card URLs to batch."""
    return _set_card_flag("archive_card", card_id, "closed", True)


@server.tool()
def unarchive_card(card_id: str | list[str]) -> dict:
    """Restore one or more archived Trello cards back to their lists. Pass a
    list of card IDs or card URLs to batch."""
    return _set_card_flag("unarchive_card", card_id, "closed", False)


@server.tool()
def mark_card_complete(card_id: str | list[str]) -> dict:
    """Mark one or more Trello cards as complete (the checkmark in the web
    UI). It does not archive the card. Pass a list of card IDs or card URLs
    to batch."""
    return _set_card_flag("mark_card_complete", card_id, "due_complete", True)


if __name__ == "__main__":
    server.run(transport="stdio")
