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

  const joinUrl = `${window.location.origin}/s/${encodeURIComponent(sessionId)}`;
  qrImg.src = `/api/sessions/${encodeURIComponent(sessionId)}/qr.svg`;
  joinUrlEl.textContent = joinUrl;

  let ws = null;
  let reconnectTimer = null;

  function showOnly(view) {
    lobbyView.hidden = view !== lobbyView;
    questionView.hidden = view !== questionView;
    endedView.hidden = view !== endedView;
  }

  function renderSession(state) {
    titleEl.textContent = state.title;

    if (state.status === "LOBBY") {
      showOnly(lobbyView);
      return;
    }
    if (state.status === "ENDED") {
      showOnly(endedView);
      return;
    }
    if (state.current_question) {
      showOnly(questionView);
      qProgressEl.textContent = `Question ${state.current_question_index} / ${state.total_questions}`;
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

  function renderStats(stats) {
    participantsCountEl.textContent = `Participants: ${stats.total_participants}`;
    lobbyCountEl.textContent = String(stats.total_participants);
    answeredStatEl.textContent = `Answered: ${stats.answered_count} / ${stats.total_participants}`;

    resultsContainer.replaceChildren();
    if (!stats.results) {
      return;
    }

    if (stats.results.question_type === "free_text") {
      for (const answer of stats.results.free_text_answers) {
        const div = document.createElement("div");
        div.className = "text-answer";
        div.textContent = answer;
        resultsContainer.appendChild(div);
      }
      return;
    }

    const totalBase = Math.max(stats.answered_count, 1);
    for (const item of stats.results.choice_counts) {
      const row = document.createElement("div");
      row.className = "bar-row";

      const labelRow = document.createElement("div");
      labelRow.className = "bar-label";
      const left = document.createElement("span");
      left.textContent = item.label;
      const right = document.createElement("strong");
      right.textContent = String(item.count);
      labelRow.appendChild(left);
      labelRow.appendChild(right);

      const track = document.createElement("div");
      track.className = "bar-track";
      const fill = document.createElement("div");
      fill.className = "bar-fill";
      const pct = Math.min(100, Math.round((item.count / totalBase) * 100));
      fill.style.width = `${pct}%`;
      track.appendChild(fill);

      row.appendChild(labelRow);
      row.appendChild(track);
      resultsContainer.appendChild(row);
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
