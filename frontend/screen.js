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

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // One bar per choice; the most chosen (ties included) get a "มากที่สุด" tag. Returns rows by choice id.
  function renderBars(container, results, answered) {
    const rows = new Map();
    if (results.question_type === "free_text") {
      for (const answer of results.free_text_answers) container.appendChild(el("div", "text-answer", answer));
      return rows;
    }
    const totalBase = Math.max(answered, 1);
    const most = Math.max(0, ...results.choice_counts.map((c) => c.count));
    for (const item of results.choice_counts) {
      const row = el("div", "bar-row");
      const labelRow = el("div", "bar-label");
      const left = el("span", "", item.label);
      if (most > 0 && item.count === most) left.appendChild(el("span", "top-tag", "มากที่สุด"));
      const pct = Math.round((item.count / totalBase) * 100);
      labelRow.append(left, el("strong", "", `${item.count} คน · ${pct}%`));
      const track = el("div", "bar-track");
      const fill = el("div", "bar-fill");
      fill.style.width = `${Math.min(100, pct)}%`;
      track.appendChild(fill);
      row.append(labelRow, track);
      container.appendChild(row);
      rows.set(item.choice_id, row);
    }
    return rows;
  }

  const quoted = (labels) => labels.map((l) => `"${l}"`).join(" หรือ ");

  function followUpBox(f) {
    const box = el("div", "follow-up-results");
    box.appendChild(el("h3", "", `↳ ${f.text}`));
    if (f.small_group) {
      box.appendChild(el("p", "", `ถามคนที่เลือก ${quoted(f.show_if_labels)} · ตอบ ${f.answered_count} คน น้อยกว่า 3 คน จึงไม่แสดงตัวเลข เพื่อไม่ให้รู้ว่าใครตอบ`));
      return box;
    }
    box.appendChild(el("p", "", `จาก ${f.eligible_count} คนที่เลือก ${quoted(f.show_if_labels)} · ตอบ ${f.answered_count} คน`));
    renderBars(box, f.results, f.answered_count);
    return box;
  }

  // Main question bars, each follow-up placed right under the last choice that reveals it.
  function renderQuestionResults(container, results, answered, followUps) {
    const rows = renderBars(container, results, answered);
    const lastPlaced = new Map();
    for (const f of followUps || []) {
      const anchors = f.show_if.map((id) => rows.get(id)).filter(Boolean);
      const anchor = anchors[anchors.length - 1];
      const box = followUpBox(f);
      if (!anchor) {
        container.appendChild(box);
        continue;
      }
      (lastPlaced.get(anchor) || anchor).after(box);
      lastPlaced.set(anchor, box);
    }
  }

  function renderStats(stats) {
    participantsCountEl.textContent = `Participants: ${stats.total_participants}`;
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
    wsStatusEl.textContent = "Connecting...";

    ws = new WebSocket(url);
    ws.onopen = () => {
      wsStatusEl.textContent = "Live";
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
        wsStatusEl.textContent = "Session not found";
        return;
      }
      wsStatusEl.textContent = "Reconnecting...";
      reconnectTimer = setTimeout(connect, RECONNECT_DELAY_MS);
    };
  }

  connect();
})();
