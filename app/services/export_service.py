"""Export workshop answers in the format the agent-based model reads.

Covers the hazard-level set of the 19 Dec workshop (บ้านอยู่เย็น): a daily-routine question, 3 heat and 5 flood
levels each asking "where will you be?", reason follow-ups per place (asked of everyone on a hazard's first
level, then only of people who moved) and a typed "where?" for "elsewhere". Questions are found by id suffix,
so any id prefix works. The output files and columns match the model's import files:

- responses.csv               one row per person per level
- choices_by_person.csv       one row per person, the place at each level and the first level they left home
- decision_rules.csv          per level and place: count, share, reasons given, typed places
- decision_rules_by_type.csv  the same split by agent type (a person with several types counts in each)
- participants.csv            who each person code is: nickname, age and agent type (not a model file; kept apart so the
                              model files carry no names)

Several sessions (one per community) are combined, so the rule files count everyone, as in one room, and
person codes (P00, P01, ...) run on across sessions so no two people share one.
"""

from collections import Counter
import csv
from dataclasses import dataclass
from datetime import datetime
import hashlib
import io
import sqlite3

from app.database import session_repo
from app.services.reason_wording import reason_label
from app.services.session_service import SessionNotFoundError


class ExportNotSupportedError(Exception):
    """The session's question set is not a hazard-level set this export understands."""


# Level question id suffix -> hazard, level, scene, title, condition (as in the model's files).
LEVELS = [
    ("heat1", "ความร้อน", "1/3", "heat_base", "ร้อนแบบทุกวันนี้", "สภาพปัจจุบัน"),
    ("heat2", "ความร้อน", "2/3", "heat_hot", "ร้อนกว่าเดิม", "ร้อนมากขึ้น"),
    ("heat3", "ความร้อน", "3/3", "heat_wave", "ร้อนหลายวันติดกัน", "ร้อนต่อเนื่องยาวขึ้น"),
    ("flood1", "น้ำท่วม", "1/5", "flood_walk", "น้ำท่วมทางเดิน", "น้ำท่วมทางเดิน ไม่เข้าบ้าน; ไม่กี่ชั่วโมง"),
    ("flood2", "น้ำท่วม", "2/5", "flood_ankle", "น้ำเข้าบ้านถึงข้อเท้า", "น้ำเข้าบ้านระดับข้อเท้า; ไม่กี่ชั่วโมง"),
    ("flood3", "น้ำท่วม", "3/5", "flood_knee", "น้ำเข้าบ้านถึงเข่า", "น้ำเข้าบ้านระดับเข่า; ไม่กี่ชั่วโมง"),
    ("flood4", "น้ำท่วม", "4/5", "flood_day", "น้ำถึงเข่า ขังทั้งวัน", "น้ำเข้าบ้านระดับเข่า; ขังเป็นวัน"),
    ("flood5", "น้ำท่วม", "5/5", "flood_days", "น้ำถึงเข่า ขังหลายวัน", "น้ำเข้าบ้านระดับเข่า; ขังหลายวันติดกัน"),
]
HOME = "home"
SHORT_PLACE = {"home": "อยู่บ้าน", "park": "สวนหย่อม", "center": "ศูนย์ชุมชน", "elsewhere": "ที่อื่น"}
AGENT_TYPES = {  # routine choice id -> agent type name in the model
    "out_work": "คนทั่วไป ทำงานนอกบ้าน",
    "carer": "มีกลุ่มเปราะบางในบ้าน ต้องมีคนอยู่บ้านทั้งวัน",
    "home_work": "หัวหน้าครัวเรือน ทำงานอยู่บ้าน",
    "elder_carer": "ผู้สูงวัยดูแลผู้ป่วยติดเตียง (เปราะบางซ้ำซ้อน)",
    "other": "อื่น ๆ",
}
FACTORS = {  # reason choice id -> factor name in the model
    "indoor": "สภาพภายในบ้าน (ร้อน / น้ำเข้า)",
    "indoor_fan": "สภาพภายในบ้าน (ร้อน / น้ำเข้า)",
    "indoor_ac": "สภาพภายในบ้าน (ร้อน / น้ำเข้า)",
    "comfort": "ความสบายของพื้นที่",
    "distance": "ระยะทางและร่มเงา (ลุยน้ำ)",
    "crowd": "จำนวนคนในพื้นที่",
    "activity": "กิจกรรมที่กำลังทำ",
    "care": "ภาระดูแลครอบครัว",
    "cost": "ค่าใช้จ่าย",
    "preference": "ความชอบส่วนบุคคล (ห่วงบ้าน ห่วงของ)",
}
# Tags the note-taker picks from, spelled as in the model's discussion-notes file.
NOTE_TAGS = [
    "อยากไปแต่ไปไม่ได้",
    "สภาพภายในบ้าน (ร้อน / น้ำเข้า)",
    "ความสบายของพื้นที่",
    "ระยะทางและร่มเงา (ต้องลุยน้ำ)",
    "จำนวนคนในพื้นที่",
    "กิจกรรมที่กำลังทำ",
    "ภาระดูแลครอบครัว",
    "ค่าใช้จ่าย",
    "ความชอบส่วนบุคคล (ห่วงบ้าน ห่วงของ)",
    "อื่น ๆ",
]
OTHER_REASON = "อื่น ๆ"  # a reason typed next to the ticks
COMMUNITY_BY_GROUP = {"lf": "ชุมชนหลังแฟลตร่วมพัฒนา", "krt": "ชุมชนคนรักถิ่น", "agency": "หน่วยงาน"}
WHY_FIRST = "เหตุผลตั้งต้น"
WHY_MOVED = "เหตุผลที่เปลี่ยนที่"
WHY_STAYED = "เหตุผลที่อยู่ที่เดิม"  # not in the model's sample files: stayers were not asked there
NEVER_LEFT = "ไม่ออกจากบ้านเลย"

