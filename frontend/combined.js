// Combined summary: /combined?sessions=<id>,<id>,... The host picks the sessions, so practice runs never leak in.
// The two resident groups (lf, krt) share a lineup and sit side by side per question; every other session
// (the agency group, or anything else listed) gets its own section.
(() => {
  const { el, renderQuestionResults } = window.Results;
  const GROUP_NAMES = { lf: "หลังแฟลตร่วมพัฒนา", krt: "คนรักถิ่น", agency: "หน่วยงาน" };
  const RESIDENTS = ["lf", "krt"];

  const container = document.getElementById("combined-container");
  const errorEl = document.getElementById("combined-error");
  const metaEl = document.getElementById("sessions-meta");

  const ids = (new URLSearchParams(window.location.search).get("sessions") || "")
    .split(",").map((s) => s.trim()).filter(Boolean);

  async function load(id) {
    const enc = encodeURIComponent(id);
    const [stateRes, summaryRes] = await Promise.all([fetch(`/api/sessions/${enc}`), fetch(`/api/sessions/${enc}/summary`)]);
    if (!stateRes.ok || !summaryRes.ok) return { id, missing: true };
    return { id, state: await stateRes.json(), summary: await summaryRes.json() };
  }

  const nameOf = (s) => (s.state.group_code ? GROUP_NAMES[s.state.group_code] : s.state.title);

  function column(session, question) {
    const col = el("div", "group-column");
    col.appendChild(el("h4", "", nameOf(session)));
    if (!question) {
      col.appendChild(el("p", "not-revealed", "ยังไม่เปิดผลข้อนี้"));
      return col;
    }
    col.appendChild(el("p", "", `ตอบ ${question.answered_count} คน`));
    const results = el("div", "results");
    renderQuestionResults(results, question.results, question.answered_count, question.follow_ups);
    col.appendChild(results);
    return col;
  }

  // One block per question revealed in any of the sessions, in lineup order, one column per session.
  function section(title, sessions) {
    const sec = el("section", "combined-section");
    sec.appendChild(el("h2", "", title));
    const questions = new Map();
    for (const s of sessions) {
      for (const q of s.summary.questions) {
        if (!questions.has(q.question_id)) questions.set(q.question_id, q);
      }
    }
    if (questions.size === 0) {
      sec.appendChild(el("p", "not-revealed", "ยังไม่มีข้อที่เปิดผล"));
      return sec;
    }
    for (const q of [...questions.values()].sort((a, b) => a.index - b.index)) {
      const block = el("div", "combined-question");
      block.appendChild(el("h3", "", `ข้อ ${q.index}: ${q.text}`));
      const row = el("div", "side-by-side");
      for (const s of sessions) row.appendChild(column(s, s.summary.questions.find((x) => x.question_id === q.question_id)));
      block.appendChild(row);
      sec.appendChild(block);
    }
    return sec;
  }

  async function main() {
    if (ids.length === 0) {
      errorEl.textContent = "ยังไม่ได้เลือก session ใส่ในลิงก์แบบ /combined?sessions=<id>,<id>";
      errorEl.hidden = false;
      return;
    }
    const loaded = await Promise.all(ids.map(load));
    const missing = loaded.filter((s) => s.missing).map((s) => s.id);
    if (missing.length) {
      errorEl.textContent = `ไม่พบ session: ${missing.join(", ")}`;
      errorEl.hidden = false;
    }
    const found = loaded.filter((s) => !s.missing);
    metaEl.textContent = found.map(nameOf).join(" · ");

    const residents = found.filter((s) => RESIDENTS.includes(s.state.group_code));
    const others = found.filter((s) => !RESIDENTS.includes(s.state.group_code));
    if (residents.length) container.appendChild(section("ชาวบ้าน", residents));
    for (const s of others) container.appendChild(section(nameOf(s), [s]));
  }

  main();
})();
