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

  let currentQuestion = null;  // the question on screen, to show its choices while people answer

  function renderSession(state) {
    titleEl.textContent = state.title;
    currentQuestion = state.current_question;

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
      // Results stay hidden while people answer so nobody follows the crowd; the room sees the choices
      // in the same colours and numbers as on their phones, and how many have answered.
      resultsContainer.appendChild(waitingView(stats));
      return;
    }
    if (stats.changed_count !== null && stats.changed_count !== undefined) {
      const note = el("p", "changed-note");
      note.append("เปลี่ยนที่จากระดับก่อน ", el("strong", "", String(stats.changed_count)), ` จาก ${stats.compared_count} คน`);
      resultsContainer.appendChild(note);
    }
    if (stats.results) {
      renderQuestionResults(resultsContainer, stats.results, stats.answered_count, stats.follow_ups);
    }
  }

  const HOW_TO_ANSWER = {
    single_choice: "เลือก 1 ข้อบนมือถือ",
    multi_select: "เลือกได้หลายข้อบนมือถือ",
    free_text: "พิมพ์คำตอบบนมือถือ",
  };

  function waitingView(stats) {
    const wait = el("div", "waiting");
    const q = currentQuestion && currentQuestion.id === stats.current_question_id ? currentQuestion : null;
    if (q && q.choices && q.choices.length) {
      const grid = el("ol", "choice-grid");
      q.choices.forEach((choice, i) => {
        const item = el("li", "choice-card");
        item.dataset.c = String(i + 1);
        item.append(el("span", "choice-num", String(i + 1)), el("span", "", choice.label));
        grid.appendChild(item);
      });
      wait.appendChild(grid);
    }

    const total = stats.total_participants;
    const answered = stats.answered_count;
    const progress = el("div", "answer-progress");
    const count = el("p", "answer-count");
    if (total === 0) {
      count.textContent = "ยังไม่มีคนเข้าร่วม";
    } else {
      count.append(el("strong", "", String(answered)), ` จาก ${total} คนตอบแล้ว`);
    }
    const track = el("div", "answer-track");
    const fill = el("div", "answer-fill");
    fill.style.width = `${total ? Math.round((answered / total) * 100) : 0}%`;
    track.appendChild(fill);
    const hint = el("p", "answer-hint", `${(q && HOW_TO_ANSWER[q.type]) || "ตอบบนมือถือ"} · ผลจะขึ้นเมื่อผู้จัดปิดรับคำตอบ`);
    progress.append(count, track, hint);
    wait.appendChild(progress);
    return wait;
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
