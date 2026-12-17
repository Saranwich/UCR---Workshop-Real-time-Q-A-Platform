"""Service layer for assembling real-time session statistics from SQLite."""

import asyncio
from collections import Counter
import hashlib
import logging
import sqlite3

from app.database import participant_repo, session_repo, stats_repo
from app.database.db import open_connection
from app.schemas.realtime import (
    AgentLevel,
    AgentReason,
    AgentResults,
    AgentSummary,
    AgentSummaryResponse,
    LobbyPerson,
    SummaryLevel,
    SummaryPlace,
    WalkPerson,
    WalkResponse,
    ChoiceCount,
    FollowUpStats,
    QuestionResults,
    QuestionSummary,
    SessionStatsResponse,
    UnfinishedResponse,
    UnfinishedStep,
    SessionSummaryResponse,
)
from app.services.export_service import AGENT_TYPES, LEVELS
from app.services.participant_service import QUESTION_TYPE_FREE_TEXT, follow_up_applies
from app.services.reason_wording import reason_label
from app.services.session_service import SessionNotFoundError


# The big screen needs no PIN, so anyone in the room can open it. It only gets results once the host
# locks the question, and a follow-up answered by fewer people than this shows no numbers.
MIN_GROUP_TO_SHOW = 3


def _question_stats(conn: sqlite3.Connection, session_id: str, question: dict) -> tuple[int, QuestionResults, list[FollowUpStats], set[str]]:
    """Return (answered_count, results, follow-up stats, IDs of participants complete on this question)."""
    question_id = question["id"]
    answered_count = stats_repo.count_responses_for_question(conn, session_id, question_id)

    # Follow-ups: who was asked (parent answer includes a trigger) and who answered.
    chosen = stats_repo.list_chosen_choice_ids(conn, session_id, question_id)
    compare_with = question.get("compare_with_question_id")
    previous = stats_repo.list_chosen_choice_ids(conn, session_id, compare_with) if compare_with else {}
    labels = {choice["id"]: choice["label"] for choice in session_repo.list_choices_for_question(conn, question_id)}
    complete = stats_repo.list_responder_ids(conn, session_id, question_id)
    follow_ups: list[FollowUpStats] = []
    for follow_up in session_repo.list_follow_ups(conn, question_id):
        eligible = {pid for pid, picked in chosen.items() if follow_up_applies(follow_up, picked, previous.get(pid))}
        answered = stats_repo.list_responder_ids(conn, session_id, follow_up["id"]) & eligible
        complete -= eligible - answered
        follow_ups.append(FollowUpStats(
            question_id=follow_up["id"],
            text=follow_up["text"].replace("{previous}", "…"),  # filled per person on the phone only
            show_if=follow_up["show_if"],
            show_if_labels=[labels[cid] for cid in follow_up["show_if"] if cid in labels],
            only_if_changed=bool(follow_up["only_if_changed"]),
            only_if_same=bool(follow_up["only_if_same"]),
            eligible_count=len(eligible),
            answered_count=len(answered),
            results=_question_results(conn, session_id, follow_up),
        ))
    return answered_count, _question_results(conn, session_id, question), follow_ups, complete


