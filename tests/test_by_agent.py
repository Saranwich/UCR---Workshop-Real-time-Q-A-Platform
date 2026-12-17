"""Results split by agent type (the answer to the daily-routine question) for every question after it."""
from fastapi.testclient import TestClient

from app.services import stats_service
from tests.test_model_export import HOST_HEADERS, _answer, _export, _go, _rows, _session, client  # noqa: F401  (client is a fixture)


def _join(client: TestClient, sid: str, n: int) -> list[str]:
    return [client.post(f"/api/sessions/{sid}/join", json={"age": 40}).json()["participant_id"] for _ in range(n)]


def _host_stats(client: TestClient, sid: str) -> dict:
    with client.websocket_connect(f"/ws/sessions/{sid}?role=host&pin=pin") as ws:
        while True:
            msg = ws.receive_json()
            if msg.get("event") == "stats_updated":
                return msg["data"]


def test_split_by_agent_after_the_routine_question(client: TestClient) -> None:
    sid = _session(client, "lf")
    out, carer, none = _join(client, sid, 3), _join(client, sid, 1), _join(client, sid, 1)
    _go(client, sid, "t_q1_routine")
    for pid in out:
        _answer(client, sid, pid, "t_q1_routine", "out_work")
    _answer(client, sid, carer[0], "t_q1_routine", "carer")
    assert _host_stats(client, sid)["by_agent"] == []  # not on the routine question itself

    _go(client, sid, "t_heat1")
    _answer(client, sid, out[0], "t_heat1", "home")
    _answer(client, sid, out[1], "t_heat1", "park")
    _answer(client, sid, out[2], "t_heat1", "park")
    _answer(client, sid, carer[0], "t_heat1", "home")
    _answer(client, sid, none[0], "t_heat1", "center")
    groups = _host_stats(client, sid)["by_agent"]
    assert [(g["agent"], g["label"], g["answered_count"]) for g in groups] == [
        (1, "คนทั่วไป ทำงานนอกบ้าน", 3),
        (2, "มีกลุ่มเปราะบางในบ้าน ต้องมีคนอยู่บ้านทั้งวัน", 1),
        (None, stats_service.NO_AGENT_LABEL, 1),
    ]
    assert {c["choice_id"]: c["count"] for c in groups[0]["choice_counts"]} == {"home": 1, "park": 2, "center": 0, "elsewhere": 0}

    # Big screen: live while people answer (a place question after the routine one), every group with its numbers.
    live = stats_service.for_screen(stats_service.SessionStatsResponse(**_host_stats(client, sid)))
    assert live.revealed is False and live.live is True and len(live.by_agent) == 3 and live.results is not None
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    screen = stats_service.for_screen(stats_service.SessionStatsResponse(**_host_stats(client, sid))).by_agent
    assert [(g.agent, g.small_group, g.choice_counts is None) for g in screen] == [(1, False, False), (2, False, False), (None, False, False)]

    summary = client.get(f"/api/sessions/{sid}/summary").json()["questions"]
    assert [q["question_id"] for q in summary] == ["t_heat1"]
    assert [g["agent"] for g in summary[0]["by_agent"]] == [1, 2, None]
    assert summary[0]["by_agent"][1]["choice_counts"] is not None


