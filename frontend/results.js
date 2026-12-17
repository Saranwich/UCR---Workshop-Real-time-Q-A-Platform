// Result bars shared by the big screen and the combined summary.
window.Results = (() => {
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // One bar per choice; the most chosen (ties included) get a "มากที่สุด" tag. Returns rows by choice id.
  // skipEmpty leaves out choices nobody picked (long reason lists under each place).
  function renderBars(container, results, answered, skipEmpty = false) {
    const rows = new Map();
    if (results.question_type === "free_text") {
      for (const answer of results.free_text_answers) container.appendChild(el("div", "text-answer", answer));
      return rows;
    }
    const totalBase = Math.max(answered, 1);
    const most = Math.max(0, ...results.choice_counts.map((c) => c.count));
    results.choice_counts.forEach((item, i) => {
      if (skipEmpty && item.count === 0) return;
      const row = el("div", "bar-row");
      row.dataset.c = String(i + 1); // same colour and number as the choice on the phones
      const labelRow = el("div", "bar-label");
      const left = el("span", "");
      left.append(el("span", "choice-num", String(i + 1)), item.label);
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
    });
    return rows;
  }

  const quoted = (labels) => labels.map((l) => `"${l}"`).join(" หรือ ");

  function followUpBox(f) {
    const box = el("div", "follow-up-results");
    box.appendChild(el("h3", "", `↳ ${f.text}`));
    const who = f.only_if_changed ? `คนที่ย้ายมา ${quoted(f.show_if_labels)}`
      : f.only_if_same ? `คนที่ยังอยู่ ${quoted(f.show_if_labels)}` : `คนที่เลือก ${quoted(f.show_if_labels)}`;
    if (f.small_group) {
      box.appendChild(el("p", "", `ถาม${who} · ตอบ ${f.answered_count} คน น้อยกว่า 3 คน จึงไม่แสดงตัวเลข เพื่อไม่ให้รู้ว่าใครตอบ`));
      return box;
    }
    box.appendChild(el("p", "", `จาก ${f.eligible_count} ${who} · ตอบ ${f.answered_count} คน`));
    renderBars(box, f.results, f.answered_count, true);
    return box;
  }

  // Main question bars, each follow-up placed right under the last choice that reveals it.
  function renderQuestionResults(container, results, answered, followUps) {
    const rows = renderBars(container, results, answered);
    const lastPlaced = new Map();
    for (const f of followUps || []) {
      if (f.eligible_count === 0) continue; // nobody was asked it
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

  // Agent colours, the same as the outfit on the phones (frontend/avatar.js).
  const AGENT_COLOR = {
    out_work: "#2f7fd0",
    carer: "#e0607a",
    home_work: "#e8952f",
    elder_carer: "#8a63c9",
    other: "#25a383",
  };

  // Questions after the daily-routine question: one stacked bar per agent type, split by the same choice
  // colours and numbers as the bars above. Every group is shown, however small.
  function renderByAgent(container, groups, choiceOrder) {
    if (!groups || !groups.length) return;
    const box = el("div", "by-agent");
    box.appendChild(el("h3", "", "แยกตาม Agent"));
    const order = new Map(choiceOrder.map((c, i) => [c.choice_id, i + 1]));
    for (const g of groups) {
      const row = el("div", "agent-row");
      const head = el("div", "agent-head");
      const chip = el("span", "agent-chip", g.agent ? `Agent ${g.agent}` : "ไม่ระบุ");
      chip.style.background = AGENT_COLOR[g.choice_id] || "#8b97a1";
      head.append(chip, el("span", "agent-label", g.label), el("span", "agent-n", `${g.answered_count} คน`));
      row.appendChild(head);
      if (g.small_group || !g.choice_counts) {
        row.appendChild(el("p", "agent-hidden", "ไม่ถึง 3 คน จึงไม่แสดงว่าเลือกอะไร"));
      } else {
        const bar = el("div", "agent-bar");
        for (const c of g.choice_counts) {
          if (!c.count) continue;
          const pct = (c.count / Math.max(g.answered_count, 1)) * 100;
          const seg = el("div", "agent-seg");
          seg.dataset.c = String(order.get(c.choice_id) || 9);
          seg.style.flexBasis = `${pct}%`;
          seg.title = `${c.label}: ${c.count} คน`;
          seg.append(el("span", "choice-num", String(order.get(c.choice_id) || "")), el("span", "agent-seg-count", `${c.count} คน`));
          bar.appendChild(seg);
        }
        row.appendChild(bar);
      }
      box.appendChild(row);
    }
    container.appendChild(box);
  }

  return { el, renderBars, renderQuestionResults, renderByAgent };
})();
