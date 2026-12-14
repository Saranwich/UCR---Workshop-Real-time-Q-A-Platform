(() => {
  const RECONNECT_DELAY_MS = 2000;
  const pathParts = window.location.pathname.split("/").filter(Boolean);
  const sessionId = decodeURIComponent(pathParts[pathParts.length - 1] || "");

  const titleEl = document.getElementById("title");
  const participantsCountEl = document.getElementById("participants-count");
  const wsStatusEl = document.getElementById("ws-status");

  const lobbyView = document.getElementById("lobby-view");
  const qrImg = document.getElementById("qr-img");
  const joinUrlEl = document.getElementById("join-url");
  const lobbyCountEl = document.getElementById("lobby-count");

  const questionView = document.getElementById("question-view");
  const qProgressEl = document.getElementById("q-progress");
  const answeredStatEl = document.getElementById("answered-stat");
  const lockBadgeEl = document.getElementById("lock-badge");
  const qTextEl = document.getElementById("q-text");
  const qImgEl = document.getElementById("q-img");
  const resultsContainer = document.getElementById("results-container");

  const endedView = document.getElementById("ended-view");
  const sceneView = document.getElementById("scene-view");
  const sceneFrame = document.getElementById("scene-frame");
  const summaryContainer = document.getElementById("summary-container");

  const joinUrl = `${window.location.origin}/s/${encodeURIComponent(sessionId)}`;
  qrImg.src = `/api/sessions/${encodeURIComponent(sessionId)}/qr.svg`;
  joinUrlEl.textContent = joinUrl;

  let ws = null;
  let reconnectTimer = null;

  function showOnly(view) {
    lobbyView.hidden = view !== lobbyView;
    questionView.hidden = view !== questionView;
    endedView.hidden = view !== endedView;
    sceneView.hidden = view !== sceneView;
    document.body.classList.toggle("scene-mode", view === sceneView);
  }

  // Only reload the scene page when the link changes, so a repeat broadcast does not restart it.
  function showScene(url) {
    const target = new URL(url, window.location.origin).href;
    if (sceneFrame.src !== target) sceneFrame.src = target;
    showOnly(sceneView);
  }

  function renderSession(state) {
    titleEl.textContent = state.title;

    if (state.status === "LOBBY") {
      showOnly(lobbyView);
      return;
    }
    if (state.status === "ENDED") {
      showOnly(endedView);
      renderSummary();
      return;
    }
    if (state.current_question && state.current_question.type === "scene") {
      showScene(state.current_question.scene_url);
      return;
    }
    if (state.current_question) {
      showOnly(questionView);
      qProgressEl.textContent = `ขั้นที่ ${state.current_question_index} / ${state.total_questions}`;
      lockBadgeEl.hidden = !state.is_current_question_locked;
      qTextEl.textContent = state.current_question.text;

      if (state.current_question.image_url) {
        qImgEl.src = state.current_question.image_url;
        qImgEl.hidden = false;
      } else {
        qImgEl.hidden = true;
      }
    }
  }

  const { el, renderQuestionResults } = window.Results;

  function renderStats(stats) {
    participantsCountEl.textContent = `เข้าร่วม ${stats.total_participants} คน`;
    lobbyCountEl.textContent = String(stats.total_participants);
    const hasFollowUps = (stats.follow_ups || []).length > 0 || stats.complete_count !== stats.answered_count;
    answeredStatEl.textContent = hasFollowUps
      ? `ตอบแล้ว ${stats.answered_count} / ${stats.total_participants} คน · ตอบครบรวมคำถามต่อ ${stats.complete_count} คน`
      : `ตอบแล้ว ${stats.answered_count} / ${stats.total_participants} คน`;

    resultsContainer.replaceChildren();
    if (stats.current_question_id === null) {
      return;
    }
    if (!stats.revealed) {
      // Results stay hidden while people answer so nobody follows the crowd.
      const wait = el("div", "waiting");
      wait.append(el("p", "big", `ตอบแล้ว ${stats.answered_count} / ${stats.total_participants} คน`),
                  el("p", "", "ผลจะขึ้นเมื่อผู้จัดปิดรับคำตอบ"));
      resultsContainer.appendChild(wait);
      return;
    }
    if (stats.results) {
      renderQuestionResults(resultsContainer, stats.results, stats.answered_count, stats.follow_ups);
    }
  }

  async function renderSummary() {
    summaryContainer.replaceChildren();
    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/summary`);
    if (!res.ok) return;
    const summary = await res.json();
    for (const q of summary.questions) {
      const section = el("section", "summary-question");
      section.append(el("h3", "", `ข้อ ${q.index}: ${q.text}`), el("p", "", `ตอบ ${q.answered_count} คน`));
      const results = el("div", "results");
      renderQuestionResults(results, q.results, q.answered_count, q.follow_ups);
      section.appendChild(results);
      summaryContainer.appendChild(section);
    }
  }

  function connect() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${window.location.host}/ws/sessions/${encodeURIComponent(sessionId)}?role=screen`;
    wsStatusEl.textContent = "กำลังเชื่อมต่อ";
    wsStatusEl.classList.remove("live");

    ws = new WebSocket(url);
    ws.onopen = () => {
      wsStatusEl.textContent = "ออนไลน์";
      wsStatusEl.classList.add("live");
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
      if (ev.code === 4004) {
        wsStatusEl.textContent = "ไม่พบ session นี้";
        wsStatusEl.classList.remove("live");
        return;
      }
      wsStatusEl.textContent = "กำลังเชื่อมต่อใหม่";
      wsStatusEl.classList.remove("live");
      reconnectTimer = setTimeout(connect, RECONNECT_DELAY_MS);
    };
  }

  connect();
})();
