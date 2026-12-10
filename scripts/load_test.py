"""Standalone 30-40 concurrent user WebSocket + HTTP burst load test for UCR Workshop Q&A."""

import argparse
import asyncio
import json
import statistics
import time

import httpx
import websockets


def _to_ws_url(base_url: str, path: str) -> str:
    if base_url.startswith("https://"):
        return "wss://" + base_url.removeprefix("https://").rstrip("/") + path
    return "ws://" + base_url.removeprefix("http://").rstrip("/") + path


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((pct / 100.0) * (len(ordered) - 1))))
    return ordered[idx]


async def run_load_test(base_url: str, host_pin: str, question_set_id: str, users: int) -> None:
    """Create a session, connect N WebSocket participants + 1 screen, and fire N concurrent answers."""
    base = base_url.rstrip("/")
    headers = {"X-Host-Pin": host_pin}

    async with httpx.AsyncClient(base_url=base, timeout=15.0) as client:
        health = await client.get("/health")
        health.raise_for_status()

        created = await client.post(
            "/api/sessions",
            json={"question_set_id": question_set_id, "title": f"Load Test ({users} users)"},
            headers=headers,
        )
        created.raise_for_status()
        session = created.json()
        sid = session["id"]

        started = await client.post(f"/api/sessions/{sid}/start", headers=headers)
        started.raise_for_status()
        state = started.json()
        question = state["current_question"]
        if not question:
            raise RuntimeError("Started session has no current_question")

        q_id = question["id"]
        q_type = question["type"]
        choices = [c["id"] for c in question["choices"]]
        print(f"Session {sid} started on question {q_id} ({q_type}) — simulating {users} concurrent users...")

        # Open 1 Big Screen WebSocket + N Participant WebSockets simultaneously
        screen_ws_url = _to_ws_url(base, f"/ws/sessions/{sid}?role=screen")
        participant_ws_url = _to_ws_url(base, f"/ws/sessions/{sid}?role=participant")

        screen_ws = await websockets.connect(screen_ws_url)
        participant_sockets = await asyncio.gather(
            *[websockets.connect(participant_ws_url) for _ in range(users)]
        )

        try:
            # Drain initial push messages
            await screen_ws.recv()  # session_updated
            await screen_ws.recv()  # stats_updated
            await asyncio.gather(*[ws.recv() for ws in participant_sockets])

            # 1) Concurrent Joins
            join_latencies_ms: list[float] = []

            async def _join_one(idx: int) -> str:
                t0 = time.perf_counter()
                res = await client.post(f"/api/sessions/{sid}/join", json={"age": 18 + (idx % 12)})
                join_latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                res.raise_for_status()
                return res.json()["participant_id"]

            participant_ids = await asyncio.gather(*[_join_one(i) for i in range(users)])

            # 2) Concurrent Response Burst (all users submit in the same instant)
            submit_latencies_ms: list[float] = []

            async def _submit_one(idx: int, pid: str) -> None:
                payload: dict[str, object] = {"participant_id": pid, "question_id": q_id}
                if q_type == "free_text":
                    payload["answer_text"] = f"Load test answer #{idx}"
                elif q_type == "single_choice":
                    payload["choice_ids"] = [choices[idx % len(choices)]]
                else:
                    payload["choice_ids"] = [choices[idx % len(choices)]]

                t0 = time.perf_counter()
                res = await client.put(f"/api/sessions/{sid}/responses", json=payload)
                submit_latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                res.raise_for_status()

            await asyncio.gather(*[_submit_one(i, pid) for i, pid in enumerate(participant_ids)])

            # 3) Lock question and verify all participants receive broadcast
            lock_res = await client.post(f"/api/sessions/{sid}/lock", headers=headers)
            lock_res.raise_for_status()

            lock_events = await asyncio.gather(*[ws.recv() for ws in participant_sockets])
            locked_ok = sum(
                1 for raw in lock_events if json.loads(raw)["data"].get("is_current_question_locked") is True
            )

            # 4) Verify final stats on a fresh screen WS initial push
            async with websockets.connect(screen_ws_url) as verify_ws:
                await verify_ws.recv()  # session_updated
                stats_msg = json.loads(await verify_ws.recv())
                stats = stats_msg["data"]

            print("\n=== Load Test Results ===")
            print(f"Users simulated       : {users}")
            print(f"Join latency (ms)     : p50={statistics.median(join_latencies_ms):.1f}  p95={_percentile(join_latencies_ms, 95):.1f}  max={max(join_latencies_ms):.1f}")
            print(f"Submit latency (ms)   : p50={statistics.median(submit_latencies_ms):.1f}  p95={_percentile(submit_latencies_ms, 95):.1f}  max={max(submit_latencies_ms):.1f}")
            print(f"WS lock broadcast     : {locked_ok}/{users} received")
            print(f"Persisted stats       : total_participants={stats['total_participants']}, answered_count={stats['answered_count']}")

            if stats["total_participants"] != users or stats["answered_count"] != users or locked_ok != users:
                raise RuntimeError("Load test verification mismatch!")
            print("STATUS: PASS (0 errors, 0 SQLite lock failures)")
        finally:
            await screen_ws.close()
            await asyncio.gather(*[ws.close() for ws in participant_sockets], return_exceptions=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulate 30-40 concurrent workshop participants.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Server base URL")
    parser.add_argument("--pin", required=True, help="HOST_PIN for creating/starting the test session")
    parser.add_argument("--question-set", default="demo1", help="Existing question_set_id in SQLite")
    parser.add_argument("--users", type=int, default=40, help="Number of concurrent participants")
    args = parser.parse_args()
    asyncio.run(run_load_test(args.base_url, args.pin, args.question_set, args.users))


if __name__ == "__main__":
    main()