def test_agent_summary_lists_each_agent_with_levels_top_place_and_reasons(client: TestClient) -> None:
    sid = _session(client, "lf")
    a, b, c = _join(client, sid, 3)
    _go(client, sid, "t_q1_routine")
    _answer(client, sid, a, "t_q1_routine", "out_work")
    _answer(client, sid, b, "t_q1_routine", "out_work")
    _answer(client, sid, c, "t_q1_routine", "elder_carer")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat1")
    _answer(client, sid, a, "t_heat1", "home")
    _answer(client, sid, a, "t_heat1_why_home", "indoor")
    _answer(client, sid, b, "t_heat1", "park")
    _answer(client, sid, b, "t_heat1_why_park", "comfort")
    _answer(client, sid, c, "t_heat1", "home")
    _answer(client, sid, c, "t_heat1_why_home", "care")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat2")  # not locked yet: left out
    _answer(client, sid, a, "t_heat2", "center")

    summary = client.get(f"/api/sessions/{sid}/agent-summary").json()
    assert [lv["question_id"] for lv in summary["levels"]] == ["t_heat1"]
    assert summary["levels"][0]["hazard"] == "ความร้อน 1/3" and summary["levels"][0]["title"] == "ร้อนแบบทุกวันนี้"
    assert [p["choice_id"] for p in summary["places"]] == ["home", "park", "center", "elsewhere"]
    agents = {g["agent"]: g for g in summary["agents"]}
    assert set(agents) == {1, 4}  # every agent with people, however small
    assert agents[1]["people"] == 2
    level = agents[1]["levels"][0]
    assert {k: level[k] for k in ("question_id", "answered_count", "counts", "top")} == {
        "question_id": "t_heat1", "answered_count": 2, "counts": {"home": 1, "park": 1}, "top": ["home", "park"]}
    # Each reason sits under the place it was given for, as the choice the person picked (not the model's factor).
    assert level["reasons"] == {"home": [{"label": "reason indoor", "count": 1}],
                                "park": [{"label": "reason comfort", "count": 1}]}
    assert level["reasoned"] == {"home": 1, "park": 1}
    # Reasons come back as the choices people picked; the model's factors are for the export only.
    assert {(r["label"], r["count"]) for r in agents[1]["reasons"]} == {("reason indoor", 1), ("reason comfort", 1)}
    assert agents[4]["levels"][0]["top"] == ["home"] and agents[4]["reasons"] == [{"label": "reason care", "count": 1}]

    one = client.get(f"/api/sessions/{sid}/agent-summary?question=t_heat1").json()
    assert [lv["question_id"] for lv in one["levels"]] == ["t_heat1"]
    assert [lv["question_id"] for lv in client.get(f"/api/sessions/{sid}/agent-summary?question=t_heat2").json()["levels"]] == ["t_heat2"]  # current: live
    assert client.get(f"/api/sessions/{sid}/agent-summary?question=t_flood2").json()["levels"] == []  # neither current nor locked
    assert [lv["question_id"] for lv in client.get(f"/api/sessions/{sid}/agent-summary").json()["levels"]] == ["t_heat1"]  # the recap: locked only
    # One hazard at a time, for the end-of-session recap.
    heat = client.get(f"/api/sessions/{sid}/agent-summary", params={"hazard": "ความร้อน"}).json()
    assert [lv["question_id"] for lv in heat["levels"]] == ["t_heat1"] and len(heat["agents"]) == 2
    flood = client.get(f"/api/sessions/{sid}/agent-summary", params={"hazard": "น้ำท่วม"}).json()
    assert flood["levels"] == [] and all(g["levels"] == [] for g in flood["agents"])


def test_several_reasons_and_a_typed_one_show_as_picked_and_export_as_factors(client: TestClient) -> None:
    sid = _session(client, "lf")
    (a,) = _join(client, sid, 1)
    _go(client, sid, "t_q1_routine")
    _answer(client, sid, a, "t_q1_routine", "out_work")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat1")
    _answer(client, sid, a, "t_heat1", "home")
    res = client.put(f"/api/sessions/{sid}/responses", json={
        "participant_id": a, "question_id": "t_heat1_why_home", "choice_ids": ["indoor", "distance"], "answer_text": "  ห่วงแมว  "})
    assert res.status_code == 200 and res.json()["my_response"]["answer_text"] == "ห่วงแมว"
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)

    reasons = client.get(f"/api/sessions/{sid}/agent-summary").json()["agents"][0]["reasons"]
    assert {(r["label"], r["count"]) for r in reasons} == {("reason indoor", 1), ("reason distance", 1), ("อื่น ๆ", 1)}

    _, rows = _rows(_export(client, sid), "responses.csv")
    heat1 = next(r for r in rows if r["title"] == "ร้อนแบบทุกวันนี้")
    assert heat1["reasons"] == "reason indoor | reason distance | อื่น ๆ: ห่วงแมว"
    assert heat1["factors"] == "สภาพภายในบ้าน (ร้อน / น้ำเข้า) | ระยะทางและร่มเงา (ลุยน้ำ) | อื่น ๆ"