def build_session_stats(conn: sqlite3.Connection, session_id: str) -> SessionStatsResponse:
    """Build current participant counts and aggregated question results for a session (host view)."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")

    total_participants = stats_repo.count_participants(conn, session_id)
    current_q_id = session["current_question_id"]

    if current_q_id is None:
        return SessionStatsResponse(
            session_id=session_id,
            current_question_id=None,
            total_participants=total_participants,
            answered_count=0,
            results=None,
        )

    question = participant_repo.get_question(conn, current_q_id)
    assert question is not None
    if question["type"] == "scene":  # nothing to answer: no results, no completion
        return SessionStatsResponse(
            session_id=session_id,
            current_question_id=current_q_id,
            total_participants=total_participants,
            answered_count=0,
            results=None,
        )
    answered_count, results, follow_ups, complete = _question_stats(conn, session_id, question)
    changed_count, compared_count = _changed_counts(conn, session_id, question)

    return SessionStatsResponse(
        session_id=session_id,
        current_question_id=current_q_id,
        total_participants=total_participants,
        answered_count=answered_count,
        results=results,
        follow_ups=follow_ups,
        complete_count=len(complete),
        is_complete=total_participants > 0 and len(complete) >= total_participants,
        revealed=participant_repo.is_question_locked(conn, session_id, current_q_id),
        changed_count=changed_count,
        compared_count=compared_count,
        by_agent=_by_agent(conn, session_id, question),
        live=_after_routine(conn, question),
    )


ROUTINE_SUFFIX = "_q1_routine"
OTHER_REASON = "อื่น ๆ"  # a typed reason next to the ticks
NO_AGENT_LABEL = "ยังไม่ได้ตอบข้อ ตอนกลางวันทำอะไร"


def _after_routine(conn: sqlite3.Connection, question: dict) -> bool:
    """A choice question asked after the daily-routine question (a place at some hazard level)."""
    if question["type"] in (QUESTION_TYPE_FREE_TEXT, "scene"):
        return False
    steps = session_repo.list_questions_for_set(conn, question["question_set_id"])
    routine = next((q for q in steps if q["id"].endswith(ROUTINE_SUFFIX)), None)
    return routine is not None and question["order_index"] > routine["order_index"]


def _by_agent(conn: sqlite3.Connection, session_id: str, question: dict) -> list[AgentResults]:
    """Answers to a choice question asked after the daily-routine question, split by each person's routine answer
    (their agent type). Groups nobody in are left out."""
    if question["type"] == QUESTION_TYPE_FREE_TEXT or question["type"] == "scene":
        return []
    steps = session_repo.list_questions_for_set(conn, question["question_set_id"])
    routine = next((q for q in steps if q["id"].endswith(ROUTINE_SUFFIX)), None)
    if routine is None or question["order_index"] <= routine["order_index"]:
        return []

    agents, agent_of = _agent_of(conn, session_id, routine)  # agents in order: Agent 1, 2, ...
    choices = session_repo.list_choices_for_question(conn, question["id"])
    chosen = stats_repo.list_chosen_choice_ids(conn, session_id, question["id"])

    def group(agent: int | None, choice_id: str | None, label: str) -> AgentResults | None:
        people = [picked for pid, picked in chosen.items() if agent_of.get(pid) == choice_id]
        if not people:
            return None
        counts = [ChoiceCount(choice_id=c["id"], label=c["label"], count=sum(c["id"] in p for p in people)) for c in choices]
        return AgentResults(agent=agent, choice_id=choice_id, label=label, answered_count=len(people), choice_counts=counts)

    groups = [group(n, a["id"], AGENT_TYPES.get(a["id"], a["label"])) for n, a in enumerate(agents, start=1)]
    groups.append(group(None, None, NO_AGENT_LABEL))
    return [g for g in groups if g is not None]


def _changed_counts(conn: sqlite3.Connection, session_id: str, question: dict) -> tuple[int | None, int | None]:
    """(changed, compared): of the people who answered this question and the one it is compared with, how many differ."""
    compare_with = question.get("compare_with_question_id")
    if not compare_with:
        return None, None
    now = stats_repo.list_chosen_choice_ids(conn, session_id, question["id"])
    before = stats_repo.list_chosen_choice_ids(conn, session_id, compare_with)
    both = now.keys() & before.keys()
    return sum(1 for pid in both if now[pid] != before[pid]), len(both)


def _agent_of(conn: sqlite3.Connection, session_id: str, routine: dict) -> tuple[list[dict], dict[str, str]]:
    """(routine choices in order, participant id -> their routine choice); several picks give the first."""
    agents = session_repo.list_choices_for_question(conn, routine["id"])
    rank = {c["id"]: i for i, c in enumerate(agents)}
    chosen = stats_repo.list_chosen_choice_ids(conn, session_id, routine["id"])
    return agents, {pid: min(picked, key=lambda cid: rank.get(cid, len(rank))) for pid, picked in chosen.items() if picked}


def build_agent_summary(conn: sqlite3.Connection, session_id: str, question_id: str | None = None,
                        hazard: str | None = None) -> AgentSummaryResponse:
    """For each agent type: where its people chose to be at each locked level after the routine question, the most
    chosen place, and the reasons they gave. Every group is shown, however small (asked for by the workshop team).
    With a hazard ("ความร้อน" or "น้ำท่วม") only that hazard's levels count, for the end-of-session recap per hazard."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    steps = session_repo.list_questions_for_set(conn, session["question_set_id"])
    routine = next((q for q in steps if q["id"].endswith(ROUTINE_SUFFIX)), None)
    empty = AgentSummaryResponse(session_id=session_id, title=session["title"], places=[], levels=[], agents=[])
    if routine is None:
        return empty
    locked = _closed_question_ids(conn, session)
    # Locked levels (every answered one once the session has ended), and the one the room is answering now when it is asked for (the big screen shows it live).
    live = question_id if question_id is not None and question_id == session["current_question_id"] else None
    level_qs = [q for q in steps if q["order_index"] > routine["order_index"] and (q["id"] in locked or q["id"] == live)
                and q["type"] not in (QUESTION_TYPE_FREE_TEXT, "scene") and question_id in (None, q["id"])]
    agents, agent_of = _agent_of(conn, session_id, routine)

    places: dict[str, str] = {}
    levels: list[SummaryLevel] = []
    level_data = []  # (question id, choices, pid -> picks, reasons [(pid, place id, label)])
    meta = {suffix: (name, level, title) for suffix, name, level, _scene, title, _c in LEVELS}
    for q in level_qs:
        known = next((m for suffix, m in meta.items() if q["id"].endswith("_" + suffix)), None)
        if hazard is not None and (known is None or known[0] != hazard):
            continue
        choices = session_repo.list_choices_for_question(conn, q["id"])
        for c in choices:
            places.setdefault(c["id"], c["label"])
        levels.append(SummaryLevel(question_id=q["id"], hazard=f"{known[0]} {known[1]}" if known else "", title=known[2] if known else q["text"]))
        # Reasons are the choices people picked (the model's factors are for the export only), each person once per
        # choice, in the movers' wording: a stayer's reworded choice has the same id, so it counts with it. Under each
        # place they are the ones given for it (the trigger choice of the reason question).
        chosen_now = stats_repo.list_chosen_choice_ids(conn, session_id, q["id"])
        compare_with = q.get("compare_with_question_id")
        before = stats_repo.list_chosen_choice_ids(conn, session_id, compare_with) if compare_with else {}
        reasons: set[tuple[str, str]] = set()  # (pid, choice label)
        by_place: set[tuple[str, str, str]] = set()  # (pid, place, choice label)
        follow_ups = sorted(session_repo.list_follow_ups(conn, q["id"]), key=lambda f: bool(f.get("only_if_same")))
        wording: dict[tuple[str, str], str] = {}  # (place, choice id) -> label, the movers' wording first
        for f in follow_ups:
            if f["type"] == QUESTION_TYPE_FREE_TEXT or not f["show_if"]:
                continue
            labels = {c["id"]: c["label"] for c in session_repo.list_choices_for_question(conn, f["id"])}
            for place in f["show_if"]:
                for cid, label in labels.items():
                    wording.setdefault((place, cid), label)
            for pid, (picked, typed) in stats_repo.list_answers(conn, session_id, f["id"]).items():
                now = chosen_now.get(pid, set())
                if not follow_up_applies(f, now, before.get(pid) if compare_with else None):
                    continue  # given for a place they then left, or as a mover/stayer they turned out not to be
                left = before.get(pid) if compare_with else None
                for place in set(f["show_if"]) & now:
                    for said in {reason_label(f["id"], cid, wording[(place, cid)], left) for cid in picked if cid in labels} | ({OTHER_REASON} if typed else set()):
                        reasons.add((pid, said))
                        by_place.add((pid, place, said))
        level_data.append((q["id"], chosen_now, reasons, by_place))

    groups = [(n, a["id"], AGENT_TYPES.get(a["id"], a["label"])) for n, a in enumerate(agents, start=1)]
    answered_anything = {pid for _qid, chosen, _r, _p in level_data for pid in chosen}
    groups.append((None, None, NO_AGENT_LABEL))
    result = []
    for n, choice_id, label in groups:
        members = {pid for pid, a in agent_of.items() if a == choice_id} if choice_id else answered_anything - agent_of.keys()
        if not members:
            continue
        agent_levels, reason_counts, reasoned = [], Counter(), 0
        for qid, chosen, reasons, by_place in level_data:
            counts = Counter(cid for pid, picks in chosen.items() if pid in members for cid in picks)
            most = max(counts.values(), default=0)
            place_reasons: dict[str, Counter] = {}
            place_people: dict[str, set[str]] = {}
            for pid, place, said in by_place:
                if pid in members:
                    place_reasons.setdefault(place, Counter())[said] += 1
                    place_people.setdefault(place, set()).add(pid)
            agent_levels.append(AgentLevel(
                question_id=qid, answered_count=sum(1 for pid in chosen if pid in members), counts=dict(counts),
                top=[cid for cid in places if most and counts.get(cid) == most],
                reasons={place: [AgentReason(label=f, count=k) for f, k in c.most_common()] for place, c in place_reasons.items()},
                reasoned={place: len(people) for place, people in place_people.items()},
            ))
            reason_counts.update(said for pid, said in reasons if pid in members)
            reasoned += len({pid for pid, _said in reasons if pid in members})
        result.append(AgentSummary(
            agent=n, choice_id=choice_id, label=label, people=len(members), levels=agent_levels,
            reasons=[AgentReason(label=said, count=k) for said, k in reason_counts.most_common()], reasoned=reasoned,
        ))
    return AgentSummaryResponse(
        session_id=session_id, title=session["title"],
        places=[SummaryPlace(choice_id=cid, label=lab) for cid, lab in places.items()], levels=levels, agents=result,
    )


