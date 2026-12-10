(() => {
  const RECONNECT_DELAY_MS = 2000;
  const pathParts = window.location.pathname.split("/").filter(Boolean);
  const sessionId = decodeURIComponent(pathParts[pathParts.length - 1] || "");
  const storageKey = `ucr_pid_${sessionId}`;

  const sessionTitle = document.getElementById("session-title");
  const connStatus = document.getElementById("conn-status");

  const joinSection = document.getElementById("join-section");
  const joinForm = document.getElementById("join-form");
  const ageInput = document.getElementById("age-input");
  const joinError = document.getElementById("join-error");

  const lobbySection = document.getElementById("lobby-section");
  const questionSection = document.getElementById("question-section");
  const endedSection = document.getElementById("ended-section");

  const qProgress = document.getElementById("q-progress");
  const qLockedBadge = document.getElementById("q-locked-badge");
  const qText = document.getElementById("q-text");
  const qImg = document.getElementById("q-img");
  const choicesContainer = document.getElementById("choices-container");
  const textContainer = document.getElementById("text-container");
  const freeTextInput = document.getElementById("free-text-input");
  const answerForm = document.getElementById("answer-form");
  const btnSubmit = document.getElementById("btn-submit");
  const btnClear = document.getElementById("btn-clear");
  const answerFeedback = document.getElementById("answer-feedback");
  const answerError = document.getElementById("answer-error");

  let participantId = localStorage.getItem(storageKey);
  let currentSession = null;
  let currentMyResponse = null;
  let renderedQuestionId = null;
  let ws = null;
  let reconnectTimer = null;

  function showOnly(section) {
    joinSection.hidden = section !== joinSection;
    lobbySection.hidden = section !== lobbySection;
    questionSection.hidden = section !== questionSection;
    endedSection.hidden = section !== endedSection;
  }

  function showFeedback(text) {
    answerError.hidden = true;
    answerFeedback.textContent = text;
    answerFeedback.hidden = !text;
  }

  function showAnswerError(text) {
    answerFeedback.hidden = true;
    answerError.textContent = text;
    answerError.hidden = !text;
  }

  function applyLockState(locked) {
    qLockedBadge.hidden = !locked;
    btnSubmit.disabled = locked;
    btnClear.disabled = locked;
    freeTextInput.disabled = locked;
    for (const input of choicesContainer.querySelectorAll("input")) {
      input.disabled = locked;
    }
  }

  function renderQuestion(state, myResponse) {
    const q = state.current_question;
    qProgress.textContent = `Question ${state.current_question_index} / ${state.total_questions}`;
    qText.textContent = q.text;

    if (q.image_url) {
      qImg.src = q.image_url;
      qImg.hidden = false;
    } else {
      qImg.hidden = true;
    }

    const questionChanged = renderedQuestionId !== q.id;
    renderedQuestionId = q.id;

    if (questionChanged) {
      showFeedback("");
      showAnswerError("");
      choicesContainer.replaceChildren();

      if (q.type === "free_text") {
        textContainer.hidden = false;
        freeTextInput.value = myResponse && myResponse.answer_text ? myResponse.answer_text : "";
      } else {
        textContainer.hidden = true;
        const inputType = q.type === "single_choice" ? "radio" : "checkbox";
        const selectedSet = new Set(myResponse ? myResponse.choice_ids : []);

        for (const choice of q.choices) {
          const row = document.createElement("label");
          row.className = "choice-row";

          const input = document.createElement("input");
          input.type = inputType;
          input.name = "choice";
          input.value = choice.id;
          input.checked = selectedSet.has(choice.id);

          const span = document.createElement("span");
          span.textContent = choice.label;

          row.appendChild(input);
          row.appendChild(span);

          if (choice.image_url) {
            const img = document.createElement("img");
            img.src = choice.image_url;
            img.alt = choice.label;
            row.appendChild(img);
          }

          choicesContainer.appendChild(row);
        }
      }
    }

    applyLockState(state.is_current_question_locked);
  }

  function renderSession(state, myResponse) {
    currentSession = state;
    currentMyResponse = myResponse;
    sessionTitle.textContent = state.title;

    if (state.status === "LOBBY") {
      renderedQuestionId = null;
      showOnly(lobbySection);
      return;
    }
    if (state.status === "ENDED") {
      renderedQuestionId = null;
      showOnly(endedSection);
      return;
    }
    if (state.current_question) {
      showOnly(questionSection);
      renderQuestion(state, myResponse);
    }
  }

  async function syncState() {
    if (!participantId) {
      showOnly(joinSection);
      return false;
    }
    const res = await fetch(
      `/api/sessions/${encodeURIComponent(sessionId)}/participants/${encodeURIComponent(participantId)}`
    );
    if (res.status === 404) {
      localStorage.removeItem(storageKey);
      participantId = null;
      showOnly(joinSection);
      return false;
    }
    if (!res.ok) {
      return false;
    }
    const data = await res.json();
    renderedQuestionId = null;
    renderSession(data.session, data.my_response);
    return true;
  }

  function connectWebSocket() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (ws) {
      ws.onclose = null;
      ws.close();
    }

    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${window.location.host}/ws/sessions/${encodeURIComponent(sessionId)}?role=participant`;
    connStatus.textContent = "Connecting...";

    ws = new WebSocket(url);
    ws.onopen = () => {
      connStatus.textContent = "Live";
    };
    ws.onmessage = async (event) => {
      const msg = JSON.parse(event.data);
      if (msg.event === "session_updated") {
        const nextState = msg.data;
        const questionChanged =
          !currentSession || currentSession.current_question_id !== nextState.current_question_id;
        if (questionChanged && participantId && nextState.status === "IN_PROGRESS") {
          await syncState();
        } else {
          renderSession(nextState, currentMyResponse);
        }
      }
    };
    ws.onclose = () => {
      connStatus.textContent = "Reconnecting...";
      reconnectTimer = setTimeout(async () => {
        if (participantId) {
          const ok = await syncState();
          if (ok) {
            connectWebSocket();
          }
        }
      }, RECONNECT_DELAY_MS);
    };
  }

  joinForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    joinError.hidden = true;
    const age = Number.parseInt(ageInput.value, 10);

    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/join`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ age }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      joinError.textContent = data.detail || `Join failed (${res.status})`;
      joinError.hidden = false;
      return;
    }
    participantId = data.participant_id;
    localStorage.setItem(storageKey, participantId);
    const ok = await syncState();
    if (ok) {
      connectWebSocket();
    }
  });

  async function sendResponse(payload, feedbackText) {
    if (!participantId || !currentSession || !currentSession.current_question) {
      return;
    }
    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/responses`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        participant_id: participantId,
        question_id: currentSession.current_question.id,
        ...payload,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showAnswerError(data.detail || `Submit failed (${res.status})`);
      return;
    }
    currentMyResponse = data.my_response;
    showFeedback(feedbackText);
  }

  answerForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!currentSession || !currentSession.current_question) {
      return;
    }
    const q = currentSession.current_question;
    if (q.type === "free_text") {
      await sendResponse({ answer_text: freeTextInput.value }, "บันทึกคำตอบแล้ว");
      return;
    }
    const selected = Array.from(choicesContainer.querySelectorAll("input:checked")).map(
      (el) => el.value
    );
    await sendResponse({ choice_ids: selected }, selected.length ? "บันทึกคำตอบแล้ว" : "ล้างคำตอบแล้ว");
  });

  btnClear.addEventListener("click", async () => {
    if (!currentSession || !currentSession.current_question) {
      return;
    }
    const q = currentSession.current_question;
    if (q.type === "free_text") {
      freeTextInput.value = "";
      await sendResponse({ answer_text: null }, "ล้างคำตอบแล้ว");
    } else {
      for (const input of choicesContainer.querySelectorAll("input")) {
        input.checked = false;
      }
      await sendResponse({ choice_ids: [] }, "ล้างคำตอบแล้ว");
    }
  });

  (async () => {
    const ok = await syncState();
    if (ok) {
      connectWebSocket();
    }
  })();
})();
