const statusPill = document.getElementById("status-pill");
const recordBtn = document.getElementById("record-btn");
const errorBanner = document.getElementById("error-banner");
const errorText = document.getElementById("error-text");
const errorDismiss = document.getElementById("error-dismiss");
const meetingList = document.getElementById("meeting-list");
const emptyState = document.getElementById("empty-state");
const meetingDetail = document.getElementById("meeting-detail");
const meetingTitleEl = document.getElementById("meeting-title");
const meetingMetaEl = document.getElementById("meeting-meta");
const notesContent = document.getElementById("notes-content");
const processNotesSection = document.getElementById("process-notes-section");
const processNotesContent = document.getElementById("process-notes-content");
const labelSpeakersBtn = document.getElementById("label-speakers-btn");
const speakerForm = document.getElementById("speaker-form");
const speakerFields = document.getElementById("speaker-fields");
const speakerSaveBtn = document.getElementById("speaker-save-btn");
const speakerCancelBtn = document.getElementById("speaker-cancel-btn");
const attendeesSidebar = document.getElementById("attendees-sidebar");
const attendeesList = document.getElementById("attendees-list");
const attendeeNameInput = document.getElementById("attendee-name-input");
const attendeeAddBtn = document.getElementById("attendee-add-btn");
const exportPdfBtn = document.getElementById("export-pdf-btn");

exportPdfBtn.addEventListener("click", () => {
  window.print();
});
const qaMessages = document.getElementById("qa-messages");
const qaForm = document.getElementById("qa-form");
const qaInput = document.getElementById("qa-input");
const qaModelSelect = document.getElementById("qa-model");
const calendarLink = document.getElementById("calendar-link");

let currentState = "idle";
let lastKnownMeetingId = null;
let selectedMeetingId = null;

const STAGE_LABELS = {
  transcribing: "Transcribing...",
  extracting: "Extracting notes...",
  rendering: "Generating notes...",
  storing: "Saving...",
  extracting_process_doc: "Extracting process documentation...",
  rendering_process_doc: "Generating process documentation...",
};

function statusLabel(status) {
  if (status.state === "recording") return "Recording...";
  if (status.state === "processing") return STAGE_LABELS[status.stage] || "Processing...";
  if (status.state === "error") return "Error";
  return "Idle";
}

function applyStatus(status) {
  statusPill.textContent = statusLabel(status);
  statusPill.className = "status-pill status-" + status.state;

  recordBtn.disabled = status.state === "processing" || status.state === "error";
  recordBtn.classList.toggle("recording", status.state === "recording");
  recordBtn.textContent = status.state === "recording" ? "Stop Recording" : "Start Recording";

  if (status.state === "error" && status.error_message) {
    errorText.textContent = status.error_message;
    errorBanner.classList.remove("hidden");
  }

  if (
    status.state === "idle" &&
    status.current_meeting_id &&
    status.current_meeting_id !== lastKnownMeetingId
  ) {
    lastKnownMeetingId = status.current_meeting_id;
    refreshMeetingList().then(() => selectMeeting(status.current_meeting_id));
  }

  currentState = status.state;
}

async function pollStatus() {
  try {
    const res = await fetch("/status");
    const status = await res.json();
    applyStatus(status);
  } catch (err) {
    // Server likely restarting/unreachable — leave last known UI state alone.
  }
}

recordBtn.addEventListener("click", async () => {
  recordBtn.disabled = true;
  try {
    if (currentState === "recording") {
      await fetch("/recording/stop", { method: "POST" });
    } else {
      await fetch("/recording/start", { method: "POST" });
    }
  } finally {
    pollStatus();
  }
});

errorDismiss.addEventListener("click", () => {
  errorBanner.classList.add("hidden");
});

async function loadCalendarStatus() {
  try {
    const res = await fetch("/auth/calendar/status");
    const data = await res.json();
    if (data.connected) {
      calendarLink.textContent = "Calendar connected";
      calendarLink.classList.add("connected");
    }
  } catch (err) {
    // Leave the default "Connect Calendar" link as-is.
  }
}

async function loadModels() {
  try {
    const res = await fetch("/models");
    const data = await res.json();
    qaModelSelect.innerHTML = "";
    for (const model of data.models) {
      const opt = document.createElement("option");
      opt.value = model;
      opt.textContent = model;
      if (model === data.default) opt.selected = true;
      qaModelSelect.appendChild(opt);
    }
  } catch (err) {
    // Leave the select empty — server will fall back to its own default anyway.
  }
}