def build_combined_agent_summary(conn: sqlite3.Connection, session_ids: list[str], hazard: str | None = None) -> AgentSummaryResponse:
    """Several sessions (one per community) as one room: build_agent_summary for each, added up per agent type.
    A level counts once any of the sessions has locked it."""
    parts = [build_agent_summary(conn, sid, None, hazard) for sid in session_ids]
    places: dict[str, str] = {}
    levels: dict[str, SummaryLevel] = {}
    for part in parts:
        for pl in part.places:
            places.setdefault(pl.choice_id, pl.label)
        for lv in part.levels:
            levels.setdefault(lv.question_id, lv)
    if levels:
        marks = ",".join("?" * len(levels))
        order = dict(conn.execute(f"SELECT id, order_index FROM questions WHERE id IN ({marks})", list(levels)).fetchall())
        levels = dict(sorted(levels.items(), key=lambda kv: order.get(kv[0], 0)))

    merged: dict[str | None, dict] = {}
    for part in parts:
        for g in part.agents:
            m = merged.setdefault(g.choice_id, {"agent": g.agent, "label": g.label, "people": 0, "levels": {}, "reasons": Counter(),
                                                       "reasoned": 0})
            m["people"] += g.people
            m["reasoned"] += g.reasoned
            for lv in g.levels:
                acc = m["levels"].setdefault(lv.question_id, [0, Counter(), {}, Counter()])
                acc[0] += lv.answered_count
                acc[1].update(lv.counts)
                for place, rs in lv.reasons.items():
                    acc[2].setdefault(place, Counter()).update({r.label: r.count for r in rs})
                acc[3].update(lv.reasoned)
            m["reasons"].update({r.label: r.count for r in g.reasons})
    agents = []
    for choice_id, m in sorted(merged.items(), key=lambda kv: (kv[1]["agent"] is None, kv[1]["agent"] or 0)):
        agent_levels = []
        for qid in levels:
            answered, counts, place_reasons, reasoned = m["levels"].get(qid, [0, Counter(), {}, Counter()])
            most = max(counts.values(), default=0)
            agent_levels.append(AgentLevel(
                question_id=qid, answered_count=answered, counts=dict(counts),
                top=[cid for cid in places if most and counts.get(cid) == most],
                reasons={place: [AgentReason(label=f, count=k) for f, k in c.most_common()] for place, c in place_reasons.items()},
                reasoned=dict(reasoned),
            ))
        agents.append(AgentSummary(
            agent=m["agent"], choice_id=choice_id, label=m["label"], people=m["people"], levels=agent_levels,
            reasons=[AgentReason(label=label, count=k) for label, k in m["reasons"].most_common()], reasoned=m["reasoned"],
        ))
    return AgentSummaryResponse(
        session_id=",".join(session_ids), title="สรุปรวม",
        places=[SummaryPlace(choice_id=cid, label=lab) for cid, lab in places.items()], levels=list(levels.values()), agents=agents,
    )