def test_walk_says_where_each_person_went_and_why_they_moved(client: TestClient) -> None:
    sid = _session(client, "lf")
    a = client.post(f"/api/sessions/{sid}/join", json={"age": 70, "nickname": "ป้าแดง", "avatar": "hat"}).json()["participant_id"]
    b, c = _join(client, sid, 2)
    _go(client, sid, "t_q1_routine")
    _answer(client, sid, a, "t_q1_routine", "carer")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat1")
    for pid in (a, b, c):
        _answer(client, sid, pid, "t_heat1", "home")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat2")
    # Nobody has answered yet: everyone still stands where they were at the level before.
    waiting = client.get(f"/api/sessions/{sid}/walk?question=t_heat2").json()["people"]
    assert [(p["from_place"], p["to_place"], p["answered"], p["pending"]) for p in waiting] == [("home", "home", False, False)] * 3
    _answer(client, sid, a, "t_heat2", "park")
    # Picked a place, the reason question still open: pending.
    now = client.get(f"/api/sessions/{sid}/walk?question=t_heat2").json()["people"]
    assert [(p["to_place"], p["answered"], p["pending"]) for p in now] == [("park", True, True), ("home", False, False), ("home", False, False)]
    _answer(client, sid, a, "t_heat2_why_park", "distance", "comfort")  # first by order wins
    assert client.get(f"/api/sessions/{sid}/walk?question=t_heat2").json()["people"][0]["pending"] is False
    _answer(client, sid, b, "t_heat2", "center")
    client.put(f"/api/sessions/{sid}/responses", json={"participant_id": b, "question_id": "t_heat2_why_center", "answer_text": "ไปหาเพื่อน"})
    _answer(client, sid, c, "t_heat2", "home")
    live = client.get(f"/api/sessions/{sid}/walk?question=t_heat2").json()["people"]
    # Stayed home: asked why they stayed, so pending until they answer or skip it.
    assert [(p["answered"], p["pending"]) for p in live] == [(True, False), (True, False), (True, True)]
    client.put(f"/api/sessions/{sid}/responses", json={"participant_id": c, "question_id": "t_heat2_whystay_home", "choice_ids": [], "skip": True})
    assert client.get(f"/api/sessions/{sid}/walk?question=t_heat2").json()["people"][2]["pending"] is False
    assert client.get(f"/api/sessions/{sid}/walk?question=t_flood2").json()["people"] == []  # neither current nor locked
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)

    walk = client.get(f"/api/sessions/{sid}/walk?question=t_heat2").json()
    assert [p["choice_id"] for p in walk["places"]] == ["home", "park", "center", "elsewhere"]
    people = walk["people"]
    assert [(p["nickname"], p["agent"], p["from_place"], p["to_place"], p["reason"]) for p in people] == [
        ("ป้าแดง", "carer", "home", "park", "reason comfort"),
        ("", None, "home", "center", "ไปหาเพื่อน"),
        ("", None, "home", "home", None),
    ]
    assert people[0]["reasons"] == ["reason comfort", "reason distance"] and people[2]["reasons"] == []
    assert people[0]["avatar"] == "hat" and people[1]["avatar"] in {"short", "bun", "long", "cap", "hat", "glasses"}
    assert all(a not in p["key"] and len(p["key"]) == 12 for p in people)  # never the participant id
    # A hazard's first level starts everyone at its first place (home).
    first_walk = client.get(f"/api/sessions/{sid}/walk?question=t_heat1").json()
    first = first_walk["people"]
    assert {p["from_place"] for p in first} == {"home"}
    assert first_walk["first_level"] is True and walk["first_level"] is False