RESPONSES_COLUMNS = ["session", "code", "home_community", "agent_type", "n_types", "profile_other", "hazard", "level",
                     "scene", "title", "choice", "why_kind", "prev_place", "reasons", "factors", "other", "first_choice",
                     "edits", "condition", "round", "previous_round", "created", "updated"]
RULES_COLUMNS = ["hazard", "level", "scene", "title", "reconsider", "condition", "choice", "count", "n", "share",
                 "reasons", "typed", "round"]
RULES_BY_TYPE_COLUMNS = ["hazard", "level", "scene", "title", "reconsider", "agent_type", "choice", "count", "n_type",
                         "share", "factors", "condition", "round"]


@dataclass
class _Answer:
    choice_ids: list[str]
    text: str | None
    created_at: str | None
    updated_at: str
    first_choice_id: str | None
    edit_count: int


@dataclass
class _Person:
    session_id: str
    code: str
    pid: str
    community: str
    types: list[str]
    profile_other: str


def round_id(question_id: str) -> str:
    """A stable id for one level, the same in every file and every session of a set."""
    return hashlib.sha1(question_id.encode("utf-8")).hexdigest()[:10]


def _share(count: int, n: int) -> str:
    return f"{count / n:.3f}".rstrip("0").rstrip(".") if n else "0"