def build_combined_walk(conn: sqlite3.Connection, session_ids: list[str], question_id: str) -> WalkResponse:
    """Several sessions as one room on the map: everyone from each session's walk for this question."""
    parts = [build_walk(conn, sid, question_id) for sid in session_ids]
    shown = [w for w in parts if w.places]
    if not shown:
        return WalkResponse(question_id=question_id, places=[], people=[])
    return WalkResponse(question_id=question_id, first_level=shown[0].first_level, places=shown[0].places,
                        people=[person for w in shown for person in w.people])


def _screen_follow_ups(follow_ups: list[FollowUpStats]) -> list[FollowUpStats]:
    return [
        f.model_copy(update={"results": None, "small_group": True}) if f.answered_count < MIN_GROUP_TO_SHOW else f
        for f in follow_ups
    ]


logger = logging.getLogger(__name__)

# A room answering together sends one answer after another; the stats are rebuilt for the whole room each time
# (~20 ms for 80 people). They are sent at most once per BROADCAST_DELAY_S per session instead, built off the event
# loop, so a burst of answers costs one rebuild and the server keeps taking requests meanwhile.
BROADCAST_DELAY_S = 0.25
_queued: set[str] = set()
_tasks: set[asyncio.Task] = set()  # held so a pending broadcast is not garbage-collected