def test_combined_takes_the_sessions_as_one_room(client: TestClient) -> None:
    lf, krt = _session(client, "lf"), _session(client, "krt")
    people = {}
    for sid, routine, heat1 in ((lf, ["out_work", "carer"], ["home", "park"]), (krt, ["out_work"], ["park"])):
        pids = _join(client, sid, len(routine))
        people[sid] = pids
        _go(client, sid, "t_q1_routine")
        for pid, a in zip(pids, routine):
            _answer(client, sid, pid, "t_q1_routine", a)
        client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
        _go(client, sid, "t_heat1")
        for pid, place in zip(pids, heat1):
            _answer(client, sid, pid, "t_heat1", place)
            _answer(client, sid, pid, f"t_heat1_why_{place}", "comfort")
        client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)

    both = client.get("/api/combined/agent-summary", params={"sessions": f"{lf},{krt}"}).json()
    assert [lv["question_id"] for lv in both["levels"]] == ["t_heat1"]
    agents = {g["choice_id"]: g for g in both["agents"]}
    assert agents["out_work"]["people"] == 2 and agents["out_work"]["levels"][0]["counts"] == {"home": 1, "park": 1}
    assert agents["out_work"]["reasons"] == [{"label": "reason comfort", "count": 2}]
    assert agents["carer"]["people"] == 1
    assert client.get("/api/combined/agent-summary", params={"sessions": f"{lf},{krt}", "hazard": "น้ำท่วม"}).json()["levels"] == []

    walk = client.get("/api/combined/walk", params={"sessions": f"{lf},{krt}", "question": "t_heat1"}).json()
    assert len(walk["people"]) == 3 and len({p["key"] for p in walk["people"]}) == 3 and walk["first_level"] is True
    assert client.get("/api/combined/walk", params={"sessions": "nope", "question": "t_heat1"}).status_code == 404
    assert client.get("/api/combined/agent-summary", params={"sessions": " , "}).status_code == 400


def test_pending_shows_only_while_the_question_is_open(client: TestClient) -> None:
    sid = _session(client, "lf")
    (a,) = _join(client, sid, 1)
    _go(client, sid, "t_heat1")
    _answer(client, sid, a, "t_heat1", "park")  # the reason question left unanswered
    assert client.get(f"/api/sessions/{sid}/walk?question=t_heat1").json()["people"][0]["pending"] is True
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    assert client.get(f"/api/sessions/{sid}/walk?question=t_heat1").json()["people"][0]["pending"] is False


def test_a_follow_up_can_be_skipped_but_the_main_question_cannot(client: TestClient) -> None:
    sid = _session(client, "lf")
    (a,) = _join(client, sid, 1)
    _go(client, sid, "t_heat1")
    put = lambda body: client.put(f"/api/sessions/{sid}/responses", json={"participant_id": a} | body).json()  # noqa: E731
    assert put({"question_id": "t_heat1", "choice_ids": [], "skip": True})["my_response"] is None  # main question: nothing saved
    _answer(client, sid, a, "t_heat1", "park")
    skipped = put({"question_id": "t_heat1_why_park", "choice_ids": [], "skip": True})["my_response"]
    assert skipped is not None and skipped["choice_ids"] == []
    assert client.get(f"/api/sessions/{sid}/walk?question=t_heat1").json()["people"][0]["pending"] is False  # done, no reason
    assert put({"question_id": "t_heat1_why_park", "choice_ids": []})["my_response"] is None  # without skip it still clears


def test_the_typed_place_carries_over_to_the_next_level(client: TestClient) -> None:
    sid = _session(client, "lf")
    (a,) = _join(client, sid, 1)
    state = lambda: client.get(f"/api/sessions/{sid}/participants/{a}").json()  # noqa: E731
    _go(client, sid, "t_heat1")
    assert state()["my_prefill"] == {}  # a first level: nothing before it
    _answer(client, sid, a, "t_heat1", "elsewhere")
    _answer(client, sid, a, "t_heat1_where", text="ห้างใกล้บ้าน")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat2")
    assert state()["my_prefill"] == {"t_heat2_where": "ห้างใกล้บ้าน"}  # offered, not answered for them
    assert state()["my_follow_up_responses"] == []


def test_the_lobby_lists_who_joined_with_their_character(client: TestClient) -> None:
    sid = _session(client, "lf")
    a = client.post(f"/api/sessions/{sid}/join", json={"age": 60, "nickname": "ยายแป้น", "avatar": "hat"}).json()
    (b,) = _join(client, sid, 1)
    people = client.get(f"/api/sessions/{sid}/people").json()
    assert [(p["nickname"], p["avatar"]) for p in people][0] == ("ยายแป้น", "hat")
    assert people[1]["nickname"] == "" and people[1]["avatar"] in ("short", "bun", "long", "cap", "hat", "glasses")
    assert all(p["key"] not in (a["participant_id"], b) for p in people)  # never the id others could answer with
    assert client.get("/api/sessions/nope/people").status_code == 404