def _stamp(value: str | None) -> str:
    """Our ISO timestamps (microseconds, +00:00) in the model's form: 2026-12-15T15:25:27Z."""
    if not value:
        return ""
    return datetime.fromisoformat(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def _counted(counter: Counter, order: list[str]) -> str:
    """'label (n) | ...', most often first; ties keep the given order."""
    rank = {label: i for i, label in enumerate(order)}
    items = sorted(counter.items(), key=lambda kv: (-kv[1], rank.get(kv[0], len(rank))))
    return " | ".join(f"{label} ({n})" for label, n in items)


def _csv(header: list[str], rows: list[list], quote_header: bool = False) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n")
    if quote_header:
        writer.writerow(header)
    else:
        out.write(",".join(header) + "\n")
    writer.writerows([[str(v) for v in row] for row in rows])
    return ("﻿" + out.getvalue().rstrip("\n")).encode("utf-8")


def _find(questions: list[dict], suffix: str) -> dict | None:
    return next((q for q in questions if q["id"].endswith("_" + suffix)), None)


def _answers(conn: sqlite3.Connection, session_id: str) -> dict[tuple[str, str], _Answer]:
    rows = conn.execute(
        """
        SELECT r.id, r.participant_id, r.question_id, r.answer_text, r.created_at, r.updated_at,
               r.first_choice_id, r.edit_count, rc.choice_id
        FROM responses AS r
        LEFT JOIN response_choices AS rc ON rc.response_id = r.id
        LEFT JOIN choices AS c ON c.question_id = rc.question_id AND c.id = rc.choice_id
        WHERE r.session_id = ?
        ORDER BY r.id, c.order_index
        """,
        (session_id,),
    ).fetchall()
    answers: dict[tuple[str, str], _Answer] = {}
    for row in rows:
        key = (row["participant_id"], row["question_id"])
        if key not in answers:
            answers[key] = _Answer([], row["answer_text"], row["created_at"], row["updated_at"],
                                   row["first_choice_id"], row["edit_count"])
        if row["choice_id"] is not None:
            answers[key].choice_ids.append(row["choice_id"])
    return answers


def build_export(conn: sqlite3.Connection, session_ids: list[str]) -> dict[str, bytes]:
    """Return {file name: content} for the given sessions, combined."""
    if not session_ids:
        raise ExportNotSupportedError("No sessions given")
    sessions = []
    for sid in session_ids:
        session = session_repo.get_session(conn, sid)
        if session is None:
            raise SessionNotFoundError(f"Session '{sid}' not found")
        sessions.append(session)

    response_rows: list[list] = []
    by_person_rows: list[list] = []
    participant_rows: list[list] = []
    # Per level, across sessions: (person, place id, reason labels, typed place, factors).
    picks: dict[str, list[tuple[_Person, str, list[str], str | None, list[str]]]] = {suffix: [] for suffix, *_ in LEVELS}
    level_meta: dict[str, tuple[dict, dict[str, str]]] = {}  # suffix -> (question, place labels)
    number = 0

    for session in sessions:
        sid = session["id"]
        questions = session_repo.list_questions_for_set(conn, session["question_set_id"])
        routine = _find(questions, "q1_routine")
        found = {suffix: _find(questions, suffix) for suffix, *_ in LEVELS}
        if routine is None or any(q is None for q in found.values()):
            raise ExportNotSupportedError(
                f"Session '{sid}' does not use the hazard-level question set (q1_routine, heat1-3, flood1-5)"
            )
        levels: dict[str, dict] = {suffix: q for suffix, q in found.items() if q is not None}
        community_q = _find(questions, "q1_community")
        labels = {
            q["id"]: {c["id"]: c["label"] for c in session_repo.list_choices_for_question(conn, q["id"])}
            for q in [routine, *levels.values()] + ([community_q] if community_q else [])
        }
        reason_labels: dict[str, dict[str, str]] = {}
        for q in levels.values():
            for f in session_repo.list_follow_ups(conn, q["id"]):
                reason_labels[f["id"]] = {c["id"]: c["label"] for c in session_repo.list_choices_for_question(conn, f["id"])}
        for suffix, q in levels.items():
            level_meta.setdefault(suffix, (q, labels[q["id"]]))

        answers = _answers(conn, sid)
        participants = conn.execute(
            "SELECT id, age, nickname FROM participants WHERE session_id = ? ORDER BY created_at, rowid", (sid,)
        ).fetchall()
        for prow in participants:
            pid = prow["id"]
            routine_answer = answers.get((pid, routine["id"]))
            types = [AGENT_TYPES.get(cid, labels[routine["id"]].get(cid, cid)) for cid in (routine_answer.choice_ids if routine_answer else [])]
            other_answer = answers.get((pid, routine["id"] + "_other"))
            if community_q is not None:
                community_answer = answers.get((pid, community_q["id"]))
                community = labels[community_q["id"]].get(community_answer.choice_ids[0], "") if community_answer and community_answer.choice_ids else ""
            else:
                community = COMMUNITY_BY_GROUP.get(session["group_code"] or "", "")
            person = _Person(sid, f"P{number:02d}", pid, community, types, (other_answer.text or "") if other_answer else "")
            number += 1
            participant_rows.append([sid, person.code, prow["nickname"] or "", prow["age"], community, " | ".join(types)])

            places: dict[str, str] = {}  # suffix -> place choice id
            for suffix, hazard, level, scene, title, condition in LEVELS:
                q = levels[suffix]
                answer = answers.get((pid, q["id"]))
                if answer is None or not answer.choice_ids:
                    continue
                place = answer.choice_ids[0]
                places[suffix] = place
                previous = None
                if q.get("compare_with_question_id"):
                    prev_suffix = next(s for s, lq in levels.items() if lq["id"] == q["compare_with_question_id"])
                    previous = places.get(prev_suffix)
                if not q.get("compare_with_question_id"):
                    why_kind, prev_place = WHY_FIRST, ""
                elif previous is not None and previous != place:
                    why_kind, prev_place = WHY_MOVED, SHORT_PLACE.get(previous, previous)
                elif previous is not None and (pid, f"{q['id']}_whystay_{place}") in answers:
                    why_kind, prev_place = WHY_STAYED, SHORT_PLACE.get(previous, previous)
                else:
                    why_kind, prev_place = "", ""
                why_id = f"{q['id']}_{'whystay' if why_kind == WHY_STAYED else 'why'}_{place}"
                why = answers.get((pid, why_id)) if why_kind else None
                # Several reasons may be ticked, plus one typed under "อื่น ๆ".
                reason_ids = why.choice_ids if why else []
                typed_reason = (why.text or "").strip() if why else ""
                reasons = [reason_label(why_id, cid, reason_labels.get(why_id, {}).get(cid, cid), {previous} if previous else None)
                           for cid in reason_ids]  # as the person saw it: a mover's wording names the place they left
                factors = list(dict.fromkeys(FACTORS[cid] for cid in reason_ids if cid in FACTORS))
                if typed_reason:
                    reasons.append(f"{OTHER_REASON}: {typed_reason}")
                    factors.append(OTHER_REASON)
                where = answers.get((pid, f"{q['id']}_where"))
                typed = (where.text or "") if where and place == "elsewhere" else ""
                response_rows.append([
                    sid, person.code, person.community, " | ".join(types), len(types), person.profile_other,
                    hazard, level, scene, title, labels[q["id"]].get(place, place), why_kind, prev_place, " | ".join(reasons),
                    " | ".join(factors), typed,
                    SHORT_PLACE.get(answer.first_choice_id, "") if answer.first_choice_id else "",
                    # Answers given before the app kept edits have no created_at: unknown, not 0.
                    answer.edit_count if answer.created_at else "", condition, round_id(q["id"]), "", _stamp(answer.created_at), _stamp(answer.updated_at),
                ])
                picks[suffix].append((person, place, reasons, typed or None, factors))

            def first_left(hazard_name: str) -> str:
                for suffix, hazard, _level, _scene, title, _condition in LEVELS:
                    if hazard == hazard_name and places.get(suffix) not in (None, HOME):
                        return title
                return NEVER_LEFT

            by_person_rows.append([
                sid, person.code, person.community, " | ".join(types),
                *[labels[levels[s]["id"]].get(places[s], places[s]) if s in places else "" for s, *_ in LEVELS],
                first_left("ความร้อน"), first_left("น้ำท่วม"),
            ])

    # Responses are listed level by level, as in the model's file.
    level_rank = {title: i for i, (*_, title, _c) in enumerate(LEVELS)}
    response_rows.sort(key=lambda r: (level_rank[r[9]], session_ids.index(r[0]), r[1]))

    rules_rows: list[list] = []
    by_type_rows: list[list] = []
    for suffix, hazard, level, scene, title, condition in LEVELS:
        q, place_labels = level_meta[suffix]
        rid = round_id(q["id"])
        level_picks = picks[suffix]
        n = len(level_picks)
        for place, label in place_labels.items():
            chosen = [p for p in level_picks if p[1] == place]
            reason_seq = [r for p in chosen for r in p[2]]
            typed = " | ".join(p[3] for p in chosen if p[3])
            rules_rows.append([hazard, level, scene, title, "false", condition, label, len(chosen), n,
                               _share(len(chosen), n), _counted(Counter(reason_seq), reason_seq), typed, rid])
        for agent_type in list(dict.fromkeys([*AGENT_TYPES.values(), *(t for p in level_picks for t in p[0].types)])):
            of_type = [p for p in level_picks if agent_type in p[0].types]
            for place, label in place_labels.items():
                chosen = [p for p in of_type if p[1] == place]
                if not chosen:
                    continue
                factor_seq = [f for p in chosen for f in p[4]]
                factors = Counter(factor_seq)
                by_type_rows.append([hazard, level, scene, title, "false", agent_type, label, len(chosen), len(of_type),
                                     _share(len(chosen), len(of_type)), _counted(factors, factor_seq),
                                     condition, rid])

    titles = [title for *_, title, _c in LEVELS]
    return {
        "responses.csv": _csv(RESPONSES_COLUMNS, response_rows),
        "choices_by_person.csv": _csv(["session", "code", "home_community", "agent_type", *titles,
                                       "ออกจากบ้านครั้งแรก (ร้อน)", "ออกจากบ้านครั้งแรก (น้ำท่วม)"], by_person_rows, quote_header=True),
        "decision_rules.csv": _csv(RULES_COLUMNS, rules_rows),
        "decision_rules_by_type.csv": _csv(RULES_BY_TYPE_COLUMNS, by_type_rows),
        "participants.csv": _csv(["session", "code", "nickname", "age", "home_community", "agent_type"], participant_rows),
    }
