"""Phone avatar: a preset character per participant, dressed in their agent type's colour once they answer the routine question."""
from fastapi.testclient import TestClient

from tests.test_model_export import HOST_HEADERS, _answer, _go, _session, client  # noqa: F401  (client is a fixture)


def _state(client: TestClient, sid: str, pid: str) -> dict:
    res = client.get(f"/api/sessions/{sid}/participants/{pid}")
    assert res.status_code == 200, res.text
    return res.json()


def test_routine_choice_is_in_the_state_after_moving_on(client: TestClient) -> None:
    sid = _session(client, "lf")
    pid = client.post(f"/api/sessions/{sid}/join", json={"age": 40, "nickname": "ต้อม"}).json()["participant_id"]
    _go(client, sid, "t_q1_routine")
    assert _state(client, sid, pid)["my_routine_choice_id"] is None

    _answer(client, sid, pid, "t_q1_routine", "home_work")
    _go(client, sid, "t_heat2")  # a reload later on still knows the agent type
    assert _state(client, sid, pid)["my_routine_choice_id"] == "home_work"


def test_an_old_answer_with_two_choices_gives_the_first(client: TestClient) -> None:
    sid = _session(client, "lf")
    pid = client.post(f"/api/sessions/{sid}/join", json={"age": 40}).json()["participant_id"]
    _go(client, sid, "t_q1_routine")
    _answer(client, sid, pid, "t_q1_routine", "carer", "out_work")
    assert _state(client, sid, pid)["my_routine_choice_id"] == "out_work"


def test_avatar_is_saved_at_join_and_can_be_changed_in_the_lobby(client: TestClient) -> None:
    sid = client.post("/api/sessions", json={"question_set_id": "levels", "title": "krt", "group_code": "krt"},
                      headers=HOST_HEADERS).json()["id"]
    joined = client.post(f"/api/sessions/{sid}/join", json={"age": 70, "avatar": "bun"})
    assert joined.status_code == 201 and joined.json()["avatar"] == "bun"
    pid = joined.json()["participant_id"]

    changed = client.put(f"/api/sessions/{sid}/participants/{pid}/avatar", json={"avatar": "hat"})
    assert changed.status_code == 200 and changed.json()["avatar"] == "hat"
    assert _state(client, sid, pid)["participant"]["avatar"] == "hat"


def test_avatar_is_fixed_once_the_session_starts(client: TestClient) -> None:
    sid = _session(client, "krt")  # already started
    joined = client.post(f"/api/sessions/{sid}/join", json={"age": 70, "avatar": "cap"})
    assert joined.status_code == 201 and joined.json()["avatar"] == "cap"  # a latecomer still picks one at join
    pid = joined.json()["participant_id"]
    assert client.put(f"/api/sessions/{sid}/participants/{pid}/avatar", json={"avatar": "hat"}).status_code == 409
    assert _state(client, sid, pid)["participant"]["avatar"] == "cap"


def test_unknown_avatar_or_participant_is_refused(client: TestClient) -> None:
    sid = client.post("/api/sessions", json={"question_set_id": "levels", "title": "krt", "group_code": "krt"},
                      headers=HOST_HEADERS).json()["id"]  # lobby
    assert client.post(f"/api/sessions/{sid}/join", json={"age": 70, "avatar": "dragon"}).status_code == 422
    pid = client.post(f"/api/sessions/{sid}/join", json={"age": 70}).json()["participant_id"]
    assert client.put(f"/api/sessions/{sid}/participants/{pid}/avatar", json={"avatar": "dragon"}).status_code == 422
    assert client.put(f"/api/sessions/{sid}/participants/p_nobody/avatar", json={"avatar": "cap"}).status_code == 404