def test_only_if_same_is_the_mirror_of_only_if_changed() -> None:
    from app.services.participant_service import follow_up_applies
    stay = {"show_if": ["home"], "only_if_same": True}
    assert follow_up_applies(stay, {"home"}, {"home"})
    assert not follow_up_applies(stay, {"home"}, {"park"})
    assert not follow_up_applies(stay, {"home"}, None)  # nothing to compare with


def test_reasons_carry_their_base_for_shares(client: TestClient) -> None:
    sid = _session(client, "lf")
    a, b, c = _join(client, sid, 3)
    _go(client, sid, "t_q1_routine")
    for pid in (a, b, c):
        _answer(client, sid, pid, "t_q1_routine", "carer")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat1")
    for pid in (a, b, c):
        _answer(client, sid, pid, "t_heat1", "home")
    _answer(client, sid, a, "t_heat1_why_home", "comfort", "distance")
    _answer(client, sid, b, "t_heat1_why_home", "comfort")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    g = client.get(f"/api/sessions/{sid}/agent-summary?question=t_heat1").json()["agents"][0]
    assert g["reasoned"] == 2  # c gave no reason: not in the base
    assert g["reasons"][0]["count"] == 2  # comfort: 2 of 2 = 100%


def test_an_ended_session_recaps_levels_the_host_did_not_lock(client: TestClient) -> None:
    sid = _session(client, "lf")
    (a,) = _join(client, sid, 1)
    _go(client, sid, "t_q1_routine")
    _answer(client, sid, a, "t_q1_routine", "carer")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    for level in ("t_heat1", "t_heat2"):  # answered, then Next without Lock & Reveal
        _go(client, sid, level)
        _answer(client, sid, a, level, "home")
    levels = lambda: [lv["question_id"] for lv in client.get(f"/api/sessions/{sid}/agent-summary?hazard=ความร้อน").json()["levels"]]  # noqa: E731
    assert levels() == []  # still running: only locked levels are shown
    assert client.post(f"/api/sessions/{sid}/end", headers=HOST_HEADERS).status_code == 200
    assert levels() == ["t_heat1", "t_heat2"]
    assert client.get(f"/api/sessions/{sid}/walk?question=t_heat1").json()["people"]


def test_level_reasons_per_place_are_the_picked_choices_movers_and_stayers_together(client: TestClient) -> None:
    sid = _session(client, "lf")
    a, b = _join(client, sid, 2)
    _go(client, sid, "t_q1_routine")
    for pid in (a, b):
        _answer(client, sid, pid, "t_q1_routine", "carer")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat1")
    _answer(client, sid, a, "t_heat1", "park")
    _answer(client, sid, b, "t_heat1", "home")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat2")
    _answer(client, sid, a, "t_heat2", "home")  # moved home
    _answer(client, sid, a, "t_heat2_why_home", "indoor", "care")
    _answer(client, sid, b, "t_heat2", "home")  # stayed home, asked in the stayers' wording
    _answer(client, sid, b, "t_heat2_whystay_home", "indoor")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    summary = client.get(f"/api/sessions/{sid}/agent-summary?question=t_heat2").json()
    (agent,) = [g for g in summary["agents"] if g["agent"]]
    (level,) = agent["levels"]
    # The same choice counts once per person whichever wording they saw, shown in the movers' wording.
    assert level["reasons"] == {"home": [{"label": "reason indoor", "count": 2}, {"label": "reason care", "count": 1}]}
    assert level["reasoned"] == {"home": 2}
    # Over the whole level too: picked choices in the movers' wording, never the stayers' or the model's factors.
    assert agent["reasons"] == [{"label": "reason indoor", "count": 2}, {"label": "reason care", "count": 1}]


def test_agent_reasons_leave_out_answers_that_no_longer_apply(client: TestClient) -> None:
    sid = _session(client, "lf")
    (a,) = _join(client, sid, 1)
    _go(client, sid, "t_q1_routine")
    _answer(client, sid, a, "t_q1_routine", "carer")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat1")
    _answer(client, sid, a, "t_heat1", "home")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat2")
    _answer(client, sid, a, "t_heat2", "park")
    _answer(client, sid, a, "t_heat2_why_park", "comfort")
    _answer(client, sid, a, "t_heat2", "home")  # back home: now a stayer
    _answer(client, sid, a, "t_heat2_whystay_home", "care")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    (agent,) = [g for g in client.get(f"/api/sessions/{sid}/agent-summary?question=t_heat2").json()["agents"] if g["agent"]]
    assert not agent["label"].startswith(("reason", "still"))  # the agent's own label, never a reason
    assert agent["reasons"] == [{"label": "reason care", "count": 1}]
    assert agent["levels"][0]["reasons"] == {"home": [{"label": "reason care", "count": 1}]}


