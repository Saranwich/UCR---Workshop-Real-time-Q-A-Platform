(() => {
  const PIN_STORAGE_KEY = "ucr_host_pin";
  const RECONNECT_DELAY_MS = 2000;

  const pinInput = document.getElementById("host-pin");
  const createForm = document.getElementById("create-form");
  const loadForm = document.getElementById("load-form");
  const errorMsg = document.getElementById("error-msg");
  const controlSection = document.getElementById("control-section");

  const titleDisplay = document.getElementById("title-display");
  const sidDisplay = document.getElementById("sid-display");
  const statusDisplay = document.getElementById("status-display");
  const wsStatus = document.getElementById("ws-status");
  const screenLink = document.getElementById("screen-link");
  const participantLink = document.getElementById("participant-link");

  const totalParticipants = document.getElementById("total-participants");
  const answeredCount = document.getElementById("answered-count");
  const completeCount = document.getElementById("complete-count");
  const completeBadge = document.getElementById("complete-badge");
  const followUpList = document.getElementById("follow-up-list");
  const questionProgress = document.getElementById("question-progress");
  const lockBadge = document.getElementById("lock-badge");
  const questionText = document.getElementById("question-text");
  const questionImg = document.getElementById("question-img");
  const resultsBox = document.getElementById("results-box");

  const btnStart = document.getElementById("btn-start");
  const btnPrev = document.getElementById("btn-prev");
  const btnLock = document.getElementById("btn-lock");
  const btnNext = document.getElementById("btn-next");
  const btnEnd = document.getElementById("btn-end");

  let activeSessionId = null;
  let ws = null;
  let reconnectTimer = null;

  const savedPin = sessionStorage.getItem(PIN_STORAGE_KEY);
  if (savedPin) {
    pinInput.value = savedPin;
  }

  function showError(message) {
    errorMsg.textContent = message;
    errorMsg.hidden = false;
  }

  function clearError() {
    errorMsg.textContent = "";
    errorMsg.hidden = true;
  }

  function getPin() {
    const pin = pinInput.value.trim();
    if (pin) {
      sessionStorage.setItem(PIN_STORAGE_KEY, pin);
    }
    return pin;
  }

  async function hostFetch(path, method = "POST", body = null) {
    clearError();
    const headers = { "X-Host-Pin": getPin() };
    const options = { method, headers };
    if (body !== null) {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const res = await fetch(path, options);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showError(data.detail || `Request failed (${res.status})`);
      return null;
    }
    return data;
  }

  function renderSession(state) {
    controlSection.hidden = false;
    titleDisplay.textContent = state.title;
    sidDisplay.textContent = state.id;
    statusDisplay.textContent = state.status;
    screenLink.href = `/screen/${encodeURIComponent(state.id)}`;
    participantLink.href = `/s/${encodeURIComponent(state.id)}`;

    if (state.current_question_index !== null) {
      questionProgress.textContent = `${state.current_question_index} / ${state.total_questions}`;
    } else {
      questionProgress.textContent = `0 / ${state.total_questions}`;
    }

    lockBadge.hidden = !state.is_current_question_locked;

    if (state.status !== "IN_PROGRESS") {
      followUpList.hidden = true;
    }
    if (state.status === "LOBBY") {
      questionText.textContent = "Waiting in LOBBY. Click Start when ready.";
      questionImg.hidden = true;
    } else if (state.status === "ENDED") {
      questionText.textContent = "Session has ENDED.";
      questionImg.hidden = true;
    } else if (state.current_question) {
      questionText.textContent = `[${state.current_question.type}] ${state.current_question.text}`;
      const labels = new Map(state.current_question.choices.map((c) => [c.id, c.label]));
      followUpList.replaceChildren(...(state.current_question.follow_ups || []).map((f) => {
        const li = document.createElement("li");
        li.textContent = `คำถามต่อ: ${f.text} (ถามคนที่เลือก ${f.show_if.map((id) => `"${labels.get(id) || id}"`).join(" หรือ ")})`;
        return li;
      }));
      followUpList.hidden = followUpList.children.length === 0;
      if (state.current_question.image_url) {
        questionImg.src = state.current_question.image_url;
        questionImg.hidden = false;
      } else {
        questionImg.hidden = true;
      }
    }

    const inLobby = state.status === "LOBBY";
    const inProgress = state.status === "IN_PROGRESS";
    const isFirst = state.current_question_index === 1;
    const isLast = state.current_question_index === state.total_questions;

    btnStart.disabled = !inLobby;
    btnPrev.disabled = !inProgress || isFirst;
    btnNext.disabled = !inProgress || isLast;
    btnLock.disabled = !inProgress || state.is_current_question_locked;
    btnEnd.disabled = state.status === "ENDED";
  }

  function renderResults(container, results) {
    if (results.question_type === "free_text") {
      const heading = document.createElement("h4");
      heading.textContent = `Free-Text Answers (${results.free_text_answers.length})`;
      container.appendChild(heading);

      for (const ans of results.free_text_answers) {
        const div = document.createElement("div");
        div.className = "result-item";
        div.textContent = ans;
        container.appendChild(div);
      }
      return;
    }

    for (const item of results.choice_counts) {
      const div = document.createElement("div");
      div.className = "result-item";
      div.textContent = `${item.label}: ${item.count}`;
      container.appendChild(div);
    }
  }

  function renderStats(stats) {
    totalParticipants.textContent = String(stats.total_participants);
    answeredCount.textContent = String(stats.answered_count);
    completeCount.textContent = `${stats.complete_count} / ${stats.total_participants}`;
    resultsBox.replaceChildren();

    // Everyone who joined answered the question and every follow-up it revealed: safe to press Next.
    const waiting = stats.total_participants - stats.complete_count;
    const active = stats.current_question_id !== null;
    completeBadge.hidden = !active || stats.total_participants === 0;
    completeBadge.classList.toggle("done", stats.is_complete);
    completeBadge.textContent = stats.is_complete ? "ครบแล้ว กด Next ได้" : `ยังไม่ครบ ${waiting} คน`;
    btnNext.classList.toggle("ready", active && stats.is_complete);

    if (!stats.results) {
      return;
    }
    renderResults(resultsBox, stats.results);

    for (const f of stats.follow_ups || []) {
      const box = document.createElement("div");
      box.className = "follow-up-results";
      const heading = document.createElement("h4");
      heading.textContent = `คำถามต่อ: ${f.text}`;
      const meta = document.createElement("p");
      meta.className = "meta";
      meta.textContent = `ถามคนที่เลือก ${f.show_if_labels.map((l) => `"${l}"`).join(" หรือ ")} · ตอบแล้ว ${f.answered_count} / ${f.eligible_count} คน`;
      box.append(heading, meta);
      renderResults(box, f.results);
      resultsBox.appendChild(box);
    }
  }

  function connectWebSocket(sessionId) {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (ws) {
      ws.onclose = null;
      ws.close();
    }

    activeSessionId = sessionId;
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${window.location.host}/ws/sessions/${encodeURIComponent(sessionId)}?role=host&pin=${encodeURIComponent(getPin())}`;
    wsStatus.textContent = "Connecting...";

    ws = new WebSocket(url);
    ws.onopen = () => {
      wsStatus.textContent = "Connected";
    };
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.event === "session_updated") {
        renderSession(msg.data);
      } else if (msg.event === "stats_updated") {
        renderStats(msg.data);
      }
    };
    ws.onclose = (ev) => {
      if (ev.code === 4001) {
        wsStatus.textContent = "Unauthorized (check Host PIN)";
        showError("WebSocket rejected: Invalid Host PIN");
        return;
      }
      if (ev.code === 4004) {
        wsStatus.textContent = "Session not found";
        showError("Session not found");
        return;
      }
      wsStatus.textContent = "Reconnecting...";
      reconnectTimer = setTimeout(() => {
        if (activeSessionId === sessionId) {
          connectWebSocket(sessionId);
        }
      }, RECONNECT_DELAY_MS);
    };
  }

  createForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const questionSetId = document.getElementById("question-set-id").value.trim();
    const title = document.getElementById("session-title").value.trim();
    const state = await hostFetch("/api/sessions", "POST", {
      question_set_id: questionSetId,
      title,
    });
    if (state) {
      renderSession(state);
      connectWebSocket(state.id);
    }
  });

  loadForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearError();
    const sid = document.getElementById("existing-session-id").value.trim();
    const res = await fetch(`/api/sessions/${encodeURIComponent(sid)}`);
    if (!res.ok) {
      showError(`Session '${sid}' not found`);
      return;
    }
    const state = await res.json();
    renderSession(state);
    connectWebSocket(state.id);
  });

  async function runAction(action) {
    if (!activeSessionId) {
      return;
    }
    const state = await hostFetch(`/api/sessions/${encodeURIComponent(activeSessionId)}/${action}`, "POST");
    if (state) {
      renderSession(state);
    }
  }

  btnStart.addEventListener("click", () => runAction("start"));
  btnPrev.addEventListener("click", () => runAction("prev"));
  btnLock.addEventListener("click", () => runAction("lock"));
  btnNext.addEventListener("click", () => runAction("next"));
  btnEnd.addEventListener("click", () => runAction("end"));
})();