def _build_from_path(db_path: str, session_id: str) -> SessionStatsResponse:
    conn = open_connection(db_path)
    try:
        return build_session_stats(conn, session_id)
    finally:
        conn.close()


async def broadcast(ws_manager, conn: sqlite3.Connection, session_id: str) -> None:
    """Broadcast fresh stats: everything to the host, the big-screen copy to screens (coalesced, see above)."""
    db_path = conn.execute("PRAGMA database_list").fetchone()[2]
    if not db_path:  # an in-memory database cannot be reopened: send now
        stats = build_session_stats(conn, session_id)
        await ws_manager.broadcast_stats(session_id, stats, for_screen(stats))
        return
    if session_id in _queued:
        return  # the update already on its way is built after this answer, so it includes it

    async def send_later() -> None:
        try:
            await asyncio.sleep(BROADCAST_DELAY_S)
        finally:
            _queued.discard(session_id)  # answers from here on queue the next update
        try:
            stats = await asyncio.to_thread(_build_from_path, db_path, session_id)
            await ws_manager.broadcast_stats(session_id, stats, for_screen(stats))
        except Exception:
            logger.exception("stats broadcast failed for %s", session_id)

    _queued.add(session_id)
    task = asyncio.create_task(send_later())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def for_screen(stats: SessionStatsResponse) -> SessionStatsResponse:
    """Big-screen copy of the host stats: counts only until the question is locked, small follow-ups hidden.
    A place question after the daily-routine question (one split by agent) is shown live while people answer: the
    room watches everyone's character walk to their place (asked for by the workshop team)."""
    if not stats.revealed and not stats.live:
        return stats.model_copy(update={"results": None, "follow_ups": [], "changed_count": None, "compared_count": None,
                                        "by_agent": []})
    # Every agent group is shown with its numbers, however small (asked for by the workshop team).
    return stats.model_copy(update={"follow_ups": _screen_follow_ups(stats.follow_ups)})