def test_a_mover_from_the_park_sees_and_is_shown_reasons_worded_for_the_park(client: TestClient) -> None:
    sid = _session(client, "lf")
    a, b = _join(client, sid, 2)
    _go(client, sid, "t_q1_routine")
    for pid in (a, b):
        _answer(client, sid, pid, "t_q1_routine", "carer")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat1")
    _answer(client, sid, a, "t_heat1", "park")
    _answer(client, sid, b, "t_heat1", "home")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)
    _go(client, sid, "t_heat2")
    # The phone gets the wording per place left with each choice; a reason that never names home has none.
    follow = next(f for f in client.get(f"/api/sessions/{sid}").json()["current_question"]["follow_ups"] if f["id"] == "t_heat2_why_center")
    indoor = next(c for c in follow["choices"] if c["id"] == "indoor")
    assert indoor["label_from"]["park"] == "ที่สวนหย่อมร้อนจนนั่งไม่ไหว" and "home" not in indoor["label_from"]
    assert next(c for c in follow["choices"] if c["id"] == "comfort")["label_from"] == {}
    _answer(client, sid, a, "t_heat2", "center")  # from the park
    _answer(client, sid, a, "t_heat2_why_center", "indoor")
    _answer(client, sid, b, "t_heat2", "center")  # from home
    _answer(client, sid, b, "t_heat2_why_center", "indoor")
    client.post(f"/api/sessions/{sid}/lock", headers=HOST_HEADERS)

    walk = {p["from_place"]: p["reasons"] for p in client.get(f"/api/sessions/{sid}/walk?question=t_heat2").json()["people"]}
    assert walk == {"park": ["ที่สวนหย่อมร้อนจนนั่งไม่ไหว"], "home": ["reason indoor"]}
    (agent,) = [g for g in client.get(f"/api/sessions/{sid}/agent-summary?question=t_heat2").json()["agents"] if g["agent"]]
    assert {r["label"] for r in agent["levels"][0]["reasons"]["center"]} == {"ที่สวนหย่อมร้อนจนนั่งไม่ไหว", "reason indoor"}
    _, rows = _rows(_export(client, sid), "responses.csv")
    heat2 = {r["prev_place"]: (r["reasons"], r["factors"]) for r in rows if r["title"] == "ร้อนกว่าเดิม"}
    assert heat2["สวนหย่อม"][0] == "ที่สวนหย่อมร้อนจนนั่งไม่ไหว" and heat2["สวนหย่อม"][1] == heat2["อยู่บ้าน"][1]  # same factor


def test_unfinished_tells_the_host_who_has_not_finished_before_ending(client: TestClient) -> None:
    sid = _session(client, "lf")
    a, b = _join(client, sid, 2)
    assert client.get(f"/api/sessions/{sid}/unfinished").status_code == 401  # host only
    _go(client, sid, "t_q1_routine")
    for pid in (a, b):
        _answer(client, sid, pid, "t_q1_routine", "carer")
    _go(client, sid, "t_heat1")
    _answer(client, sid, a, "t_heat1", "home")
    _answer(client, sid, a, "t_heat1_why_home", "indoor")
    _answer(client, sid, b, "t_heat1", "home")  # its reason question still open
    status = client.get(f"/api/sessions/{sid}/unfinished", headers=HOST_HEADERS).json()
    assert status["total_participants"] == 2
    assert [(s["question_id"], s["missing"]) for s in status["steps"]] == [("t_heat1", 1)]
    assert status["not_asked"] > 0  # later levels never reached
    client.put(f"/api/sessions/{sid}/responses", json={"participant_id": b, "question_id": "t_heat1_why_home", "choice_ids": [], "skip": True})
    assert client.get(f"/api/sessions/{sid}/unfinished", headers=HOST_HEADERS).json()["steps"] == []  # a skip counts as done
    # Only a warning: the host can still end.
    assert client.post(f"/api/sessions/{sid}/end", headers=HOST_HEADERS).status_code == 200
