(function () {
  "use strict";

  function showToast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(window.__toastTimer);
    window.__toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
  }

  function escHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function initials(name) {
    return (name || "ST")
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((p) => p[0].toUpperCase())
      .join("");
  }

  function formatBotText(raw) {
    let s = escHtml(raw);
    s = s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    s = s.replace(
      /`([^`]+)`/g,
      '<code class="font-mono" style="background:var(--bg-subtle);padding:1px 6px;border-radius:5px;">$1</code>'
    );
    s = s.replace(/_(.+?)_/g, "<em>$1</em>");
    return s;
  }

  async function apiJson(url, options = {}) {
    const resp = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || `Request failed (${resp.status})`);
    }
    return data;
  }

  function initThemeAndStorageModals() {
    const themeBtn = document.getElementById("btn-theme-toggle");
    if (themeBtn) {
      const updateLbl = () => {
        const cur = document.documentElement.getAttribute("data-theme") || "dark";
        themeBtn.textContent = cur === "dark" ? "Light Mode" : "Dark Mode";
      };
      updateLbl();
      themeBtn.addEventListener("click", () => {
        const cur = document.documentElement.getAttribute("data-theme") || "dark";
        const next = cur === "dark" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", next);
        localStorage.setItem("attendiq-theme", next);
        updateLbl();
      });
    }

    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById(btn.dataset.closeModal).classList.remove("open");
      });
    });

    const storageBtn = document.getElementById("btn-open-storage-modal");
    const storageModal = document.getElementById("modal-storage");
    if (storageBtn && storageModal) {
      storageBtn.addEventListener("click", async () => {
        storageModal.classList.add("open");
        const body = document.getElementById("storage-modal-body");
        try {
          const d = await apiJson("/api/system/storage");
          const rows = Object.entries(d.tables || {})
            .map(
              ([k, v]) =>
                `<tr><td class="font-mono">${escHtml(k)}</td><td class="font-mono" style="font-weight:700;">${escHtml(v)} rows</td></tr>`
            )
            .join("");
          body.innerHTML = `
            <p style="margin-top:0;color:var(--ink-muted);">All application data is persisted locally inside a relational SQLite database file:</p>
            <div style="background:var(--bg);border:1px solid var(--border);padding:10px 12px;border-radius:10px;margin-bottom:14px;">
              <div style="font-size:0.72rem;color:var(--ink-muted);text-transform:uppercase;">Database File Path</div>
              <div class="font-mono" style="font-size:0.78rem;word-break:break-all;margin-top:2px;">${escHtml(d.db_path)}</div>
              <div style="font-size:0.75rem;color:var(--accent);margin-top:4px;">${escHtml(d.engine)} · ${escHtml(d.size_kb)} KB</div>
            </div>
            <table class="ledger"><thead><tr><th>SQLite Table</th><th>Stored Records</th></tr></thead><tbody>${rows}</tbody></table>
          `;
        } catch (err) {
          body.textContent = err.message;
        }
      });
    }

    // Shared Profile Details Modal (Admin / Teacher / Student)
    const profileModal = document.getElementById("modal-profile");
    const openProfileBtns = [
      document.getElementById("btn-open-profile-modal"),
      document.getElementById("btn-user-pill-profile"),
    ].filter(Boolean);

    async function loadAndOpenProfile() {
      if (!profileModal) return;
      profileModal.classList.add("open");
      const box = document.getElementById("profile-summary-box");
      try {
        const res = await apiJson("/api/auth/me");
        const u = res.user || {};
        const d = res.details || {};
        const roleLabel =
          u.role === "admin" ? "Administration" : u.role === "teacher" ? "Faculty / Teacher" : "Student";
        document.getElementById("profile-modal-sub").textContent = `${roleLabel} · ${u.usn}`;

        document.getElementById("prof-name").value = u.full_name || "";
        document.getElementById("prof-email").value = u.email || "";
        document.getElementById("prof-password").value = "";
        const subjGroup = document.getElementById("prof-subject-group");
        if (u.role === "teacher" || u.role === "admin") {
          subjGroup.style.display = "block";
          document.getElementById("prof-subject").value = u.subject || "";
        } else {
          subjGroup.style.display = "none";
        }

        let chipsHtml = `
          <div class="meta-chip"><strong>USN / ID:</strong> <span class="font-mono">${escHtml(u.usn)}</span></div>
          <div class="meta-chip"><strong>Role:</strong> ${escHtml(roleLabel)}</div>
        `;
        if (u.role === "student") {
          const subsTxt = (d.subjects || []).map((s) => s.code).join(", ") || "None";
          chipsHtml += `
            <div class="meta-chip"><strong>Class &amp; Sec:</strong> ${escHtml(u.class_name || "—")} · ${escHtml(u.section_name || "—")}</div>
            <div class="meta-chip"><strong>Advisor:</strong> ${escHtml(d.advisor_name || "—")}</div>
            <div class="meta-chip"><strong>Attendance:</strong> ${escHtml(d.overall_percentage ?? 0)}% (${escHtml(d.attended ?? 0)}/${escHtml(d.total ?? 0)})</div>
            <div class="meta-chip"><strong>Subjects:</strong> <span class="font-mono">${escHtml(subsTxt)}</span></div>
          `;
        } else if (u.role === "teacher") {
          const advTxt = (d.advised_sections || []).map((s) => `${s.class_name} ${s.section_name}`).join(", ") || "None";
          const teachTxt = (d.teaching_subjects || []).map((s) => s.code).join(", ") || "None";
          chipsHtml += `
            <div class="meta-chip"><strong>Department:</strong> ${escHtml(u.subject || "General")}</div>
            <div class="meta-chip"><strong>Advised Sections:</strong> ${escHtml(advTxt)}</div>
            <div class="meta-chip"><strong>Subjects Taught:</strong> <span class="font-mono">${escHtml(teachTxt)}</span></div>
          `;
        } else {
          chipsHtml += `
            <div class="meta-chip"><strong>Scope:</strong> ${escHtml(d.classes_count)} Classes · ${escHtml(d.sections_count)} Sections · ${escHtml(d.subjects_count)} Subjects</div>
            <div class="meta-chip"><strong>Users:</strong> ${escHtml(d.teachers_count)} Teachers · ${escHtml(d.students_count)} Students</div>
          `;
        }

        box.innerHTML = `
          <div style="display:flex;align-items:center;gap:12px;padding:12px;border-radius:12px;background:var(--bg);border:1px solid var(--border);margin-bottom:10px;">
            <div class="avatar-dot" style="width:44px;height:44px;font-size:1rem;">${escHtml(initials(u.full_name))}</div>
            <div>
              <div style="font-weight:700;font-size:1rem;">${escHtml(u.full_name)}</div>
              <div style="font-size:0.78rem;color:var(--ink-muted);">${escHtml(u.email || "No email added")}</div>
            </div>
          </div>
          <div class="meta-chips" style="margin-top:0;">${chipsHtml}</div>
        `;
      } catch (err) {
        box.textContent = err.message;
      }
    }

    openProfileBtns.forEach((b) => b.addEventListener("click", loadAndOpenProfile));

    const profForm = document.getElementById("form-update-profile");
    if (profForm) {
      profForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          const newName = document.getElementById("prof-name").value.trim();
          const res = await apiJson("/api/auth/profile", {
            method: "POST",
            body: JSON.stringify({
              full_name: newName,
              email: document.getElementById("prof-email").value.trim(),
              subject: document.getElementById("prof-subject").value.trim(),
              new_password: document.getElementById("prof-password").value,
            }),
          });
          const pillStrong = document.querySelector("#btn-user-pill-profile strong");
          if (pillStrong) pillStrong.textContent = newName;
          showToast(res.message);
          await loadAndOpenProfile();
        } catch (err) {
          showToast(err.message);
        }
      });
    }
  }

  // ── Chatbot Controller ────────────────────────────────────────────────────

  function initChatbot(onAttendanceMutated) {
    const msgList = document.getElementById("chat-messages");
    const suggBox = document.getElementById("chat-suggestions");
    const chatForm = document.getElementById("chat-form");
    const chatInput = document.getElementById("chat-input");
    const clearBtn = document.getElementById("btn-clear-chat");
    if (!msgList || !chatForm) return;

    function renderSuggestions(suggestions) {
      if (!suggBox) return;
      suggBox.innerHTML = "";
      (suggestions || []).slice(0, 5).forEach((text) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "chip-btn";
        btn.textContent = text;
        btn.addEventListener("click", () => sendMessage(text));
        suggBox.appendChild(btn);
      });
    }

    function appendMessage(msg) {
      const wrap = document.createElement("div");
      wrap.className = `msg ${msg.sender === "user" ? "user" : "bot"}`;

      const bubble = document.createElement("div");
      bubble.className = "msg-bubble";
      bubble.innerHTML = msg.sender === "user" ? escHtml(msg.message) : formatBotText(msg.message);
      wrap.appendChild(bubble);

      if (msg.sender === "bot" && Array.isArray(msg.cards)) {
        msg.cards.forEach((card) => {
          const cardEl = document.createElement("div");
          cardEl.className = "chat-card";
          let inner = `<div class="chat-card-title">${escHtml(card.title)}</div>`;
          if (Array.isArray(card.metrics) && card.metrics.length) {
            inner += '<div class="chat-card-metrics">';
            card.metrics.forEach((m) => {
              inner += `<div class="chat-metric"><span>${escHtml(m.label)}</span><strong>${escHtml(m.value)}</strong></div>`;
            });
            inner += "</div>";
          }
          if (Array.isArray(card.items) && card.items.length) {
            inner += '<ul class="chat-card-list">';
            card.items.forEach((it) => {
              inner += `<li>${escHtml(it)}</li>`;
            });
            inner += "</ul>";
          }
          cardEl.innerHTML = inner;
          wrap.appendChild(cardEl);
        });
      }

      msgList.appendChild(wrap);
      msgList.scrollTop = msgList.scrollHeight;
    }

    async function loadHistory() {
      try {
        const data = await apiJson("/api/chat/history");
        msgList.innerHTML = "";
        let latestSuggestions = [];
        (data.messages || []).forEach((m) => {
          appendMessage(m);
          if (m.sender === "bot" && Array.isArray(m.suggestions) && m.suggestions.length) {
            latestSuggestions = m.suggestions;
          }
        });
        renderSuggestions(latestSuggestions);
      } catch (err) {
        showToast(err.message);
      }
    }

    async function sendMessage(text) {
      const clean = (text || "").trim();
      if (!clean) return;
      appendMessage({ sender: "user", message: clean });
      chatInput.value = "";
      chatInput.disabled = true;

      try {
        const res = await apiJson("/api/chat/message", {
          method: "POST",
          body: JSON.stringify({ message: clean }),
        });
        appendMessage(res.bot_message);
        renderSuggestions(res.bot_message.suggestions || []);
        if (res.refresh_attendance && typeof onAttendanceMutated === "function") {
          onAttendanceMutated();
        }
      } catch (err) {
        appendMessage({ sender: "bot", message: `Error: ${err.message}`, cards: [] });
      } finally {
        chatInput.disabled = false;
        chatInput.focus();
      }
    }

    chatForm.addEventListener("submit", (e) => {
      e.preventDefault();
      sendMessage(chatInput.value);
    });

    if (clearBtn) {
      clearBtn.addEventListener("click", async () => {
        await apiJson("/api/chat/clear", { method: "POST" });
        await loadHistory();
        showToast("Chat reset");
      });
    }

    loadHistory();
  }

  // ── Login & Registration (USN + Password) ─────────────────────────────────

  function initLoginPage() {
    const roleInput = document.getElementById("auth-role");
    const modeInput = document.getElementById("auth-mode");
    const usnInput = document.getElementById("usn");
    const usnLabel = document.getElementById("usn-label");
    const pwInput = document.getElementById("password");
    const pwToggle = document.getElementById("btn-pw-toggle");
    const registerFields = document.getElementById("register-fields");
    const teacherExtra = document.getElementById("teacher-extra-fields");
    const studentExtra = document.getElementById("student-extra-fields");
    const submitBtn = document.getElementById("auth-submit");
    const errorBox = document.getElementById("auth-error");
    const regClassSel = document.getElementById("reg-class");
    const regSecSel = document.getElementById("reg-section");
    let classesCache = [];

    function showError(msg) {
      errorBox.textContent = msg;
      errorBox.classList.add("show");
    }

    function clearError() {
      errorBox.classList.remove("show");
    }

    pwToggle.addEventListener("click", () => {
      const isPw = pwInput.type === "password";
      pwInput.type = isPw ? "text" : "password";
      pwToggle.textContent = isPw ? "Hide" : "Show";
    });

    function syncUI() {
      clearError();
      const role = roleInput.value;
      if (role === "admin") {
        modeInput.value = "login";
      }
      const mode = modeInput.value;

      document.querySelectorAll(".role-tab").forEach((t) => {
        t.classList.toggle("active", t.dataset.role === role);
      });

      const modeBar = document.getElementById("mode-switch-bar");
      if (modeBar) {
        modeBar.style.display = role === "admin" ? "none" : "flex";
      }

      document.querySelectorAll(".mode-tab").forEach((m) => {
        m.classList.toggle("active", m.dataset.mode === mode);
      });

      const isReg = mode === "register" && role !== "admin";
      registerFields.style.display = isReg ? "block" : "none";
      teacherExtra.style.display = isReg && role === "teacher" ? "block" : "none";
      studentExtra.style.display = isReg && role === "student" ? "block" : "none";

      if (role === "admin") {
        usnLabel.textContent = "Administration ID";
        usnInput.placeholder = "e.g. ADM001";
      } else if (role === "teacher") {
        usnLabel.textContent = "Faculty USN / ID";
        usnInput.placeholder = "e.g. FAC001";
      } else {
        usnLabel.textContent = "Student USN";
        usnInput.placeholder = "e.g. 1MS24CS001";
      }

      const roleLabel =
        role === "admin" ? "Administration" : role === "teacher" ? "Teacher" : "Student";
      submitBtn.textContent = isReg ? `Register ${roleLabel} USN` : `Sign In as ${roleLabel}`;

      // Show ONLY demo logins matching the active role tab
      const demoTitle = document.getElementById("demo-box-title");
      if (demoTitle) {
        demoTitle.textContent = `Quick 1-Click ${roleLabel} Demo Access`;
      }
      document.querySelectorAll(".demo-pill").forEach((pill) => {
        pill.style.display = pill.dataset.demoRole === role ? "block" : "none";
      });
    }

    function populateSections(classId) {
      const cls = classesCache.find((c) => String(c.id) === String(classId));
      regSecSel.innerHTML = "";
      (cls ? cls.sections : []).forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s.id;
        opt.textContent = `Section ${s.name}`;
        regSecSel.appendChild(opt);
      });
    }

    async function loadClasses() {
      try {
        const data = await apiJson("/api/classes");
        classesCache = data.classes || [];
        regClassSel.innerHTML = "";
        classesCache.forEach((c) => {
          const opt = document.createElement("option");
          opt.value = c.id;
          opt.textContent = c.name;
          regClassSel.appendChild(opt);
        });
        if (classesCache.length) populateSections(classesCache[0].id);
      } catch (_) {}
    }

    regClassSel.addEventListener("change", () => populateSections(regClassSel.value));

    document.querySelectorAll(".role-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        roleInput.value = btn.dataset.role;
        syncUI();
      });
    });

    document.querySelectorAll(".mode-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        modeInput.value = btn.dataset.mode;
        syncUI();
      });
    });

    document.getElementById("auth-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      clearError();
      const role = roleInput.value;
      const mode = modeInput.value;
      const usn = usnInput.value.trim().toUpperCase();
      const password = pwInput.value;

      try {
        if (mode === "login") {
          const res = await apiJson("/api/auth/login", {
            method: "POST",
            body: JSON.stringify({ usn, password, role }),
          });
          window.location.href = res.redirect;
        } else {
          const payload = {
            role,
            usn,
            password,
            full_name: document.getElementById("full_name").value.trim(),
            email: document.getElementById("email").value.trim(),
          };
          if (role === "teacher") {
            payload.subject = document.getElementById("subject").value.trim();
          } else {
            payload.class_id = Number(regClassSel.value);
            payload.section_id = Number(regSecSel.value);
          }
          const res = await apiJson("/api/auth/register", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          window.location.href = res.redirect;
        }
      } catch (err) {
        showError(err.message);
      }
    });

    document.querySelectorAll(".demo-pill").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const role = btn.dataset.demoRole;
        const usn = btn.dataset.demoUsn;
        const password = btn.dataset.demoPw;
        roleInput.value = role;
        modeInput.value = "login";
        syncUI();
        usnInput.value = usn;
        pwInput.value = password;
        try {
          const res = await apiJson("/api/auth/login", {
            method: "POST",
            body: JSON.stringify({ usn, password, role }),
          });
          window.location.href = res.redirect;
        } catch (err) {
          showError(err.message);
        }
      });
    });

    loadClasses();
    syncUI();
  }

  // ── Teacher Dashboard ─────────────────────────────────────────────────────

  function initTeacherPage() {
    const classSel = document.getElementById("teacher-class-select");
    const secPills = document.getElementById("teacher-section-pills");
    const subjectSel = document.getElementById("teacher-subject-select");
    const dateInput = document.getElementById("teacher-date");
    const statusFilter = document.getElementById("teacher-status-filter");
    const searchInput = document.getElementById("teacher-search");
    const tbody = document.getElementById("teacher-roster-body");

    const stuClassSel = document.getElementById("stu-class");
    const stuSecSel = document.getElementById("stu-section");

    let classesData = [];
    let selectedClassId = null;
    let selectedSectionId = null;
    let selectedSubjectId = null;
    let currentRoster = [];

    // View tabs
    document.querySelectorAll("[data-t-view]").forEach((tab) => {
      tab.addEventListener("click", () => {
        const view = tab.dataset.tView;
        document.querySelectorAll("[data-t-view]").forEach((t) => t.classList.toggle("active", t === tab));
        document.getElementById("t-view-ledger").style.display = view === "ledger" ? "block" : "none";
        document.getElementById("t-view-analytics").style.display = view === "analytics" ? "block" : "none";
        document.getElementById("t-view-leaves").style.display = view === "leaves" ? "block" : "none";
        if (view === "analytics") loadAnalytics();
        if (view === "leaves") loadLeaves();
      });
    });

    function renderModalSections(classId) {
      const cls = classesData.find((c) => Number(c.id) === Number(classId));
      stuSecSel.innerHTML = "";
      (cls ? cls.sections : []).forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s.id;
        opt.textContent = `Section ${s.name}`;
        stuSecSel.appendChild(opt);
      });
    }

    function renderSectionPills() {
      const cls = classesData.find((c) => Number(c.id) === Number(selectedClassId));
      const sections = cls ? cls.sections : [];
      if (!sections.some((s) => Number(s.id) === Number(selectedSectionId))) {
        selectedSectionId = sections.length ? sections[0].id : null;
      }
      secPills.innerHTML = "";
      sections.forEach((s) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `sec-pill ${Number(s.id) === Number(selectedSectionId) ? "active" : ""}`;
        btn.textContent = `Sec ${s.name} (${s.student_count})`;
        btn.addEventListener("click", () => {
          selectedSectionId = s.id;
          selectedSubjectId = null;
          renderSectionPills();
          loadRoster();
        });
        secPills.appendChild(btn);
      });
    }

    async function loadClasses(preserveSelection = true) {
      const data = await apiJson("/api/classes");
      classesData = data.classes || [];
      classSel.innerHTML = "";
      stuClassSel.innerHTML = "";

      classesData.forEach((c) => {
        const opt = document.createElement("option");
        opt.value = c.id;
        opt.textContent = c.name;
        classSel.appendChild(opt);
        stuClassSel.appendChild(opt.cloneNode(true));
      });

      if (!preserveSelection || !classesData.some((c) => Number(c.id) === Number(selectedClassId))) {
        selectedClassId = classesData.length ? classesData[0].id : null;
      }
      if (selectedClassId) {
        classSel.value = selectedClassId;
        stuClassSel.value = selectedClassId;
        renderModalSections(selectedClassId);
      }
      renderSectionPills();
    }

    async function openStudentDetail(studentId) {
      const modal = document.getElementById("modal-student-detail");
      modal.classList.add("open");
      try {
        const d = await apiJson(`/api/teacher/students/${studentId}`);
        document.getElementById("detail-stu-name").textContent = d.student.full_name;
        document.getElementById("detail-stu-meta").textContent = `${d.student.usn} · ${d.student.class_name} · Section ${d.student.section_name}`;
        document.getElementById("detail-stu-stats").innerHTML = `
          <div class="meta-chip"><strong>Overall:</strong> ${d.stats.percentage}%</div>
          <div class="meta-chip"><strong>Attended:</strong> ${d.stats.attended}/${d.stats.total}</div>
          <div class="meta-chip"><strong>Streak:</strong> ${d.stats.streak}d</div>
        `;
        document.getElementById("detail-stu-history").innerHTML = (d.history || [])
          .map(
            (h) =>
              `<tr><td class="font-mono">${escHtml(h.date)}</td><td><span class="badge badge-${escHtml(h.status)}">${escHtml(h.status)}</span></td><td>${escHtml(h.remarks || "—")}</td></tr>`
          )
          .join("");
      } catch (err) {
        showToast(err.message);
      }
    }

    function renderRosterTable() {
      const q = (searchInput.value || "").trim().toLowerCase();
      const sf = statusFilter.value;
      const filtered = currentRoster.filter((s) => {
        const matchesQuery =
          !q || s.full_name.toLowerCase().includes(q) || (s.usn || "").toLowerCase().includes(q);
        const dayStat = s.day_status || "unmarked";
        const matchesStatus = sf === "all" || dayStat === sf;
        return matchesQuery && matchesStatus;
      });

      if (!filtered.length) {
        tbody.innerHTML =
          '<tr><td colspan="5" style="text-align:center;padding:28px;color:var(--ink-muted);">No matching students in this class &amp; section.</td></tr>';
        return;
      }

      tbody.innerHTML = "";
      filtered.forEach((stu) => {
        const tr = document.createElement("tr");
        tr.dataset.studentId = stu.id;

        const subPct = stu.subject_percentage !== undefined ? stu.subject_percentage : stu.overall_percentage;
        const isLow = stu.total_days > 0 && subPct < 75;
        const statuses = ["present", "absent", "late", "excused"];
        const buttonsHtml = statuses
          .map(
            (st) =>
              `<button type="button" class="status-btn ${stu.day_status === st ? "active" : ""}" data-status="${st}">${
                st.charAt(0).toUpperCase() + st.slice(1)
              }</button>`
          )
          .join("");

        tr.innerHTML = `
          <td class="font-mono" style="font-weight:700;">${escHtml(stu.usn)}</td>
          <td>
            <div style="display:flex;align-items:center;gap:10px;">
              <div class="avatar-dot">${escHtml(initials(stu.full_name))}</div>
              <div>
                <button type="button" class="student-link" data-open-stu="${stu.id}">${escHtml(stu.full_name)}</button>
                <div style="font-size:0.73rem;color:var(--ink-soft);">Streak: ${stu.streak}d · ${stu.attended_days}/${stu.total_days}</div>
              </div>
            </div>
          </td>
          <td>
            <div class="pct-bar-wrap">
              <div class="pct-track">
                <div class="pct-fill ${isLow ? "low" : ""}" style="width:${Math.min(100, subPct)}%;"></div>
              </div>
              <span class="font-mono" style="font-size:0.8rem;font-weight:700;color:${
                isLow ? "var(--absent)" : "var(--ink)"
              };">${subPct}%</span>
            </div>
            <div style="font-size:0.71rem;color:var(--ink-soft);">Overall: ${stu.overall_percentage}%</div>
          </td>
          <td><div class="status-group">${buttonsHtml}</div></td>
          <td><input class="remark-input" type="text" placeholder="Optional note..." value="${escHtml(stu.day_remarks)}" /></td>
        `;

        tr.querySelector("[data-open-stu]").addEventListener("click", () => openStudentDetail(stu.id));

        tr.querySelectorAll(".status-btn").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const newStatus = btn.dataset.status;
            const remarkVal = tr.querySelector(".remark-input").value.trim();
            await saveRecords([{ student_id: stu.id, status: newStatus, remarks: remarkVal }]);
          });
        });

        tr.querySelector(".remark-input").addEventListener("change", async (e) => {
          const activeBtn = tr.querySelector(".status-btn.active");
          if (!activeBtn) return;
          await saveRecords([
            {
              student_id: stu.id,
              status: activeBtn.dataset.status,
              remarks: e.target.value.trim(),
            },
          ]);
        });

        tbody.appendChild(tr);
      });
    }

    async function loadRoster() {
      if (!selectedClassId || !selectedSectionId) return;
      try {
        const d = dateInput.value;
        const subParam = selectedSubjectId ? `&subject_id=${selectedSubjectId}` : "";
        const data = await apiJson(
          `/api/teacher/roster?class_id=${selectedClassId}&section_id=${selectedSectionId}${subParam}&date=${encodeURIComponent(d)}`
        );
        currentRoster = data.students || [];
        const subjects = data.subjects || [];
        selectedSubjectId = data.selected_subject_id || null;
        if (subjectSel) {
          subjectSel.innerHTML = subjects.length
            ? subjects
                .map(
                  (sub) =>
                    `<option value="${sub.id}" ${Number(sub.id) === Number(selectedSubjectId) ? "selected" : ""}>${escHtml(
                      sub.code
                    )} · ${escHtml(sub.name)}</option>`
                )
                .join("")
            : '<option value="">General / Homeroom</option>';
        }
        const activeSub = subjects.find((sub) => Number(sub.id) === Number(selectedSubjectId));
        const sum = data.summary || {};
        const counts = sum.counts || {};
        const sec = data.section_info || {};

        document.getElementById("ledger-heading").textContent = `${sec.class_name || ""} · Section ${
          sec.section_name || ""
        }${activeSub ? ` · ${activeSub.code}` : ""} Ledger`;
        document.getElementById("ledger-sub").textContent = `${
          activeSub ? `${activeSub.name} (${activeSub.teacher_name || "Faculty"})` : `Advisor: ${sec.teacher_name || "Faculty"}`
        } · Date: ${data.date}`;

        document.getElementById("kpi-rate").textContent = `${sum.today_rate ?? 0}%`;
        document.getElementById("kpi-marked").textContent = `${sum.marked_today ?? 0} of ${
          sum.total_students ?? 0
        } marked`;
        document.getElementById("kpi-present").textContent =
          (counts.present || 0) + (counts.late || 0) + (counts.excused || 0);
        document.getElementById("kpi-absent").textContent = counts.absent || 0;
        document.getElementById("kpi-risk").textContent = sum.low_attendance_count || 0;

        const badge = document.getElementById("leave-pending-badge");
        if (sum.pending_leaves > 0) {
          badge.style.display = "inline-flex";
          badge.textContent = sum.pending_leaves;
        } else {
          badge.style.display = "none";
        }

        renderRosterTable();
      } catch (err) {
        showToast(err.message);
      }
    }

    async function loadAnalytics() {
      if (!selectedClassId || !selectedSectionId) return;
      try {
        const subParam = selectedSubjectId ? `&subject_id=${selectedSubjectId}` : "";
        const data = await apiJson(
          `/api/teacher/analytics?class_id=${selectedClassId}&section_id=${selectedSectionId}${subParam}`
        );
        const trendBox = document.getElementById("analytics-trend-bars");
        trendBox.innerHTML = (data.trend || [])
          .map(
            (t) => `
          <div class="bar-col" title="${escHtml(t.date)}: ${t.rate}%">
            <span class="font-mono" style="font-size:0.65rem;font-weight:700;">${Math.round(t.rate)}%</span>
            <div class="bar-fill" style="height:${Math.max(8, t.rate)}%;"></div>
            <span class="bar-lbl font-mono">${escHtml(t.date.slice(5))}</span>
          </div>
        `
          )
          .join("");

        const cmpBox = document.getElementById("analytics-section-cmp");
        cmpBox.innerHTML = (data.sections || [])
          .map(
            (s) => `
          <div class="cmp-row">
            <div class="cmp-row-head">
              <strong>${escHtml(s.label)} <span style="color:var(--ink-soft);font-weight:500;">(${s.students})</span></strong>
              <span class="font-mono" style="font-weight:700;">${s.average}%</span>
            </div>
            <div class="cmp-track"><div class="cmp-fill" style="width:${Math.min(100, s.average)}%;"></div></div>
          </div>
        `
          )
          .join("");
      } catch (err) {
        showToast(err.message);
      }
    }

    async function loadLeaves() {
      try {
        const data = await apiJson("/api/teacher/leaves");
        const lbody = document.getElementById("teacher-leaves-body");
        const reqs = data.requests || [];
        if (!reqs.length) {
          lbody.innerHTML =
            '<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--ink-muted);">No leave or correction requests yet.</td></tr>';
          return;
        }
        lbody.innerHTML = reqs
          .map((r) => {
            const actions =
              r.status === "pending"
                ? `<div style="display:flex;gap:6px;">
                     <button type="button" class="btn btn-primary btn-sm" data-rev-id="${r.id}" data-rev-dec="approved">Approve</button>
                     <button type="button" class="btn btn-sm" data-rev-id="${r.id}" data-rev-dec="rejected">Reject</button>
                   </div>`
                : `<span class="badge badge-${escHtml(r.status)}">${escHtml(r.status)}</span>`;
            return `
              <tr>
                <td class="font-mono">#${r.id}</td>
                <td><strong>${escHtml(r.full_name)}</strong><div class="font-mono" style="font-size:0.74rem;color:var(--ink-muted);">${escHtml(r.usn)}</div></td>
                <td>${escHtml(r.class_name)} · ${escHtml(r.section_name)}</td>
                <td><span class="font-mono">${escHtml(r.date)}</span><div style="font-size:0.73rem;color:var(--ink-soft);text-transform:capitalize;">${escHtml(r.request_type)}</div></td>
                <td>${escHtml(r.reason)}</td>
                <td>${actions}</td>
              </tr>
            `;
          })
          .join("");

        lbody.querySelectorAll("[data-rev-id]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              const res = await apiJson(`/api/teacher/leaves/${btn.dataset.revId}/review`, {
                method: "POST",
                body: JSON.stringify({ decision: btn.dataset.revDec }),
              });
              showToast(res.message);
              await loadLeaves();
              await loadRoster();
            } catch (err) {
              showToast(err.message);
            }
          });
        });
      } catch (err) {
        showToast(err.message);
      }
    }

    async function saveRecords(records) {
      if (!records.length) {
        showToast("Mark at least one student first");
        return;
      }
      try {
        const res = await apiJson("/api/teacher/attendance", {
          method: "POST",
          body: JSON.stringify({
            date: dateInput.value,
            subject_id: selectedSubjectId ? Number(selectedSubjectId) : null,
            records,
          }),
        });
        showToast(res.message);
        await loadRoster();
      } catch (err) {
        showToast(err.message);
      }
    }

    classSel.addEventListener("change", () => {
      selectedClassId = Number(classSel.value);
      selectedSubjectId = null;
      renderSectionPills();
      loadRoster();
    });
    if (subjectSel) {
      subjectSel.addEventListener("change", () => {
        selectedSubjectId = subjectSel.value ? Number(subjectSel.value) : null;
        loadRoster();
      });
    }
    stuClassSel.addEventListener("change", () => renderModalSections(stuClassSel.value));
    dateInput.addEventListener("change", loadRoster);
    statusFilter.addEventListener("change", renderRosterTable);
    searchInput.addEventListener("input", renderRosterTable);

    document.getElementById("btn-mark-all-present").addEventListener("click", async () => {
      if (!currentRoster.length) return;
      const records = currentRoster.map((s) => ({
        student_id: s.id,
        status: "present",
        remarks: s.day_remarks || "",
      }));
      await saveRecords(records);
    });

    document.getElementById("btn-save-all").addEventListener("click", async () => {
      const rows = Array.from(tbody.querySelectorAll("tr[data-student-id]"));
      const records = [];
      rows.forEach((tr) => {
        const activeBtn = tr.querySelector(".status-btn.active");
        if (activeBtn) {
          records.push({
            student_id: Number(tr.dataset.studentId),
            status: activeBtn.dataset.status,
            remarks: tr.querySelector(".remark-input").value.trim(),
          });
        }
      });
      await saveRecords(records);
    });

    document.getElementById("btn-export-csv").addEventListener("click", () => {
      if (!selectedClassId || !selectedSectionId) return;
      const subParam = selectedSubjectId ? `&subject_id=${selectedSubjectId}` : "";
      window.location.href = `/api/teacher/export?class_id=${selectedClassId}&section_id=${selectedSectionId}${subParam}&date=${encodeURIComponent(
        dateInput.value
      )}`;
    });

    document.getElementById("btn-open-class-modal").addEventListener("click", () => {
      document.getElementById("modal-class").classList.add("open");
    });
    document.getElementById("btn-open-student-modal").addEventListener("click", () => {
      stuClassSel.value = selectedClassId;
      renderModalSections(selectedClassId);
      if (selectedSectionId) stuSecSel.value = selectedSectionId;
      document.getElementById("modal-student").classList.add("open");
    });

    document.getElementById("form-add-class").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiJson("/api/teacher/classes", {
          method: "POST",
          body: JSON.stringify({
            class_name: document.getElementById("new-class-name").value.trim(),
            section_name: document.getElementById("new-section-name").value.trim(),
          }),
        });
        document.getElementById("modal-class").classList.remove("open");
        e.target.reset();
        selectedClassId = res.class_id;
        selectedSectionId = res.section_id;
        await loadClasses(true);
        await loadRoster();
        showToast(res.message);
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById("form-add-student").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiJson("/api/teacher/students", {
          method: "POST",
          body: JSON.stringify({
            usn: document.getElementById("stu-usn").value.trim().toUpperCase(),
            full_name: document.getElementById("stu-name").value.trim(),
            email: document.getElementById("stu-email").value.trim(),
            class_id: Number(stuClassSel.value),
            section_id: Number(stuSecSel.value),
            password: document.getElementById("stu-pw").value,
          }),
        });
        document.getElementById("modal-student").classList.remove("open");
        e.target.reset();
        selectedClassId = Number(stuClassSel.value);
        selectedSectionId = Number(stuSecSel.value);
        await loadClasses(true);
        await loadRoster();
        showToast(res.message);
      } catch (err) {
        showToast(err.message);
      }
    });

    loadClasses(false).then(loadRoster);
    initChatbot(() => {
      loadRoster();
      loadLeaves();
    });
  }

  // ── Student Dashboard ─────────────────────────────────────────────────────

  function initStudentPage() {
    let allHistory = [];
    let currentFilter = "all";
    let currentSubjectFilter = "all";
    let baseStats = { attended: 0, total: 0, percentage: 0 };

    document.querySelectorAll("[data-s-view]").forEach((tab) => {
      tab.addEventListener("click", () => {
        const view = tab.dataset.sView;
        document.querySelectorAll("[data-s-view]").forEach((t) => t.classList.toggle("active", t === tab));
        document.getElementById("s-view-heatmap").style.display = view === "heatmap" ? "block" : "none";
        document.getElementById("s-view-leaves").style.display = view === "leaves" ? "block" : "none";
      });
    });

    function updateSimulator() {
      const action = document.getElementById("sim-action").value;
      const days = Number(document.getElementById("sim-days").value);
      document.getElementById("sim-days-label").textContent = `${days} day${days > 1 ? "s" : ""}`;
      const newTotal = baseStats.total + days;
      const newAtt = baseStats.attended + (action === "attend" ? days : 0);
      const proj = newTotal > 0 ? ((newAtt / newTotal) * 100).toFixed(1) : "0.0";
      const color = Number(proj) >= 75 ? "var(--present)" : "var(--absent)";
      document.getElementById("sim-result-text").innerHTML =
        `If you <strong>${action}</strong> the next ${days} day(s), projected attendance becomes <strong style="color:${color};">${proj}%</strong> (${newAtt}/${newTotal}).`;
    }

    function renderSubjectsGrid(subjects) {
      const grid = document.getElementById("student-subjects-grid");
      const subFilter = document.getElementById("student-subject-filter");
      if (subFilter) {
        subFilter.innerHTML =
          '<option value="all">All Subjects</option>' +
          (subjects || [])
            .map((s) => `<option value="${s.id}">${escHtml(s.code)} · ${escHtml(s.name)}</option>`)
            .join("");
        subFilter.value = currentSubjectFilter;
      }
      if (!grid) return;
      if (!subjects || !subjects.length) {
        grid.innerHTML = '<div style="color:var(--ink-muted);font-size:0.84rem;">No subjects configured for your class yet.</div>';
        return;
      }
      grid.innerHTML = subjects
        .map((s) => {
          const isLow = s.total > 0 && s.percentage < 75;
          return `
            <div class="chart-card" style="padding:14px;">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
                <span class="badge badge-excused font-mono">${escHtml(s.code)}</span>
                <span class="font-mono" style="font-weight:800;color:${isLow ? "var(--absent)" : "var(--present)"};">${s.percentage}%</span>
              </div>
              <div style="font-weight:700;font-size:0.88rem;margin-bottom:2px;">${escHtml(s.name)}</div>
              <div style="font-size:0.74rem;color:var(--ink-muted);margin-bottom:8px;">Faculty: ${escHtml(s.teacher_name)} · ${s.attended}/${s.total}</div>
              <div class="pct-track" style="width:100%;">
                <div class="pct-fill ${isLow ? "low" : ""}" style="width:${Math.min(100, s.percentage)}%;"></div>
              </div>
            </div>
          `;
        })
        .join("");
    }

    function filteredHistory() {
      return allHistory.filter((h) => {
        const matchStatus = currentFilter === "all" || h.status === currentFilter;
        const matchSub = currentSubjectFilter === "all" || String(h.subject_id) === String(currentSubjectFilter);
        return matchStatus && matchSub;
      });
    }

    function renderHeatmap() {
      const grid = document.getElementById("student-heatmap");
      grid.innerHTML = filteredHistory()
        .slice(0, 20)
        .map(
          (row) => `
          <div class="heat-tile ${escHtml(row.status)}" title="${escHtml(row.subject_code)}: ${escHtml(row.remarks || row.status)}">
            <div class="font-mono" style="font-weight:700;">${escHtml(row.date.slice(5))} · ${escHtml(row.subject_code)}</div>
            <div style="text-transform:capitalize;font-weight:600;">${escHtml(row.status)}</div>
          </div>
        `
        )
        .join("");
    }

    function renderHistory() {
      const tbody = document.getElementById("student-history-body");
      const items = filteredHistory();
      if (!items.length) {
        tbody.innerHTML =
          '<tr><td colspan="4" style="text-align:center;padding:24px;color:var(--ink-muted);">No records match this filter.</td></tr>';
        return;
      }
      tbody.innerHTML = items
        .map(
          (row) => `
        <tr>
          <td class="font-mono" style="font-weight:700;">${escHtml(row.date)}</td>
          <td><span class="badge badge-excused font-mono">${escHtml(row.subject_code)}</span> <span style="font-size:0.8rem;">${escHtml(row.subject_name)}</span></td>
          <td><span class="badge badge-${escHtml(row.status)}">${escHtml(row.status)}</span></td>
          <td style="color:var(--ink-muted);">${escHtml(row.remarks || "—")}</td>
        </tr>
      `
        )
        .join("");
    }

    function renderLeaves(leaves) {
      const lbody = document.getElementById("student-leaves-body");
      if (!leaves.length) {
        lbody.innerHTML =
          '<tr><td colspan="5" style="text-align:center;padding:24px;color:var(--ink-muted);">No leave or correction requests submitted yet.</td></tr>';
        return;
      }
      lbody.innerHTML = leaves
        .map(
          (l) => `
        <tr>
          <td class="font-mono">#${l.id}</td>
          <td class="font-mono">${escHtml(l.date)}</td>
          <td style="text-transform:capitalize;">${escHtml(l.request_type)}</td>
          <td>${escHtml(l.reason)}</td>
          <td><span class="badge badge-${escHtml(l.status)}">${escHtml(l.status)}</span></td>
        </tr>
      `
        )
        .join("");
    }

    async function loadDashboard() {
      try {
        const data = await apiJson("/api/student/dashboard");
        const p = data.profile || {};
        const s = data.stats || {};
        const counts = s.counts || {};
        const pct = Number(s.percentage || 0);
        baseStats = { attended: s.attended || 0, total: s.total || 0, percentage: pct };

        document.getElementById("stu-pct").textContent = `${pct}%`;
        const arc = document.getElementById("student-gauge-arc");
        const circumference = 339.3;
        arc.style.strokeDashoffset = circumference - (Math.min(100, pct) / 100) * circumference;
        arc.style.stroke = pct >= 75 ? "var(--present)" : "var(--absent)";

        const badge = document.getElementById("stu-eligibility-badge");
        if (s.planner && s.planner.eligible) {
          badge.className = "badge badge-present";
          badge.textContent = "Eligible (>=75%)";
        } else {
          badge.className = "badge badge-absent";
          badge.textContent = "Below 75% Alert";
        }

        document.getElementById("stu-planner-text").textContent = s.planner
          ? `${s.planner.label}: ${s.planner.value} · ${s.attended}/${s.total} school days attended.`
          : "";

        document.getElementById("stu-meta-chips").innerHTML = `
          <div class="meta-chip"><strong>USN:</strong> <span class="font-mono">${escHtml(p.usn)}</span></div>
          <div class="meta-chip"><strong>Class &amp; Sec:</strong> ${escHtml(p.class_name || "—")} · ${escHtml(p.section_name || "—")}</div>
          <div class="meta-chip"><strong>Advisor:</strong> ${escHtml(p.teacher_name || "—")}</div>
          <div class="meta-chip"><strong>Section Rank:</strong> #${escHtml(p.section_rank)} of ${escHtml(p.section_strength)} (Avg ${escHtml(p.section_average)}%)</div>
        `;

        document.getElementById("stu-kpi-present").textContent = counts.present || 0;
        document.getElementById("stu-kpi-absent").textContent = counts.absent || 0;
        document.getElementById("stu-kpi-le").textContent = (counts.late || 0) + (counts.excused || 0);
        document.getElementById("stu-kpi-streak").textContent = `${s.streak || 0}d`;

        allHistory = data.history || [];
        renderSubjectsGrid(data.subjects || []);
        renderHeatmap();
        renderHistory();
        renderLeaves(data.leaves || []);
        updateSimulator();
      } catch (err) {
        showToast(err.message);
      }
    }

    document.getElementById("sim-action").addEventListener("change", updateSimulator);
    document.getElementById("sim-days").addEventListener("input", updateSimulator);
    const subFilterEl = document.getElementById("student-subject-filter");
    if (subFilterEl) {
      subFilterEl.addEventListener("change", () => {
        currentSubjectFilter = subFilterEl.value;
        renderHeatmap();
        renderHistory();
      });
    }

    document.querySelectorAll("[data-stu-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        currentFilter = btn.dataset.stuFilter;
        document.querySelectorAll("[data-stu-filter]").forEach((b) => {
          b.classList.toggle("active", b.dataset.stuFilter === currentFilter);
        });
        renderHistory();
      });
    });

    document.getElementById("form-student-leave").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiJson("/api/student/leaves", {
          method: "POST",
          body: JSON.stringify({
            date: document.getElementById("leave-date").value,
            request_type: document.getElementById("leave-type").value,
            reason: document.getElementById("leave-reason").value.trim(),
          }),
        });
        document.getElementById("leave-reason").value = "";
        showToast(res.message);
        await loadDashboard();
      } catch (err) {
        showToast(err.message);
      }
    });

    loadDashboard();
    initChatbot(() => loadDashboard());
  }

  // ── Administration Dashboard ──────────────────────────────────────────────

  function initAdminPage() {
    let overviewData = { teachers: [], sections: [], students: [] };
    let classesCache = [];

    document.querySelectorAll("[data-a-view]").forEach((tab) => {
      tab.addEventListener("click", () => {
        const view = tab.dataset.aView;
        document.querySelectorAll("[data-a-view]").forEach((t) => t.classList.toggle("active", t === tab));
        document.getElementById("a-view-sections").style.display = view === "sections" ? "block" : "none";
        document.getElementById("a-view-subjects").style.display = view === "subjects" ? "block" : "none";
        document.getElementById("a-view-teachers").style.display = view === "teachers" ? "block" : "none";
        document.getElementById("a-view-students").style.display = view === "students" ? "block" : "none";
      });
    });

    function populateSubjectClassSections() {
      const cSel = document.getElementById("adm-sub-class");
      const sSel = document.getElementById("adm-sub-sec");
      if (!cSel || !sSel) return;
      const cls = classesCache.find((c) => Number(c.id) === Number(cSel.value));
      sSel.innerHTML = '<option value="">All Sections of Class</option>';
      (cls ? cls.sections : []).forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s.id;
        opt.textContent = `Section ${s.name}`;
        sSel.appendChild(opt);
      });
    }

    function populateStudentClassSections() {
      const cSel = document.getElementById("adm-s-class");
      const sSel = document.getElementById("adm-s-section");
      const cls = classesCache.find((c) => Number(c.id) === Number(cSel.value));
      sSel.innerHTML = "";
      (cls ? cls.sections : []).forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s.id;
        opt.textContent = `Section ${s.name}`;
        sSel.appendChild(opt);
      });
    }

    function renderStudentsTable() {
      const q = (document.getElementById("admin-student-search").value || "").trim().toLowerCase();
      const sbody = document.getElementById("admin-students-body");
      const items = (overviewData.students || []).filter(
        (st) =>
          !q ||
          st.usn.toLowerCase().includes(q) ||
          st.full_name.toLowerCase().includes(q) ||
          (st.class_name || "").toLowerCase().includes(q)
      );
      if (!items.length) {
        sbody.innerHTML =
          '<tr><td colspan="4" style="text-align:center;padding:24px;color:var(--ink-muted);">No matching students found.</td></tr>';
        return;
      }
      sbody.innerHTML = items
        .map((st) => {
          const isLow = st.total > 0 && st.percentage < 75;
          return `
            <tr>
              <td class="font-mono" style="font-weight:700;">${escHtml(st.usn)}</td>
              <td><strong>${escHtml(st.full_name)}</strong></td>
              <td>${escHtml(st.class_name || "—")} · Section ${escHtml(st.section_name || "—")}</td>
              <td>
                <span class="font-mono" style="font-weight:700;color:${isLow ? "var(--absent)" : "var(--present)"};">
                  ${st.percentage}%
                </span>
                <span style="font-size:0.74rem;color:var(--ink-soft);"> (${st.attended}/${st.total})</span>
              </td>
            </tr>
          `;
        })
        .join("");
    }

    async function loadAdminData() {
      try {
        const [ov, clsResp] = await Promise.all([
          apiJson("/api/admin/overview"),
          apiJson("/api/classes"),
        ]);
        overviewData = ov;
        classesCache = clsResp.classes || [];

        const k = ov.kpis || {};
        document.getElementById("adm-kpi-classes").textContent = k.classes ?? 0;
        document.getElementById("adm-kpi-sections").textContent = k.sections ?? 0;
        document.getElementById("adm-kpi-teachers").textContent = k.teachers ?? 0;
        document.getElementById("adm-kpi-students").textContent = k.students ?? 0;

        // Populate quick appoint dropdowns & modal teacher dropdown
        const secSel = document.getElementById("appoint-section");
        const prevSecVal = secSel.value;
        secSel.innerHTML = (ov.sections || [])
          .map(
            (s) =>
              `<option value="${s.section_id}">${escHtml(s.class_name)} · Section ${escHtml(s.section_name)}</option>`
          )
          .join("");
        if (prevSecVal && (ov.sections || []).some((s) => String(s.section_id) === String(prevSecVal))) {
          secSel.value = prevSecVal;
        }

        function syncAppointSubjects() {
          const subSel = document.getElementById("appoint-subject");
          const advChk = document.getElementById("appoint-advisor-check");
          if (!subSel) return;
          const secObj = (ov.sections || []).find((s) => String(s.section_id) === String(secSel.value));
          const subs = secObj ? secObj.subjects || [] : [];
          subSel.innerHTML =
            '<option value="">Class Advisor (Homeroom Only)</option>' +
            subs
              .map(
                (sub) =>
                  `<option value="${sub.id}">${escHtml(sub.code)} · ${escHtml(sub.name)}${
                    sub.teacher_name ? ` (Current: ${escHtml(sub.teacher_name)})` : ""
                  }</option>`
              )
              .join("");
          if (advChk) advChk.checked = !subSel.value;
        }
        syncAppointSubjects();
        secSel.onchange = syncAppointSubjects;
        const appSubEl = document.getElementById("appoint-subject");
        if (appSubEl) {
          appSubEl.onchange = () => {
            const advChk = document.getElementById("appoint-advisor-check");
            if (advChk) advChk.checked = !appSubEl.value;
          };
        }

        const teacherOptions = (ov.teachers || [])
          .map(
            (t) =>
              `<option value="${t.id}">${escHtml(t.usn)} · ${escHtml(t.full_name)}</option>`
          )
          .join("");
        document.getElementById("appoint-teacher").innerHTML = teacherOptions;
        document.getElementById("adm-c-teacher").innerHTML =
          `<option value="">— Assign later —</option>` + teacherOptions;
        const subTeacherSel = document.getElementById("adm-sub-teacher");
        if (subTeacherSel) {
          subTeacherSel.innerHTML = `<option value="">— Assign later —</option>` + teacherOptions;
        }

        // Populate student & subject modal class dropdowns
        const stuClsSel = document.getElementById("adm-s-class");
        const classOpts = classesCache
          .map((c) => `<option value="${c.id}">${escHtml(c.name)}</option>`)
          .join("");
        stuClsSel.innerHTML = classOpts;
        populateStudentClassSections();
        const subClsSel = document.getElementById("adm-sub-class");
        if (subClsSel) {
          subClsSel.innerHTML = classOpts;
          populateSubjectClassSections();
        }

        // Render Subjects Table
        const subBody = document.getElementById("admin-subjects-body");
        if (subBody) {
          subBody.innerHTML = (ov.subjects || [])
            .map((sub) => {
              const rowOpts = (ov.teachers || [])
                .map(
                  (t) =>
                    `<option value="${t.id}" ${Number(t.id) === Number(sub.teacher_id) ? "selected" : ""}>${escHtml(
                      t.usn
                    )} · ${escHtml(t.full_name)}</option>`
                )
                .join("");
              return `
                <tr>
                  <td class="font-mono" style="font-weight:700;">${escHtml(sub.code)}</td>
                  <td><strong>${escHtml(sub.name)}</strong></td>
                  <td>${escHtml(sub.class_name)} · ${sub.section_name ? `Sec ${escHtml(sub.section_name)}` : "All Sections"}</td>
                  <td>${
                    sub.teacher_name
                      ? `<strong>${escHtml(sub.teacher_name)}</strong> <span class="font-mono" style="font-size:0.74rem;color:var(--ink-muted);">(${escHtml(
                          sub.teacher_usn
                        )})</span>`
                      : '<span style="color:var(--late);">Unassigned</span>'
                  }</td>
                  <td>
                    <div style="display:flex;gap:6px;align-items:center;">
                      <select class="select" data-row-sub="${sub.id}" style="min-width:170px;padding:6px 8px;font-size:0.8rem;">
                        ${rowOpts}
                      </select>
                      <button type="button" class="btn btn-sm btn-primary" data-appoint-sub="${sub.id}">Appoint</button>
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("");

          subBody.querySelectorAll("[data-appoint-sub]").forEach((btn) => {
            btn.addEventListener("click", async () => {
              const subId = Number(btn.dataset.appointSub);
              const tSel = subBody.querySelector(`select[data-row-sub="${subId}"]`);
              if (!tSel || !tSel.value) return;
              try {
                const res = await apiJson("/api/admin/appoint-subject", {
                  method: "POST",
                  body: JSON.stringify({ subject_id: subId, teacher_id: Number(tSel.value) }),
                });
                showToast(res.message);
                await loadAdminData();
              } catch (err) {
                showToast(err.message);
              }
            });
          });
        }

        // Render Sections & Appointments Table
        const secBody = document.getElementById("admin-sections-body");
        secBody.innerHTML = (ov.sections || [])
          .map((s) => {
            const rowTeacherOpts = (ov.teachers || [])
              .map(
                (t) =>
                  `<option value="${t.id}" ${Number(t.id) === Number(s.teacher_id) ? "selected" : ""}>${escHtml(
                    t.usn
                  )} · ${escHtml(t.full_name)}</option>`
              )
              .join("");
            const rowSubOpts =
              '<option value="">Class Advisor</option>' +
              (s.subjects || [])
                .map((sub) => `<option value="${sub.id}">${escHtml(sub.code)} · ${escHtml(sub.name)}</option>`)
                .join("");
            const subjectBadges = (s.subjects || [])
              .map(
                (sub) =>
                  `<div style="font-size:0.74rem;margin-top:3px;"><span class="badge badge-excused font-mono">${escHtml(
                    sub.code
                  )}</span> ${escHtml(sub.teacher_name || "Unassigned")}</div>`
              )
              .join("");
            return `
              <tr>
                <td><strong>${escHtml(s.class_name)}</strong></td>
                <td><span class="badge badge-excused">Section ${escHtml(s.section_name)}</span></td>
                <td class="font-mono">${escHtml(s.student_count)}</td>
                <td>
                  <div>
                    <span style="font-size:0.72rem;color:var(--ink-soft);">Advisor:</span>
                    ${
                      s.teacher_name
                        ? `<strong>${escHtml(s.teacher_name)}</strong> <span class="font-mono" style="font-size:0.72rem;color:var(--ink-muted);">(${escHtml(
                            s.teacher_usn
                          )})</span>`
                        : '<span style="color:var(--late);">Unassigned</span>'
                    }
                  </div>
                  ${subjectBadges}
                </td>
                <td>
                  <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                    <select class="select" data-row-sec-sub="${s.section_id}" style="min-width:140px;padding:6px 8px;font-size:0.78rem;">
                      ${rowSubOpts}
                    </select>
                    <select class="select" data-row-sec="${s.section_id}" style="min-width:155px;padding:6px 8px;font-size:0.78rem;">
                      ${rowTeacherOpts}
                    </select>
                    <button type="button" class="btn btn-sm btn-primary" data-appoint-sec="${s.section_id}">Appoint</button>
                  </div>
                </td>
              </tr>
            `;
          })
          .join("");

        secBody.querySelectorAll("[data-appoint-sec]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const secId = Number(btn.dataset.appointSec);
            const tSel = secBody.querySelector(`select[data-row-sec="${secId}"]`);
            const sSel = secBody.querySelector(`select[data-row-sec-sub="${secId}"]`);
            if (!tSel || !tSel.value) return;
            const subId = sSel && sSel.value ? Number(sSel.value) : null;
            try {
              const res = await apiJson("/api/admin/appoint", {
                method: "POST",
                body: JSON.stringify({
                  section_id: secId,
                  teacher_id: Number(tSel.value),
                  subject_id: subId,
                  set_as_advisor: !subId,
                }),
              });
              showToast(res.message);
              await loadAdminData();
            } catch (err) {
              showToast(err.message);
            }
          });
        });

        // Render Teachers Directory
        const tBody = document.getElementById("admin-teachers-body");
        tBody.innerHTML = (ov.teachers || [])
          .map(
            (t) => `
            <tr>
              <td class="font-mono" style="font-weight:700;">${escHtml(t.usn)}</td>
              <td><strong>${escHtml(t.full_name)}</strong></td>
              <td>${escHtml(t.subject || "General")}</td>
              <td style="color:var(--ink-muted);">${escHtml(t.email || "—")}</td>
              <td>${
                t.assigned_sections && t.assigned_sections.length
                  ? t.assigned_sections
                      .map((a) => `<span class="badge badge-present" style="margin:2px;">${escHtml(a)}</span>`)
                      .join(" ")
                  : '<span style="color:var(--ink-soft);">Not appointed yet</span>'
              }</td>
            </tr>
          `
          )
          .join("");

        renderStudentsTable();
      } catch (err) {
        showToast(err.message);
      }
    }

    document.getElementById("form-quick-appoint").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const subVal = document.getElementById("appoint-subject").value;
        const advChk = document.getElementById("appoint-advisor-check");
        const res = await apiJson("/api/admin/appoint", {
          method: "POST",
          body: JSON.stringify({
            section_id: Number(document.getElementById("appoint-section").value),
            subject_id: subVal ? Number(subVal) : null,
            teacher_id: Number(document.getElementById("appoint-teacher").value),
            set_as_advisor: advChk ? advChk.checked : !subVal,
          }),
        });
        showToast(res.message);
        await loadAdminData();
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById("adm-s-class").addEventListener("change", populateStudentClassSections);
    const admSubCls = document.getElementById("adm-sub-class");
    if (admSubCls) admSubCls.addEventListener("change", populateSubjectClassSections);
    document.getElementById("admin-student-search").addEventListener("input", renderStudentsTable);

    ["btn-admin-open-teacher", "btn-admin-open-teacher-2"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("click", () => document.getElementById("modal-admin-teacher").classList.add("open"));
    });
    ["btn-admin-open-class", "btn-admin-open-class-2"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("click", () => document.getElementById("modal-admin-class").classList.add("open"));
    });
    ["btn-admin-open-subject", "btn-admin-open-subject-2"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("click", () => document.getElementById("modal-admin-subject").classList.add("open"));
    });
    ["btn-admin-open-student", "btn-admin-open-student-2"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("click", () => document.getElementById("modal-admin-student").classList.add("open"));
    });

    const formAdminSub = document.getElementById("form-admin-subject");
    if (formAdminSub) {
      formAdminSub.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          const secVal = document.getElementById("adm-sub-sec").value;
          const tVal = document.getElementById("adm-sub-teacher").value;
          const res = await apiJson("/api/admin/subjects", {
            method: "POST",
            body: JSON.stringify({
              code: document.getElementById("adm-sub-code").value.trim().toUpperCase(),
              name: document.getElementById("adm-sub-name").value.trim(),
              class_id: Number(document.getElementById("adm-sub-class").value),
              section_id: secVal ? Number(secVal) : null,
              teacher_id: tVal ? Number(tVal) : null,
            }),
          });
          document.getElementById("modal-admin-subject").classList.remove("open");
          e.target.reset();
          showToast(res.message);
          await loadAdminData();
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    document.getElementById("form-admin-teacher").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiJson("/api/admin/teachers", {
          method: "POST",
          body: JSON.stringify({
            usn: document.getElementById("adm-t-usn").value.trim().toUpperCase(),
            full_name: document.getElementById("adm-t-name").value.trim(),
            subject: document.getElementById("adm-t-subject").value.trim(),
            email: document.getElementById("adm-t-email").value.trim(),
            password: document.getElementById("adm-t-pw").value,
          }),
        });
        document.getElementById("modal-admin-teacher").classList.remove("open");
        e.target.reset();
        document.getElementById("adm-t-pw").value = "teacher123";
        showToast(res.message);
        await loadAdminData();
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById("form-admin-class").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const tVal = document.getElementById("adm-c-teacher").value;
        const res = await apiJson("/api/admin/classes", {
          method: "POST",
          body: JSON.stringify({
            class_name: document.getElementById("adm-c-name").value.trim(),
            section_name: document.getElementById("adm-c-sec").value.trim(),
            teacher_id: tVal ? Number(tVal) : null,
          }),
        });
        document.getElementById("modal-admin-class").classList.remove("open");
        e.target.reset();
        showToast(res.message);
        await loadAdminData();
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById("form-admin-student").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiJson("/api/admin/students", {
          method: "POST",
          body: JSON.stringify({
            usn: document.getElementById("adm-s-usn").value.trim().toUpperCase(),
            full_name: document.getElementById("adm-s-name").value.trim(),
            email: document.getElementById("adm-s-email").value.trim(),
            class_id: Number(document.getElementById("adm-s-class").value),
            section_id: Number(document.getElementById("adm-s-section").value),
            password: document.getElementById("adm-s-pw").value,
          }),
        });
        document.getElementById("modal-admin-student").classList.remove("open");
        e.target.reset();
        document.getElementById("adm-s-pw").value = "student123";
        showToast(res.message);
        await loadAdminData();
      } catch (err) {
        showToast(err.message);
      }
    });

    loadAdminData();
    initChatbot(() => loadAdminData());
  }

  document.addEventListener("DOMContentLoaded", () => {
    initThemeAndStorageModals();
    if (window.ATTENDIQ_PAGE === "login") initLoginPage();
    if (window.ATTENDIQ_PAGE === "admin") initAdminPage();
    if (window.ATTENDIQ_PAGE === "teacher") initTeacherPage();
    if (window.ATTENDIQ_PAGE === "student") initStudentPage();
  });
})();