def build_unfinished(conn: sqlite3.Connection, session_id: str) -> UnfinishedResponse:
    """Per question the room has been asked (locked, answered by someone, or on screen now), how many participants
    have not answered it in full; and how many question steps were never reached."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    total = stats_repo.count_participants(conn, session_id)
    asked = set(session_repo.list_locked_question_ids(conn, session_id))
    asked |= {row[0] for row in conn.execute("SELECT DISTINCT question_id FROM responses WHERE session_id = ?", (session_id,))}
    if session["current_question_id"]:
        asked.add(session["current_question_id"])
    questions = [q for q in session_repo.list_questions_for_set(conn, session["question_set_id"]) if q["type"] != "scene"]
    steps, not_asked = [], 0
    for index, q in enumerate(questions, start=1):
        if q["id"] not in asked:
            not_asked += 1
            continue
        complete = _question_stats(conn, session_id, q)[3]
        if total - len(complete) > 0:
            steps.append(UnfinishedStep(question_id=q["id"], index=index, text=q["text"], missing=total - len(complete)))
    return UnfinishedResponse(session_id=session_id, total_participants=total, steps=steps, not_asked=not_asked)


def _closed_question_ids(conn: sqlite3.Connection, session: dict) -> set[str]:
    """Questions whose results may be shown: the locked ones and, once the session has ended, every question anyone
    answered (a level the host moved past without Lock & Reveal still belongs in the end-of-session recap)."""
    closed = set(session_repo.list_locked_question_ids(conn, session["id"]))
    if session["status"] == "ENDED":
        closed |= {row[0] for row in conn.execute("SELECT DISTINCT question_id FROM responses WHERE session_id = ?", (session["id"],))}
    return closed


def build_summary(conn: sqlite3.Connection, session_id: str) -> SessionSummaryResponse:
    """Results of every locked main question, with the same rules as the big screen."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    locked = _closed_question_ids(conn, session)
    questions = []
    asked = [q for q in session_repo.list_questions_for_set(conn, session["question_set_id"]) if q["type"] != "scene"]
    for index, question in enumerate(asked, start=1):  # numbered among question steps, as the room saw them
        if question["id"] not in locked:
            continue
        answered_count, results, follow_ups, _ = _question_stats(conn, session_id, question)
        questions.append(QuestionSummary(
            question_id=question["id"],
            index=index,
            text=question["text"],
            answered_count=answered_count,
            results=results,
            follow_ups=_screen_follow_ups(follow_ups),
            by_agent=_by_agent(conn, session_id, question),
        ))
    return SessionSummaryResponse(session_id=session_id, title=session["title"], questions=questions)


def _question_results(conn: sqlite3.Connection, session_id: str, question: dict) -> QuestionResults:
    if question["type"] == QUESTION_TYPE_FREE_TEXT:
        choice_counts: list[ChoiceCount] = []
        free_text_answers = stats_repo.list_free_text_answers(conn, session_id, question["id"])
    else:
        raw_counts = stats_repo.list_choice_counts(conn, session_id, question["id"])
        choice_counts = [ChoiceCount(**item) for item in raw_counts]
        free_text_answers = []
    return QuestionResults(
        question_id=question["id"],
        question_type=question["type"],
        choice_counts=choice_counts,
        free_text_answers=free_text_answers,
    )


AVATAR_PRESETS = ("short", "bun", "long", "cap", "hat", "glasses")  # same order as PRESETS in frontend/avatar.js


def _default_avatar(participant_id: str) -> str:
    """The preset a phone shows when its owner did not pick one (presetFor in participant.js)."""
    h = 0
    for ch in participant_id:
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return AVATAR_PRESETS[h % len(AVATAR_PRESETS)]


def _person_key(session_id: str, participant_id: str) -> str:
    return hashlib.sha256(f"{session_id}:{participant_id}".encode()).hexdigest()[:12]


def list_lobby(conn: sqlite3.Connection, session_id: str) -> list[LobbyPerson]:
    """Everyone who has joined, in join order, with the character and name the big screen shows while waiting."""
    if session_repo.get_session(conn, session_id) is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    rows = conn.execute(
        "SELECT id, nickname, avatar FROM participants WHERE session_id = ? ORDER BY created_at, rowid", (session_id,)
    ).fetchall()
    return [LobbyPerson(key=_person_key(session_id, row["id"]), nickname=row["nickname"] or "",
                        avatar=row["avatar"] or _default_avatar(row["id"])) for row in rows]


