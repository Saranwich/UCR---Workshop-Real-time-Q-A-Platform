"""Rearranging the lineup from the host panel: drag order, add and remove scene steps."""

from fastapi.testclient import TestClient

from tests.test_scene_steps import HOST, _session, client  # noqa: F401  (client is a fixture)


def _ids(client: TestClient, sid: str) -> list[str]:
    return [s["id"] for s in client.get(f"/api/sessions/{sid}/steps", headers=HOST).json()]


def test_reorder_changes_the_order_next_walks(client: TestClient) -> None:
    sid = _session(client)
    order = ["s_intro", "s_hot", "q_where", "q_go"]
    res = client.put(f"/api/sessions/{sid}/steps", json={"question_ids": order}, headers=HOST)
    assert res.status_code == 200, res.text
    assert [s["id"] for s in res.json()] == order and [s["index"] for s in res.json()] == [1, 2, 3, 4]
    seen = [client.post(f"/api/sessions/{sid}/start", headers=HOST).json()["current_question"]["id"]]
    for _ in range(3):
        seen.append(client.post(f"/api/sessions/{sid}/next", headers=HOST).json()["current_question"]["id"])
    assert seen == order


def test_follow_ups_move_with_their_question(client: TestClient) -> None:
    sid = _session(client)
    client.put(f"/api/sessions/{sid}/steps", json={"question_ids": ["q_where", "s_hot", "q_go", "s_intro"]}, headers=HOST)
    client.post(f"/api/sessions/{sid}/start", headers=HOST)
    state = client.post(f"/api/sessions/{sid}/jump", json={"question_id": "q_go"}, headers=HOST).json()
    assert [f["id"] for f in state["current_question"]["follow_ups"]] == ["f_when"]
    assert state["current_question_index"] == 3


def test_order_is_shared_by_sessions_of_the_same_set(client: TestClient) -> None:
    lf, krt = _session(client, "lf"), _session(client, "krt")
    client.put(f"/api/sessions/{lf}/steps", json={"question_ids": ["q_go", "s_intro", "s_hot", "q_where"]}, headers=HOST)
    assert _ids(client, krt) == ["q_go", "s_intro", "s_hot", "q_where"]


def test_current_step_keeps_its_place_after_reorder(client: TestClient) -> None:
    sid = _session(client)
    client.post(f"/api/sessions/{sid}/start", headers=HOST)
    client.post(f"/api/sessions/{sid}/next", headers=HOST)  # on q_go (step 2)
    client.put(f"/api/sessions/{sid}/steps", json={"question_ids": ["q_go", "s_intro", "s_hot", "q_where"]}, headers=HOST)
    state = client.get(f"/api/sessions/{sid}").json()
    assert state["current_question_id"] == "q_go" and state["current_question_index"] == 1
    assert client.post(f"/api/sessions/{sid}/next", headers=HOST).json()["current_question_id"] == "s_intro"


def test_reorder_must_list_every_step_once(client: TestClient) -> None:
    sid = _session(client)
    for bad in (["s_intro", "q_go", "s_hot"], ["s_intro", "q_go", "s_hot", "q_where", "q_go"],
                ["s_intro", "q_go", "s_hot", "f_when"], ["s_intro", "q_go", "s_hot", "nope"]):
        assert client.put(f"/api/sessions/{sid}/steps", json={"question_ids": bad}, headers=HOST).status_code == 422
    assert _ids(client, sid) == ["s_intro", "q_go", "s_hot", "q_where"]


def test_add_scene_appends_a_step_with_its_link(client: TestClient) -> None:
    sid = _session(client, "krt")
    res = client.post(f"/api/sessions/{sid}/steps/scene", json={"text": "ฉากใหม่", "url": "/static/scenes/aircon.html?room={group}&scene=2"}, headers=HOST)
    assert res.status_code == 201, res.text
    new = res.json()[-1]
    assert new["type"] == "scene" and new["text"] == "ฉากใหม่" and new["index"] == 5
    client.post(f"/api/sessions/{sid}/start", headers=HOST)
    state = client.post(f"/api/sessions/{sid}/jump", json={"question_id": new["id"]}, headers=HOST).json()
    assert state["current_question"]["scene_url"] == "/static/scenes/aircon.html?room=krt&scene=2"
    assert state["total_questions"] == 5


def test_scene_link_must_be_a_page_or_web_address(client: TestClient) -> None:
    sid = _session(client)
    for url in ("javascript:alert(1)", "//evil.example/x", "data:text/html,hi", "scenes/a.html"):
        res = client.post(f"/api/sessions/{sid}/steps/scene", json={"text": "x", "url": url}, headers=HOST)
        assert res.status_code == 422, url
    assert client.post(f"/api/sessions/{sid}/steps/scene", json={"text": "x", "url": "https://example.org/s"}, headers=HOST).status_code == 201


def test_remove_scene_step(client: TestClient) -> None:
    sid = _session(client)
    res = client.delete(f"/api/sessions/{sid}/steps/s_hot", headers=HOST)
    assert res.status_code == 200 and [s["id"] for s in res.json()] == ["s_intro", "q_go", "q_where"]


def test_questions_and_the_scene_on_screen_cannot_be_removed(client: TestClient) -> None:
    sid = _session(client)
    assert client.delete(f"/api/sessions/{sid}/steps/q_go", headers=HOST).status_code == 422
    client.post(f"/api/sessions/{sid}/start", headers=HOST)  # showing s_intro
    other = _session(client, "krt")
    assert client.delete(f"/api/sessions/{other}/steps/s_intro", headers=HOST).status_code == 409
    assert "s_intro" in _ids(client, sid)


def test_lineup_editing_needs_the_host_pin(client: TestClient) -> None:
    sid = _session(client)
    assert client.put(f"/api/sessions/{sid}/steps", json={"question_ids": ["s_intro", "q_go", "s_hot", "q_where"]}).status_code == 401
    assert client.post(f"/api/sessions/{sid}/steps/scene", json={"text": "x", "url": "/a"}).status_code == 401
    assert client.delete(f"/api/sessions/{sid}/steps/s_hot").status_code == 401