// Track collapsed state for month sections
const collapsedMonths = new Set();

function getMonthKey(iso) {
  if (!iso) return "unknown";
  const d = new Date(iso);
  if (isNaN(d)) return "unknown";
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function formatMonthLabel(monthKey) {
  if (monthKey === "unknown") return "Unknown Date";
  const [year, month] = monthKey.split("-");
  const d = new Date(parseInt(year), parseInt(month) - 1, 1);
  return d.toLocaleString(undefined, { year: "numeric", month: "long" });
}

async function refreshMeetingList() {
  const res = await fetch("/meetings");
  const meetings = await res.json();

  // Group meetings by month
  const grouped = new Map();
  for (const m of meetings) {
    const key = getMonthKey(m.recorded_at);
    if (!grouped.has(key)) {
      grouped.set(key, []);
    }
    grouped.get(key).push(m);
  }

  meetingList.innerHTML = "";

  for (const [monthKey, monthMeetings] of grouped) {
    // Create month header
    const header = document.createElement("li");
    header.className = "month-header";
    header.dataset.month = monthKey;

    const isCollapsed = collapsedMonths.has(monthKey);
    header.classList.toggle("collapsed", isCollapsed);

    const arrow = document.createElement("span");
    arrow.className = "month-arrow";
    arrow.textContent = isCollapsed ? "▶" : "▼";

    const label = document.createElement("span");
    label.className = "month-label";
    label.textContent = formatMonthLabel(monthKey);

    const count = document.createElement("span");
    count.className = "month-count";
    count.textContent = `(${monthMeetings.length})`;

    header.appendChild(arrow);
    header.appendChild(label);
    header.appendChild(count);

    header.addEventListener("click", () => {
      if (collapsedMonths.has(monthKey)) {
        collapsedMonths.delete(monthKey);
      } else {
        collapsedMonths.add(monthKey);
      }
      refreshMeetingList();
    });

    meetingList.appendChild(header);

    // Create meeting items (hidden if collapsed)
    if (!isCollapsed) {
      for (const m of monthMeetings) {
        const li = document.createElement("li");
        li.className = "meeting-item";
        li.dataset.id = m.id;
        li.classList.toggle("selected", m.id === selectedMeetingId);
        li.innerHTML = `${escapeHtml(m.meeting_title)}<span class="meeting-date">${formatDate(m.recorded_at)}</span>`;
        li.addEventListener("click", () => selectMeeting(m.id));
        meetingList.appendChild(li);
      }
    }
  }
}

async function selectMeeting(id) {
  selectedMeetingId = id;
  document.querySelectorAll(".meeting-list .meeting-item").forEach((li) => {
    li.classList.toggle("selected", Number(li.dataset.id) === id);
  });

  const res = await fetch(`/meetings/${id}`);
  if (!res.ok) return;
  const meeting = await res.json();

  emptyState.classList.add("hidden");
  meetingDetail.classList.remove("hidden");
  attendeesSidebar.classList.remove("hidden");
  meetingTitleEl.textContent = meeting.meeting_title;
  meetingMetaEl.textContent = formatDate(meeting.recorded_at);
  notesContent.innerHTML = meeting.notes_html;
  speakerForm.classList.add("hidden");
  loadAttendees(id);

  if (meeting.process_notes_html) {
    processNotesContent.innerHTML = meeting.process_notes_html;
    processNotesSection.classList.remove("hidden");
  } else {
    processNotesContent.innerHTML = "";
    processNotesSection.classList.add("hidden");
  }

  qaMessages.innerHTML = "";
  for (const entry of meeting.qa_history || []) {
    appendMessage("question", entry.question, scopeLabel(entry.scope));
    appendMessage("answer", entry.answer, entry.model);
  }
}

qaForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const question = qaInput.value.trim();
  if (!question || selectedMeetingId === null) return;

  const scope = document.querySelector('input[name="qa-scope"]:checked').value;
  const model = qaModelSelect.value || undefined;

  appendMessage("question", question, scopeLabel(scope));
  qaInput.value = "";
  const pending = appendMessage("pending", "Thinking...");

  try {
    const res = await fetch(`/meetings/${selectedMeetingId}/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, scope, model }),
    });
    const data = await res.json();
    pending.remove();
    appendMessage(
      "answer",
      res.ok ? data.answer : `Error: ${data.detail || "request failed"}`,
      res.ok ? data.model : undefined
    );
  } catch (err) {
    pending.remove();
    appendMessage("answer", "Error: could not reach the server.");
  }
});

async function loadAttendees(meetingId) {
  const res = await fetch(`/meetings/${meetingId}/attendees`);
  if (!res.ok) return;
  const data = await res.json();

  attendeesList.innerHTML = "";
  for (const a of data.attendees) {
    const li = document.createElement("li");
    li.className = "attendee-item";

    const nameSpan = document.createElement("span");
    nameSpan.className = "attendee-name";
    nameSpan.textContent = a.name;
    li.appendChild(nameSpan);

    if (a.labels.length > 0) {
      const labelsSpan = document.createElement("span");
      labelsSpan.className = "attendee-labels";
      labelsSpan.textContent = `(${a.labels.join(", ")})`;
      li.appendChild(labelsSpan);
    } else if (data.unlabeled_speakers.length > 0) {
      const row = document.createElement("div");
      row.className = "attendee-link-row";

      const select = document.createElement("select");
      const blankOpt = document.createElement("option");
      blankOpt.value = "";
      blankOpt.textContent = "Link to speaker...";
      select.appendChild(blankOpt);
      for (const s of data.unlabeled_speakers) {
        const opt = document.createElement("option");
        opt.value = s.label;
        opt.textContent = s.sample ? `${s.label} — "${s.sample}"` : s.label;
        select.appendChild(opt);
      }
      row.appendChild(select);

      const linkBtn = document.createElement("button");
      linkBtn.className = "btn btn-secondary";
      linkBtn.textContent = "Link";
      linkBtn.addEventListener("click", async () => {
        if (!select.value) return;
        linkBtn.disabled = true;
        try {
          await fetch(`/meetings/${meetingId}/attendees/link`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: a.name, speaker_label: select.value }),
          });
          await selectMeeting(meetingId);
        } finally {
          linkBtn.disabled = false;
        }
      });
      row.appendChild(linkBtn);

      li.appendChild(row);
    }

    attendeesList.appendChild(li);
  }
}

attendeeAddBtn.addEventListener("click", async () => {
  const name = attendeeNameInput.value.trim();
  if (!name || !selectedMeetingId) return;

  attendeeAddBtn.disabled = true;
  try {
    await fetch(`/meetings/${selectedMeetingId}/attendees`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    attendeeNameInput.value = "";
    await loadAttendees(selectedMeetingId);
  } finally {
    attendeeAddBtn.disabled = false;
  }
});

labelSpeakersBtn.addEventListener("click", async () => {
  if (!selectedMeetingId) return;
  const res = await fetch(`/meetings/${selectedMeetingId}/speakers`);
  if (!res.ok) return;
  const data = await res.json();

  speakerFields.innerHTML = "";
  for (const s of data.speakers) {
    const row = document.createElement("div");
    row.className = "speaker-field";
    const label = document.createElement("label");
    label.textContent = s.sample ? `${s.label} — "${s.sample}"` : s.label;
    const input = document.createElement("input");
    input.type = "text";
    input.placeholder = "Real name";
    input.value = s.name || "";
    input.dataset.label = s.label;
    row.appendChild(label);
    row.appendChild(input);
    speakerFields.appendChild(row);
  }

  speakerForm.classList.remove("hidden");
});

speakerCancelBtn.addEventListener("click", () => {
  speakerForm.classList.add("hidden");
});

speakerSaveBtn.addEventListener("click", async () => {
  if (!selectedMeetingId) return;
  const mapping = {};
  speakerFields.querySelectorAll("input").forEach((input) => {
    mapping[input.dataset.label] = input.value.trim();
  });

  speakerSaveBtn.disabled = true;
  try {
    const res = await fetch(`/meetings/${selectedMeetingId}/speakers`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mapping }),
    });
    if (res.ok) {
      speakerForm.classList.add("hidden");
      await selectMeeting(selectedMeetingId);
    }
  } finally {
    speakerSaveBtn.disabled = false;
  }
});

function scopeLabel(scope) {
  return scope === "all" ? "all meetings" : "this meeting";
}

function appendMessage(kind, text, tag) {
  const div = document.createElement("div");
  div.className = `qa-message ${kind}`;
  div.textContent = tag ? `[${tag}] ${text}` : text;
  qaMessages.appendChild(div);
  qaMessages.scrollTop = qaMessages.scrollHeight;
  return div;
}

function formatDate(iso) {
  if (!iso) return "Unknown date";
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function escapeHtml(s) {
  const div = document.createElement("div");
  div.textContent = s;
  return div.innerHTML;
}

loadModels();
loadCalendarStatus();
refreshMeetingList();
pollStatus();
setInterval(pollStatus, 1200);