def build_walk(conn: sqlite3.Connection, session_id: str, question_id: str) -> WalkResponse:
    """Everyone on a place question's map: where they were before, where they are now, and why they moved.
    The big screen walks their characters across a little map, live while the room answers. After a hazard's first
    level, those who answered the level before but not this one yet stand where they were (answered=False), so the
    characters stay on the map from level to level. Those who picked a place but have not finished the reason
    questions it brings up are pending. Empty for a question that is neither locked nor the current one."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    steps = session_repo.list_questions_for_set(conn, session["question_set_id"])
    q = next((s for s in steps if s["id"] == question_id), None)
    empty = WalkResponse(question_id=question_id, places=[], people=[])
    locked = question_id in _closed_question_ids(conn, session)
    shown = question_id == session["current_question_id"] or locked
    if q is None or q["type"] in (QUESTION_TYPE_FREE_TEXT, "scene") or not shown:
        return empty
    choices = session_repo.list_choices_for_question(conn, q["id"])
    if not choices:
        return empty
    rank = {c["id"]: i for i, c in enumerate(choices)}
    first = lambda picked: min(picked, key=lambda cid: rank.get(cid, len(rank)))  # noqa: E731
    picks = {pid: p for pid, p in stats_repo.list_chosen_choice_ids(conn, session_id, q["id"]).items() if p}
    now = {pid: first(p) for pid, p in picks.items()}
    before_picks: dict[str, set[str]] = {}
    if q.get("compare_with_question_id"):
        before_picks = {pid: p for pid, p in stats_repo.list_chosen_choice_ids(conn, session_id, q["compare_with_question_id"]).items() if p}
    before = {pid: first(p) for pid, p in before_picks.items()}

    # Not done yet: a follow-up their answer brings up (as on their phone) is still unanswered. Only while the
    # question is open: once it is closed, whoever skipped a reason simply has none.
    follow_ups = session_repo.list_follow_ups(conn, q["id"])
    answered_follow_ups = {f["id"]: stats_repo.list_answers(conn, session_id, f["id"]) for f in follow_ups}
    pending = set() if locked or session["status"] == "ENDED" else {
        pid for pid, picked in picks.items()
        if any(follow_up_applies(f, picked, before_picks.get(pid) if q.get("compare_with_question_id") else None)
               and pid not in answered_follow_ups[f["id"]] for f in follow_ups)
    }

    # Why they are there: the reason follow-up shown for their place, every reason ticked (in order) then the typed one.
    why: dict[str, list[str]] = {}
    for f in follow_ups:
        if f["type"] == QUESTION_TYPE_FREE_TEXT or not f["show_if"]:
            continue
        labels = session_repo.list_choices_for_question(conn, f["id"])
        for pid, (picked, typed) in answered_follow_ups[f["id"]].items():
            if pid in why or now.get(pid) not in f["show_if"]:
                continue
            if q.get("compare_with_question_id") and not follow_up_applies(f, picks.get(pid, set()), before_picks.get(pid)):
                continue  # answered before they changed their place: not why they are here now
            left = before_picks.get(pid) if q.get("compare_with_question_id") else None
            given = [reason_label(f["id"], c["id"], c["label"], left) for c in labels if c["id"] in picked] + ([typed] if typed else [])
            if given:
                why[pid] = given

    routine = next((s for s in steps if s["id"].endswith(ROUTINE_SUFFIX)), None)
    agent_of = _agent_of(conn, session_id, routine)[1] if routine else {}
    rows = conn.execute(
        "SELECT id, nickname, avatar FROM participants WHERE session_id = ? ORDER BY created_at, rowid", (session_id,)
    ).fetchall()
    people = []
    for row in rows:
        pid = row["id"]
        if pid not in now and pid not in before:
            continue
        start = before.get(pid, choices[0]["id"])
        end = now.get(pid, start)  # not answered yet: where they were
        moved = start != end
        people.append(WalkPerson(
            key=_person_key(session_id, pid),
            nickname=row["nickname"] or "", avatar=row["avatar"] or _default_avatar(pid), agent=agent_of.get(pid),
            from_place=start, to_place=end, reason=why[pid][0] if pid in why else None, reasons=why.get(pid, []),
            answered=pid in now, pending=pid in pending,
        ))
    return WalkResponse(question_id=question_id, first_level=not q.get("compare_with_question_id"),
                        places=[SummaryPlace(choice_id=c["id"], label=c["label"]) for c in choices], people=people)
