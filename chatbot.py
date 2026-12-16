import json
import math
import os
import re
import sqlite3
from datetime import date, timedelta
from typing import Any

from db import is_postgres

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:  # pragma: no cover
    genai = None
    genai_types = None


VALID_STATUSES = ("present", "absent", "late", "excused")


def _extract_date(text: str) -> str:
    lower = text.lower()
    if "yesterday" in lower:
        return (date.today() - timedelta(days=1)).isoformat()
    if "today" in lower:
        return date.today().isoformat()
    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if m:
        return m.group(1)
    return date.today().isoformat()


def _has_explicit_date(text: str) -> bool:
    lower = text.lower()
    return (
        "today" in lower
        or "yesterday" in lower
        or bool(re.search(r"\b\d{4}-\d{2}-\d{2}\b", text))
    )


def _extract_status(text: str) -> str | None:
    lower = text.lower()
    for s in VALID_STATUSES:
        if re.search(rf"\b{s}\b", lower):
            return s
    return None


def _extract_threshold(text: str, default: float = 75.0) -> float:
    m = re.search(r"\b(\d{1,3})\s*%", text)
    if m:
        val = float(m.group(1))
        if 1 <= val <= 100:
            return val
    return default


def _resolve_class_section(
    conn: sqlite3.Connection, text: str
) -> tuple[sqlite3.Row | None, sqlite3.Row | None]:
    classes = conn.execute("SELECT id, name FROM classes ORDER BY id").fetchall()
    lower = text.lower()

    matched_class = None
    for c in sorted(classes, key=lambda x: len(x["name"]), reverse=True):
        if c["name"].lower() in lower:
            matched_class = c
            break

    if not matched_class:
        for c in classes:
            nums = re.findall(r"\d+", c["name"])
            if nums:
                num = nums[0]
                if re.search(rf"\b{re.escape(num)}\s*(?:section\s*)?([a-z])\b", lower):
                    matched_class = c
                    break

    matched_section = None
    if matched_class:
        sections = conn.execute(
            "SELECT id, name, class_id, teacher_id FROM sections WHERE class_id = ? ORDER BY name",
            (matched_class["id"],),
        ).fetchall()
        sec_m = re.search(r"\bsection\s+([a-z0-9]+)\b", lower)
        if sec_m:
            target = sec_m.group(1).lower()
            for s in sections:
                if s["name"].lower() == target:
                    matched_section = s
                    break
        if not matched_section:
            cname_esc = re.escape(matched_class["name"].lower())
            m2 = re.search(rf"{cname_esc}\s*[-:]?\s*([a-z])\b", lower)
            if not m2:
                nums = re.findall(r"\d+", matched_class["name"])
                if nums:
                    m2 = re.search(rf"\b{re.escape(nums[0])}\s*[-:]?\s*([a-z])\b", lower)
            if m2:
                target = m2.group(1).lower()
                for s in sections:
                    if s["name"].lower() == target:
                        matched_section = s
                        break

    return matched_class, matched_section


def _find_student(conn: sqlite3.Connection, text: str) -> sqlite3.Row | None:
    students = conn.execute(
        """
        SELECT u.id, u.usn, u.full_name, u.email, u.class_id, u.section_id,
               c.name AS class_name, s.name AS section_name
        FROM users u
        LEFT JOIN classes c ON c.id = u.class_id
        LEFT JOIN sections s ON s.id = u.section_id
        WHERE u.role = 'student'
        """
    ).fetchall()

    lower = text.lower()
    for stu in students:
        if stu["usn"] and re.search(rf"\b{re.escape(stu['usn'].lower())}\b", lower):
            return stu

    for stu in students:
        if stu["full_name"].lower() in lower:
            return stu

    matches = []
    for stu in students:
        parts = [p.lower() for p in stu["full_name"].split() if len(p) >= 3]
        if any(re.search(rf"\b{re.escape(p)}\b", lower) for p in parts):
            matches.append(stu)

    if len(matches) == 1:
        return matches[0]
    return None


def _find_teacher(conn: sqlite3.Connection, text: str) -> sqlite3.Row | None:
    teachers = conn.execute(
        "SELECT id, usn, full_name, subject FROM users WHERE role = 'teacher'"
    ).fetchall()
    lower = text.lower()
    for t in teachers:
        if t["usn"] and re.search(rf"\b{re.escape(t['usn'].lower())}\b", lower):
            return t
    for t in teachers:
        if t["full_name"].lower() in lower:
            return t
    matches = []
    for t in teachers:
        parts = [
            p.lower()
            for p in t["full_name"].split()
            if len(p) >= 3 and p.lower() not in ("prof.", "prof", "mr.", "mrs.", "ms.", "dr.")
        ]
        if any(re.search(rf"\b{re.escape(p)}\b", lower) for p in parts):
            matches.append(t)
    return matches[0] if len(matches) == 1 else None


def _find_subject(
    conn: sqlite3.Connection, text: str, class_id: int | None = None
) -> sqlite3.Row | None:
    query = """
        SELECT sub.id, sub.code, sub.name, sub.class_id, sub.section_id, sub.teacher_id,
               c.name AS class_name, u.full_name AS teacher_name
        FROM subjects sub
        JOIN classes c ON c.id = sub.class_id
        LEFT JOIN users u ON u.id = sub.teacher_id
    """
    params: list[Any] = []
    if class_id:
        query += " WHERE sub.class_id = ?"
        params.append(class_id)
    subjects = conn.execute(query, params).fetchall()
    lower = text.lower()
    for s in subjects:
        if re.search(rf"\b{re.escape(s['code'].lower())}\b", lower):
            return s
    for s in subjects:
        if s["name"].lower() in lower:
            return s
    return None


def _compute_student_stats(conn: sqlite3.Connection, student_id: int) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT date, status, remarks
        FROM attendance
        WHERE student_id = ?
        ORDER BY date DESC
        """,
        (student_id,),
    ).fetchall()

    total = len(rows)
    counts = {"present": 0, "absent": 0, "late": 0, "excused": 0}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1

    attended = counts["present"] + counts["late"] + counts["excused"]
    pct = round((attended / total) * 100, 1) if total > 0 else 0.0

    streak = 0
    for r in rows:
        if r["status"] in ("present", "late"):
            streak += 1
        else:
            break

    return {
        "total": total,
        "attended": attended,
        "counts": counts,
        "percentage": pct,
        "streak": streak,
        "rows": rows,
    }


def _teacher_suggestions() -> list[str]:
    return [
        "Show attendance for CSE Sem 3 Section A today",
        "Who is absent today?",
        "Show pending leave requests",
        "List students below 75%",
        "Compare all sections",
    ]


def _student_suggestions() -> list[str]:
    return [
        "What is my attendance percentage?",
        "How many classes can I miss?",
        "Show my recent attendance",
        "Check my leave requests",
        "Who is my class teacher?",
    ]


def _admin_suggestions() -> list[str]:
    return [
        "List all teachers",
        "List all classes and sections",
        "Appoint FAC002 to CSE Sem 3 Section A",
        "Compare all sections",
        "List students below 75%",
    ]


def _portal_only_fallback(role: str) -> dict[str, Any]:
    if role == "admin":
        suggestions = _admin_suggestions()
        scope = (
            "appointing teachers to classes/sections, listing faculty & students, "
            "comparing section attendance, auditing <75% students, and database storage"
        )
    elif role == "teacher":
        suggestions = _teacher_suggestions()
        scope = (
            "marking student or section attendance, checking who is absent/late/present, "
            "reviewing leave requests, checking <75% watchlists, and section reports"
        )
    else:
        suggestions = _student_suggestions()
        scope = (
            "checking your attendance %, 75% eligibility & what-if projections, "
            "viewing absences/history, applying for leave, and checking your class advisor"
        )

    return {
        "reply": (
            "I'm **AttendIQ Copilot**, and I can only answer questions related to the **Attendance Portal** "
            f"({scope}).\n\nPlease ask a question related to the attendance portal or pick one of the suggestions below!"
        ),
        "suggestions": suggestions,
        "cards": [],
        "refresh_attendance": False,
    }


def _build_role_context(conn: sqlite3.Connection, user: sqlite3.Row) -> dict[str, Any]:
    role = user["role"]
    today_str = date.today().isoformat()

    if role == "student":
        stats = _compute_student_stats(conn, user["id"])
        sec_info = conn.execute(
            """
            SELECT c.name AS class_name, s.name AS section_name, t.full_name AS advisor_name
            FROM users u
            LEFT JOIN classes c ON c.id = u.class_id
            LEFT JOIN sections s ON s.id = u.section_id
            LEFT JOIN users t ON t.id = s.teacher_id
            WHERE u.id = ?
            """,
            (user["id"],),
        ).fetchone()
        subs = conn.execute(
            """
            SELECT sub.id, sub.code, sub.name, u.full_name AS teacher_name
            FROM subjects sub
            LEFT JOIN users u ON u.id = sub.teacher_id
            WHERE sub.class_id = ? AND (sub.section_id IS NULL OR sub.section_id = ?)
            ORDER BY sub.code
            """,
            (user["class_id"], user["section_id"]),
        ).fetchall()
        sub_stats = []
        for s in subs:
            rows = conn.execute(
                "SELECT status FROM attendance WHERE student_id = ? AND subject_id = ?",
                (user["id"], s["id"]),
            ).fetchall()
            tot = len(rows)
            att = sum(1 for r in rows if r["status"] in ("present", "late", "excused"))
            sub_stats.append(
                {
                    "code": s["code"],
                    "name": s["name"],
                    "teacher": s["teacher_name"] or "TBA",
                    "attended": att,
                    "total": tot,
                    "percentage": round((att / tot) * 100, 1) if tot else 0.0,
                }
            )
        leaves = conn.execute(
            "SELECT id, date, request_type, reason, status FROM leave_requests WHERE student_id = ? ORDER BY id DESC LIMIT 5",
            (user["id"],),
        ).fetchall()
        return {
            "today": today_str,
            "role": "student",
            "usn": user["usn"],
            "full_name": user["full_name"],
            "class_name": sec_info["class_name"] if sec_info else None,
            "section_name": sec_info["section_name"] if sec_info else None,
            "class_advisor": sec_info["advisor_name"] if sec_info else None,
            "overall_percentage": stats["percentage"],
            "attended": stats["attended"],
            "total_records": stats["total"],
            "counts": stats["counts"],
            "streak_days": stats["streak"],
            "subjects": sub_stats,
            "recent_leaves": [dict(l) for l in leaves],
        }

    # Teacher or Admin context
    sections = conn.execute(
        """
        SELECT c.name AS class_name, s.name AS section_name, u.full_name AS advisor_name, u.usn AS advisor_usn
        FROM sections s
        JOIN classes c ON c.id = s.class_id
        LEFT JOIN users u ON u.id = s.teacher_id
        ORDER BY c.id, s.name
        """
    ).fetchall()
    subjects = conn.execute(
        """
        SELECT sub.code, sub.name, c.name AS class_name, u.full_name AS teacher_name, u.usn AS teacher_usn
        FROM subjects sub
        JOIN classes c ON c.id = sub.class_id
        LEFT JOIN users u ON u.id = sub.teacher_id
        ORDER BY c.id, sub.code
        """
    ).fetchall()
    students = conn.execute(
        """
        SELECT u.id, u.usn, u.full_name, c.name AS class_name, s.name AS section_name
        FROM users u
        LEFT JOIN classes c ON c.id = u.class_id
        LEFT JOIN sections s ON s.id = u.section_id
        WHERE u.role = 'student'
        ORDER BY u.usn
        """
    ).fetchall()
    watchlist = []
    for st in students:
        st_stats = _compute_student_stats(conn, st["id"])
        if st_stats["total"] > 0 and st_stats["percentage"] < 75.0:
            watchlist.append(
                {
                    "usn": st["usn"],
                    "name": st["full_name"],
                    "class": f"{st['class_name']} {st['section_name']}",
                    "percentage": st_stats["percentage"],
                }
            )
    pending_leaves = conn.execute(
        """
        SELECT lr.id, u.usn, u.full_name, lr.date, lr.request_type, lr.reason
        FROM leave_requests lr JOIN users u ON u.id = lr.student_id
        WHERE lr.status = 'pending'
        ORDER BY lr.id DESC LIMIT 10
        """
    ).fetchall()
    ctx: dict[str, Any] = {
        "today": today_str,
        "role": role,
        "usn": user["usn"],
        "full_name": user["full_name"],
        "total_students": len(students),
        "sections": [dict(s) for s in sections],
        "subjects": [dict(sub) for sub in subjects],
        "below_75_watchlist": watchlist,
        "pending_leave_requests": [dict(l) for l in pending_leaves],
    }
    if role == "admin":
        teachers = conn.execute(
            "SELECT usn, full_name, subject FROM users WHERE role = 'teacher' ORDER BY usn"
        ).fetchall()
        ctx["teachers"] = [dict(t) for t in teachers]
    return ctx


def _ask_gemini_or_fallback(
    conn: sqlite3.Connection, user: sqlite3.Row, text: str, role_override: str | None = None
) -> dict[str, Any]:
    role = role_override or user["role"]
    suggestions = (
        _admin_suggestions()
        if role == "admin"
        else (_teacher_suggestions() if role == "teacher" else _student_suggestions())
    )
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    enabled = os.environ.get("GEMINI_ENABLED", "true").strip().lower() != "false"
    model_name = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

    if not api_key or not enabled or genai is None or genai_types is None:
        return _portal_only_fallback(role)

    try:
        ctx = _build_role_context(conn, user)
        system_instruction = (
            "You are AttendIQ Copilot, the specialized assistant for the AttendIQ Student Attendance Portal.\n"
            "STRICT RULES:\n"
            "1. Only answer questions related to the AttendIQ Attendance Portal (attendance %, classes, sections, "
            "subjects, USNs, 75% eligibility, leave/correction requests, faculty appointments, and attendance.db storage).\n"
            "2. Use ONLY the verified facts in PORTAL_CONTEXT JSON below. Never invent USNs, names, dates, or percentages.\n"
            "3. If the user asks ANY question unrelated to the Attendance Portal (e.g. weather, jokes, general coding, sports, "
            "politics, recipes, general trivia), politely refuse and explicitly ask them to ask a question related to the "
            "Attendance Portal (include the exact phrase 'Attendance Portal').\n"
            "4. Keep responses concise (2-5 sentences or clean bullet points).\n\n"
            f"PORTAL_CONTEXT:\n{json.dumps(ctx, ensure_ascii=False)}"
        )
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model=model_name,
            contents=text,
            config=genai_types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.2,
                max_output_tokens=360,
            ),
        )
        reply_text = (resp.text or "").strip()
        if not reply_text:
            return _portal_only_fallback(role)
        return {
            "reply": reply_text,
            "suggestions": suggestions,
            "cards": [],
            "refresh_attendance": False,
        }
    except Exception:
        return _portal_only_fallback(role)


def _storage_response(conn: sqlite3.Connection, role: str) -> dict[str, Any]:
    pg = is_postgres()
    att_count = conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0]
    usr_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    cls_count = conn.execute("SELECT COUNT(*) FROM classes").fetchone()[0]
    sec_count = conn.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
    suggestions = (
        _admin_suggestions()
        if role == "admin"
        else (_teacher_suggestions() if role == "teacher" else _student_suggestions())
    )
    loc_desc = (
        "Managed PostgreSQL (`DATABASE_URL`)"
        if pg
        else "the SQLite database file `attendance.db`"
    )
    return {
        "reply": (
            "All portal data (USN accounts, classes, sections, subjects, appointments, attendance logs, "
            f"leave requests, and chat history) is stored in {loc_desc}."
        ),
        "cards": [
            {
                "title": "Database Storage",
                "metrics": [
                    {"label": "Users", "value": str(usr_count)},
                    {"label": "Classes / Sections", "value": f"{cls_count} / {sec_count}"},
                    {"label": "Attendance Rows", "value": str(att_count)},
                    {"label": "Engine", "value": "PostgreSQL" if pg else "SQLite 3"},
                ],
            }
        ],
        "suggestions": suggestions,
        "refresh_attendance": False,
    }


def handle_chat_message(
    conn: sqlite3.Connection, user: sqlite3.Row, raw_message: str
) -> dict[str, Any]:
    text = raw_message.strip()
    lower = text.lower()

    if any(w in lower for w in ("thanks", "thank you", "thx")):
        suggestions = (
            _admin_suggestions()
            if user["role"] == "admin"
            else (_teacher_suggestions() if user["role"] == "teacher" else _student_suggestions())
        )
        return {
            "reply": "You're welcome! Let me know anytime you need help with the Attendance Portal.",
            "suggestions": suggestions,
            "cards": [],
            "refresh_attendance": False,
        }

    if any(p in lower for p in ("where is data", "where is the data", "where is database", "database stored", "storage info", "attendance.db")):
        return _storage_response(conn, user["role"])

    if user["role"] == "admin":
        return _handle_admin_chat(conn, user, text, lower)
    if user["role"] == "teacher":
        return _handle_teacher_chat(conn, user, text, lower)
    return _handle_student_chat(conn, user, text, lower)


def _handle_admin_chat(
    conn: sqlite3.Connection, admin: sqlite3.Row, text: str, lower: str
) -> dict[str, Any]:
    if re.match(r"^(hi|hello|hey|help|commands|\?)\b", lower) or "what can you do" in lower:
        return {
            "reply": (
                f"Welcome {admin['full_name']} (`{admin['usn']}`)! As Administrator, you can appoint teachers "
                "to any Class & Section, list all faculty or students, compare sections, and audit low-attendance students."
            ),
            "suggestions": _admin_suggestions(),
            "cards": [],
            "refresh_attendance": False,
        }

    # Check who is appointed/teaches a Class & Section
    if any(w in lower for w in ("who teaches", "who is appointed", "advisor of", "teacher of", "class teacher of")):
        cls, sec = _resolve_class_section(conn, text)
        if cls and sec:
            row = conn.execute(
                """
                SELECT u.usn, u.full_name, u.subject
                FROM sections s LEFT JOIN users u ON u.id = s.teacher_id
                WHERE s.id = ?
                """,
                (sec["id"],),
            ).fetchone()
            if row and row["full_name"]:
                return {
                    "reply": f"**{row['full_name']}** (`{row['usn']}`, {row['subject']}) is currently appointed as advisor for **{cls['name']} · Section {sec['name']}**.",
                    "suggestions": _admin_suggestions(),
                    "cards": [],
                    "refresh_attendance": False,
                }
            return {
                "reply": f"No teacher is currently appointed to **{cls['name']} · Section {sec['name']}**.",
                "suggestions": [f"Appoint FAC001 to {cls['name']} Section {sec['name']}"],
                "cards": [],
                "refresh_attendance": False,
            }

    # List all subjects
    if any(w in lower for w in ("subject", "subjects", "course", "courses")) and any(
        w in lower for w in ("list", "all", "show", "what", "which")
    ):
        rows = conn.execute(
            """
            SELECT sub.code, sub.name, c.name AS class_name, u.full_name AS teacher_name
            FROM subjects sub
            JOIN classes c ON c.id = sub.class_id
            LEFT JOIN users u ON u.id = sub.teacher_id
            ORDER BY c.id, sub.code
            """
        ).fetchall()
        items = [
            f"{r['code']} · {r['name']} ({r['class_name']}, {r['teacher_name'] or 'Unassigned'})"
            for r in rows
        ]
        return {
            "reply": f"Configured subjects ({len(rows)}):\n" + "\n".join(f"- {it}" for it in items),
            "cards": [{"title": "Subjects & Appointed Faculty", "items": items}],
            "suggestions": _admin_suggestions(),
            "refresh_attendance": False,
        }

    # Appoint / Assign teacher to Subject OR Class & Section
    if re.search(r"\b(appoint|assign|allocate)\b", lower) and not lower.startswith(("who ", "which ")):
        teacher = _find_teacher(conn, text)
        sub = _find_subject(conn, text)
        if sub and teacher:
            conn.execute("UPDATE subjects SET teacher_id = ? WHERE id = ?", (teacher["id"], sub["id"]))
            conn.commit()
            return {
                "reply": f"Appointed **{teacher['full_name']}** (`{teacher['usn']}`) to teach **{sub['code']} · {sub['name']}** ({sub['class_name']}).",
                "cards": [
                    {
                        "title": "Subject Appointment Saved",
                        "metrics": [
                            {"label": "Subject", "value": f"{sub['code']} · {sub['name']}"},
                            {"label": "Teacher", "value": f"{teacher['full_name']} ({teacher['usn']})"},
                        ],
                    }
                ],
                "suggestions": ["List all subjects", "List all teachers"],
                "refresh_attendance": True,
            }
        cls, sec = _resolve_class_section(conn, text)
        if not teacher:
            return {
                "reply": "Please specify which teacher to appoint (e.g. `FAC001` or `Prof. Ananya Sharma`).",
                "suggestions": _admin_suggestions(),
                "cards": [],
                "refresh_attendance": False,
            }
        if not cls or not sec:
            return {
                "reply": "Please specify both the Class and Section (e.g. `Appoint FAC002 to CSE Sem 3 Section A`).",
                "suggestions": _admin_suggestions(),
                "cards": [],
                "refresh_attendance": False,
            }
        conn.execute("UPDATE sections SET teacher_id = ? WHERE id = ?", (teacher["id"], sec["id"]))
        conn.execute(
            """
            INSERT INTO teacher_assignments (teacher_id, class_id, section_id, subject)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(teacher_id, class_id, section_id) DO UPDATE SET subject = excluded.subject
            """,
            (teacher["id"], cls["id"], sec["id"], teacher["subject"] or "Class Advisor"),
        )
        conn.commit()
        return {
            "reply": (
                f"Appointed **{teacher['full_name']}** (`{teacher['usn']}`) as Class Advisor for "
                f"**{cls['name']} · Section {sec['name']}**."
            ),
            "cards": [
                {
                    "title": "Faculty Appointment Saved",
                    "metrics": [
                        {"label": "Teacher", "value": f"{teacher['full_name']} ({teacher['usn']})"},
                        {"label": "Class & Section", "value": f"{cls['name']} · {sec['name']}"},
                    ],
                }
            ],
            "suggestions": ["List all classes and sections", "List all teachers"],
            "refresh_attendance": True,
        }

    # List teachers
    if any(w in lower for w in ("teacher", "teachers", "faculty")) and any(
        w in lower for w in ("list", "all", "show", "how many", "count")
    ):
        t_rows = conn.execute(
            "SELECT id, usn, full_name, subject FROM users WHERE role = 'teacher' ORDER BY usn"
        ).fetchall()
        sec_rows = conn.execute(
            "SELECT s.teacher_id, c.name AS class_name, s.name AS section_name FROM sections s JOIN classes c ON c.id = s.class_id ORDER BY c.id, s.name"
        ).fetchall()
        sec_map: dict[int, list[str]] = {}
        for sr in sec_rows:
            if sr["teacher_id"]:
                sec_map.setdefault(sr["teacher_id"], []).append(f"{sr['class_name']} {sr['section_name']}")
        items = [
            f"{r['usn']} · {r['full_name']} ({r['subject'] or 'Faculty'}) — Advisor: {', '.join(sec_map.get(r['id'], [])) or 'None'}"
            for r in t_rows
        ]
        return {
            "reply": f"Registered faculty ({len(t_rows)}):\n" + "\n".join(f"- {it}" for it in items),
            "cards": [{"title": "Faculty Directory", "items": items}],
            "suggestions": _admin_suggestions(),
            "refresh_attendance": False,
        }

    res = _handle_teacher_chat(conn, admin, text, lower, caller_role="admin")
    return res


def _handle_teacher_chat(
    conn: sqlite3.Connection,
    teacher: sqlite3.Row,
    text: str,
    lower: str,
    caller_role: str = "teacher",
) -> dict[str, Any]:
    default_sugg = _admin_suggestions() if caller_role == "admin" else _teacher_suggestions()

    # 1. Help / greeting
    if re.match(r"^(hi|hello|hey|help|commands|\?)\b", lower) or "what can you do" in lower:
        return {
            "reply": (
                f"Hello {teacher['full_name']} (`{teacher['usn']}`)! I can mark attendance by USN or name, "
                "bulk-mark a Class & Section, review leave/correction requests, compare sections, and flag students below 75%."
            ),
            "suggestions": default_sugg,
            "cards": [],
            "refresh_attendance": False,
        }

    # 2. Approve / Reject leave request via chat
    m_rev = re.search(r"\b(approve|reject)\b.*?(?:#|request\s*)?(\d+)\b", lower)
    if m_rev:
        action = m_rev.group(1)
        req_id = int(m_rev.group(2))
        req_row = conn.execute(
            """
            SELECT lr.*, u.full_name, u.usn
            FROM leave_requests lr
            JOIN users u ON u.id = lr.student_id
            WHERE lr.id = ?
            """,
            (req_id,),
        ).fetchone()
        if not req_row:
            return {
                "reply": f"Leave request `#{req_id}` was not found.",
                "suggestions": ["Show pending leave requests"],
                "cards": [],
                "refresh_attendance": False,
            }
        new_status = "approved" if action == "approve" else "rejected"
        conn.execute(
            "UPDATE leave_requests SET status = ?, reviewed_by = ?, review_note = ? WHERE id = ?",
            (new_status, teacher["id"], f"{new_status.title()} via Copilot", req_id),
        )
        if new_status == "approved":
            att_status = "present" if req_row["request_type"] == "correction" else "excused"
            conn.execute(
                """
                INSERT INTO attendance (student_id, class_id, section_id, subject_id, date, status, marked_by, remarks)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(student_id, date, COALESCE(subject_id, 0)) DO UPDATE SET
                    status = excluded.status,
                    marked_by = excluded.marked_by,
                    remarks = excluded.remarks,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    req_row["student_id"],
                    req_row["class_id"],
                    req_row["section_id"],
                    req_row["subject_id"],
                    req_row["date"],
                    att_status,
                    teacher["id"],
                    f"Leave/Correction #{req_id} approved: {req_row['reason']}",
                ),
            )
        conn.commit()
        return {
            "reply": f"Request **#{req_id}** for **{req_row['full_name']}** (`{req_row['usn']}`) on `{req_row['date']}` has been **{new_status.upper()}**.",
            "suggestions": ["Show pending leave requests", "Who is absent today?"],
            "cards": [],
            "refresh_attendance": new_status == "approved",
        }

    # 3. Pending leave requests list
    if "leave" in lower and any(w in lower for w in ("pending", "request", "requests", "show", "list", "inbox", "check")):
        rows = conn.execute(
            """
            SELECT lr.id, lr.date, lr.request_type, lr.reason, u.full_name, u.usn,
                   c.name AS class_name, s.name AS section_name
            FROM leave_requests lr
            JOIN users u ON u.id = lr.student_id
            JOIN classes c ON c.id = lr.class_id
            JOIN sections s ON s.id = lr.section_id
            WHERE lr.status = 'pending'
            ORDER BY lr.created_at DESC
            """
        ).fetchall()
        if not rows:
            return {
                "reply": "All caught up! There are zero pending leave or correction requests.",
                "suggestions": default_sugg,
                "cards": [],
                "refresh_attendance": False,
            }
        items = [
            f"#{r['id']} · {r['full_name']} ({r['usn']}, {r['class_name']} {r['section_name']}) · {r['request_type'].title()} on {r['date']}: {r['reason']}"
            for r in rows
        ]
        return {
            "reply": f"You have **{len(rows)}** pending request(s):\n" + "\n".join(f"- {it}" for it in items),
            "cards": [{"title": "Pending Leave & Correction Requests", "items": items}],
            "suggestions": [f"Approve leave #{rows[0]['id']}", f"Reject leave #{rows[0]['id']}"],
            "refresh_attendance": False,
        }

    # 4. Compare all sections
    if any(w in lower for w in ("compare", "benchmark", "highest", "lowest")) and any(
        w in lower for w in ("section", "sections", "class", "classes")
    ):
        sec_rows = conn.execute(
            """
            SELECT s.id, c.name AS class_name, s.name AS section_name
            FROM sections s JOIN classes c ON c.id = s.class_id
            ORDER BY c.id, s.name
            """
        ).fetchall()
        items = []
        for s in sec_rows:
            stus = conn.execute(
                "SELECT id FROM users WHERE role='student' AND section_id=?", (s["id"],)
            ).fetchall()
            pcts = [_compute_student_stats(conn, st["id"])["percentage"] for st in stus]
            avg = round(sum(pcts) / len(pcts), 1) if pcts else 0.0
            items.append(f"{s['class_name']} · Section {s['section_name']}: {avg}% avg ({len(stus)} students)")
        return {
            "reply": "Here is the cumulative attendance comparison across all classes and sections:\n" + "\n".join(f"- {i}" for i in items),
            "cards": [{"title": "Section-Wise Attendance Benchmark", "items": items}],
            "suggestions": default_sugg,
            "refresh_attendance": False,
        }

    # 5. Bulk mark class & section attendance
    is_bulk = any(w in lower for w in ("all", "everyone", "everybody", "whole class", "entire"))
    if any(w in lower for w in ("mark", "set", "update")) and is_bulk:
        status = _extract_status(text)
        cls, sec = _resolve_class_section(conn, text)
        target_date = _extract_date(text)
        if not status:
            return {
                "reply": "Please specify the status (present, absent, late, or excused).",
                "suggestions": ["Mark all in CSE Sem 3 Section A present today"],
                "cards": [],
                "refresh_attendance": False,
            }
        if not cls or not sec:
            return {
                "reply": "Please specify both a Class and Section, e.g. 'Mark all in CSE Sem 3 Section A present today'.",
                "suggestions": default_sugg,
                "cards": [],
                "refresh_attendance": False,
            }

        students = conn.execute(
            "SELECT id, full_name FROM users WHERE role='student' AND class_id=? AND section_id=?",
            (cls["id"], sec["id"]),
        ).fetchall()
        if not students:
            return {
                "reply": f"No students are enrolled in {cls['name']} Section {sec['name']} yet.",
                "suggestions": default_sugg,
                "cards": [],
                "refresh_attendance": False,
            }

        sub = _find_subject(conn, text, cls["id"])
        sub_id = sub["id"] if sub else None
        for stu in students:
            conn.execute(
                """
                INSERT INTO attendance (student_id, class_id, section_id, subject_id, date, status, marked_by, remarks)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(student_id, date, COALESCE(subject_id, 0)) DO UPDATE SET
                    status = excluded.status,
                    marked_by = excluded.marked_by,
                    remarks = excluded.remarks,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (stu["id"], cls["id"], sec["id"], sub_id, target_date, status, teacher["id"], "Marked via Attendance Copilot"),
            )
        conn.commit()
        return {
            "reply": (
                f"Done! Marked all {len(students)} students in {cls['name']} Section {sec['name']} "
                f"as **{status.upper()}** for `{target_date}`."
            ),
            "cards": [
                {
                    "title": f"Bulk Update · {cls['name']} - Section {sec['name']}",
                    "metrics": [
                        {"label": "Date", "value": target_date},
                        {"label": "Status", "value": status.title()},
                        {"label": "Students Updated", "value": str(len(students))},
                    ],
                }
            ],
            "suggestions": [
                f"Show attendance for {cls['name']} Section {sec['name']} on {target_date}",
                "Who is absent today?",
            ],
            "refresh_attendance": True,
        }

    # 6. Mark single student attendance
    if any(w in lower for w in ("mark", "set", "update")):
        status = _extract_status(text)
        stu = _find_student(conn, text)
        target_date = _extract_date(text)

        if not stu:
            return {
                "reply": "I couldn't identify which student you meant. Use their USN (e.g. `1MS24CS001`) or full name.",
                "suggestions": default_sugg,
                "cards": [],
                "refresh_attendance": False,
            }
        if not status:
            return {
                "reply": f"What status should I mark for {stu['full_name']} (`{stu['usn']}`)? Choose present, absent, late, or excused.",
                "suggestions": [
                    f"Mark {stu['usn']} present today",
                    f"Mark {stu['usn']} absent today",
                ],
                "cards": [],
                "refresh_attendance": False,
            }

        sub = _find_subject(conn, text, stu["class_id"])
        sub_id = sub["id"] if sub else None
        conn.execute(
            """
            INSERT INTO attendance (student_id, class_id, section_id, subject_id, date, status, marked_by, remarks)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(student_id, date, COALESCE(subject_id, 0)) DO UPDATE SET
                status = excluded.status,
                marked_by = excluded.marked_by,
                remarks = excluded.remarks,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                stu["id"],
                stu["class_id"],
                stu["section_id"],
                sub_id,
                target_date,
                status,
                teacher["id"],
                "Marked via Attendance Copilot",
            ),
        )
        conn.commit()
        stats = _compute_student_stats(conn, stu["id"])
        sub_note = f" in **{sub['code']}**" if sub else ""
        return {
            "reply": (
                f"Updated **{stu['full_name']}** (`{stu['usn']}`, {stu['class_name']} - {stu['section_name']}) "
                f"to **{status.upper()}**{sub_note} on `{target_date}`."
            ),
            "cards": [
                {
                    "title": f"{stu['full_name']} · {stu['usn']}",
                    "metrics": [
                        {"label": "Class / Section", "value": f"{stu['class_name']} · {stu['section_name']}"},
                        {"label": "Date", "value": target_date},
                        {"label": "Marked", "value": status.title()},
                        {"label": "Overall %", "value": f"{stats['percentage']}%"},
                    ],
                }
            ],
            "suggestions": [
                f"Check {stu['usn']}",
                f"Show attendance for {stu['class_name']} Section {stu['section_name']} today",
            ],
            "refresh_attendance": True,
        }

    # 7. Low attendance / at-risk students
    if any(w in lower for w in ("below", "low", "short", "risk", "defaulter", "defaulters", "warning")):
        threshold = _extract_threshold(text, 75.0)
        cls, sec = _resolve_class_section(conn, text)
        query = """
            SELECT u.id, u.full_name, u.usn, c.name AS class_name, s.name AS section_name
            FROM users u
            JOIN classes c ON c.id = u.class_id
            JOIN sections s ON s.id = u.section_id
            WHERE u.role = 'student'
        """
        params: list[Any] = []
        if cls:
            query += " AND u.class_id = ?"
            params.append(cls["id"])
        if sec:
            query += " AND u.section_id = ?"
            params.append(sec["id"])
        query += " ORDER BY c.id, s.name, u.usn"

        students = conn.execute(query, params).fetchall()
        at_risk = []
        for stu in students:
            st = _compute_student_stats(conn, stu["id"])
            if st["total"] > 0 and st["percentage"] < threshold:
                at_risk.append((stu, st))

        scope = "all classes"
        if cls and sec:
            scope = f"{cls['name']} Section {sec['name']}"
        elif cls:
            scope = cls["name"]

        if not at_risk:
            return {
                "reply": f"Great news — no students in {scope} are currently below {threshold:.0f}% attendance.",
                "suggestions": default_sugg,
                "cards": [],
                "refresh_attendance": False,
            }

        lines = [
            f"- **{stu['full_name']}** (`{stu['usn']}`, {stu['class_name']} {stu['section_name']}): "
            f"**{st['percentage']}%** ({st['attended']}/{st['total']} days)"
            for stu, st in at_risk
        ]
        return {
            "reply": f"Found **{len(at_risk)}** student(s) below {threshold:.0f}% in {scope}:\n" + "\n".join(lines),
            "cards": [
                {
                    "title": f"At-Risk Watchlist (<{threshold:.0f}%)",
                    "items": [
                        f"{stu['usn']} · {stu['full_name']} ({stu['class_name']}-{stu['section_name']}) · {st['percentage']}%"
                        for stu, st in at_risk
                    ],
                }
            ],
            "suggestions": ["Who is absent today?", "Compare all sections"],
            "refresh_attendance": False,
        }

    # 8. Who is absent / late / present / excused on a date
    if any(w in lower for w in ("absent", "absentees", "late", "missing", "who is present", "present today", "excused")):
        target_date = _extract_date(text)
        cls, sec = _resolve_class_section(conn, text)
        if "late" in lower and "absent" not in lower:
            target_status = "late"
        elif "excused" in lower:
            target_status = "excused"
        elif "present" in lower and "absent" not in lower:
            target_status = "present"
        else:
            target_status = "absent"

        query = """
            SELECT u.full_name, u.usn, c.name AS class_name, s.name AS section_name, a.remarks
            FROM attendance a
            JOIN users u ON u.id = a.student_id
            JOIN classes c ON c.id = a.class_id
            JOIN sections s ON s.id = a.section_id
            WHERE a.date = ? AND a.status = ?
        """
        params = [target_date, target_status]
        if cls:
            query += " AND a.class_id = ?"
            params.append(cls["id"])
        if sec:
            query += " AND a.section_id = ?"
            params.append(sec["id"])
        query += " ORDER BY c.id, s.name, u.usn"

        rows = conn.execute(query, params).fetchall()
        scope = (
            f"{cls['name']} Section {sec['name']}"
            if cls and sec
            else (cls["name"] if cls else "all classes & sections")
        )

        if not rows:
            return {
                "reply": f"No students are marked **{target_status}** in {scope} on `{target_date}`.",
                "suggestions": default_sugg,
                "cards": [],
                "refresh_attendance": False,
            }

        lines = [
            f"- **{r['full_name']}** (`{r['usn']}`, {r['class_name']} {r['section_name']})"
            + (f" — _{r['remarks']}_" if r["remarks"] else "")
            for r in rows
        ]
        return {
            "reply": f"**{len(rows)}** student(s) marked **{target_status}** on `{target_date}` ({scope}):\n" + "\n".join(lines),
            "cards": [
                {
                    "title": f"{target_status.title()} Students · {target_date}",
                    "items": [f"{r['usn']} · {r['full_name']} ({r['class_name']}-{r['section_name']})" for r in rows],
                }
            ],
            "suggestions": [
                f"Mark {rows[0]['usn']} present on {target_date}",
                "List students below 75%",
            ],
            "refresh_attendance": False,
        }

    # 9. List students or student count
    if "student" in lower and any(w in lower for w in ("list", "all", "show", "how many", "count", "total")):
        cls, sec = _resolve_class_section(conn, text)
        query = """
            SELECT u.usn, u.full_name, c.name AS class_name, s.name AS section_name
            FROM users u
            LEFT JOIN classes c ON c.id = u.class_id
            LEFT JOIN sections s ON s.id = u.section_id
            WHERE u.role = 'student'
        """
        params = []
        if cls:
            query += " AND u.class_id = ?"
            params.append(cls["id"])
        if sec:
            query += " AND u.section_id = ?"
            params.append(sec["id"])
        query += " ORDER BY c.id, s.name, u.usn"
        rows = conn.execute(query, params).fetchall()
        items = [f"{r['usn']} · {r['full_name']} ({r['class_name']} {r['section_name']})" for r in rows]
        return {
            "reply": f"There are **{len(rows)}** enrolled student(s)" + (f" in {cls['name']}" if cls else "") + ".",
            "cards": [{"title": "Enrolled Students", "items": items[:12]}],
            "suggestions": default_sugg,
            "refresh_attendance": False,
        }

    # 10. List classes and sections
    if any(w in lower for w in ("list", "show", "all", "which", "what", "how many")) and any(
        w in lower for w in ("class", "classes", "section", "sections")
    ) and not _resolve_class_section(conn, text)[0]:
        rows = conn.execute(
            """
            SELECT c.name AS class_name, s.name AS section_name, u.full_name AS teacher_name,
                   (SELECT COUNT(*) FROM users st WHERE st.role='student' AND st.section_id = s.id) AS student_count
            FROM sections s
            JOIN classes c ON c.id = s.class_id
            LEFT JOIN users u ON u.id = s.teacher_id
            ORDER BY c.id, s.name
            """
        ).fetchall()
        items = [
            f"{r['class_name']} · Section {r['section_name']} ({r['student_count']} students, {r['teacher_name'] or 'Unassigned'})"
            for r in rows
        ]
        return {
            "reply": f"Here are all **{len(rows)}** active class sections:\n" + "\n".join(f"- {it}" for it in items),
            "cards": [{"title": "Classes & Sections", "items": items}],
            "suggestions": default_sugg,
            "refresh_attendance": False,
        }

    # 11. Specific student lookup
    stu = _find_student(conn, text)
    if stu:
        st = _compute_student_stats(conn, stu["id"])
        latest = st["rows"][0] if st["rows"] else None
        latest_txt = f"{latest['status'].title()} on `{latest['date']}`" if latest else "No records yet"
        return {
            "reply": (
                f"**{stu['full_name']}** (`{stu['usn']}`) — {stu['class_name']} Section {stu['section_name']}\n"
                f"Overall Attendance: **{st['percentage']}%** ({st['attended']}/{st['total']} days). "
                f"Latest: {latest_txt}."
            ),
            "cards": [
                {
                    "title": f"{stu['full_name']} · {stu['usn']}",
                    "metrics": [
                        {"label": "Overall", "value": f"{st['percentage']}%"},
                        {"label": "Present", "value": str(st["counts"]["present"])},
                        {"label": "Absent", "value": str(st["counts"]["absent"])},
                        {"label": "Late / Excused", "value": f"{st['counts']['late']} / {st['counts']['excused']}"},
                    ],
                }
            ],
            "suggestions": [
                f"Mark {stu['usn']} present today",
                f"Mark {stu['usn']} absent today",
            ],
            "refresh_attendance": False,
        }

    # 12. Class & Section summary report
    cls, sec = _resolve_class_section(conn, text)
    if cls:
        target_date = _extract_date(text)
        if not sec:
            sec_rows = conn.execute(
                "SELECT id, name FROM sections WHERE class_id = ? ORDER BY name", (cls["id"],)
            ).fetchall()
            items = []
            for s in sec_rows:
                total_st = conn.execute(
                    "SELECT COUNT(*) FROM users WHERE role='student' AND section_id=?", (s["id"],)
                ).fetchone()[0]
                pres = conn.execute(
                    "SELECT COUNT(*) FROM attendance WHERE section_id=? AND date=? AND status IN ('present','late','excused')",
                    (s["id"], target_date),
                ).fetchone()[0]
                items.append(f"Section {s['name']}: {pres}/{total_st} attended on {target_date}")
            return {
                "reply": f"**{cls['name']}** overview for `{target_date}`:\n" + "\n".join(f"- {it}" for it in items),
                "cards": [{"title": f"{cls['name']} · {target_date}", "items": items}],
                "suggestions": [
                    f"Show attendance for {cls['name']} Section {sec_rows[0]['name']} today"
                    if sec_rows
                    else "Who is absent today?"
                ],
                "refresh_attendance": False,
            }

        total_students = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role='student' AND class_id=? AND section_id=?",
            (cls["id"], sec["id"]),
        ).fetchone()[0]
        day_rows = conn.execute(
            """
            SELECT a.status, u.full_name, u.usn
            FROM attendance a
            JOIN users u ON u.id = a.student_id
            WHERE a.class_id = ? AND a.section_id = ? AND a.date = ?
            ORDER BY u.usn
            """,
            (cls["id"], sec["id"], target_date),
        ).fetchall()

        counts = {"present": 0, "absent": 0, "late": 0, "excused": 0}
        absentees = []
        for r in day_rows:
            counts[r["status"]] += 1
            if r["status"] == "absent":
                absentees.append(f"{r['full_name']} ({r['usn']})")

        marked = len(day_rows)
        attended = counts["present"] + counts["late"] + counts["excused"]
        pct = round((attended / marked) * 100, 1) if marked > 0 else 0.0
        absent_note = f" Absentees: {', '.join(absentees)}." if absentees else " Zero absentees!"

        return {
            "reply": (
                f"**{cls['name']} Section {sec['name']}** on `{target_date}`: "
                f"**{attended}/{total_students}** attended ({pct}% of marked).{absent_note}"
            ),
            "cards": [
                {
                    "title": f"{cls['name']} · Section {sec['name']} ({target_date})",
                    "metrics": [
                        {"label": "Present", "value": str(counts["present"])},
                        {"label": "Absent", "value": str(counts["absent"])},
                        {"label": "Late", "value": str(counts["late"])},
                        {"label": "Excused", "value": str(counts["excused"])},
                    ],
                }
            ],
            "suggestions": [
                f"Mark all in {cls['name']} Section {sec['name']} present today",
                f"List students below 75% in {cls['name']} Section {sec['name']}",
            ],
            "refresh_attendance": False,
        }

    # 13. Gemini reasoning or strict portal-only guardrail
    return _ask_gemini_or_fallback(conn, teacher, text, role_override=caller_role)


def _handle_student_chat(
    conn: sqlite3.Connection, student: sqlite3.Row, text: str, lower: str
) -> dict[str, Any]:
    # 1. Role guard: cannot mark/edit attendance
    if re.search(r"\b(mark|set|change|update|edit)\b", lower) and not any(
        w in lower for w in ("leave", "correction")
    ):
        return {
            "reply": (
                "Attendance records can only be modified by faculty. If an entry is wrong, "
                "you can submit a **leave/correction request** from your portal or type `'Apply leave for today reason ...'`."
            ),
            "suggestions": _student_suggestions(),
            "cards": [],
            "refresh_attendance": False,
        }

    # 2. Privacy guard: prevent asking about another student
    mentioned_stu = _find_student(conn, text)
    if mentioned_stu and mentioned_stu["id"] != student["id"]:
        return {
            "reply": (
                f"For student privacy, I can only share **your own** attendance records (`{student['usn']}`), "
                "not another student's individual attendance."
            ),
            "suggestions": _student_suggestions(),
            "cards": [],
            "refresh_attendance": False,
        }

    # 3. Help / greeting
    if re.match(r"^(hi|hello|hey|help|commands|\?)\b", lower) or "what can you do" in lower:
        return {
            "reply": (
                f"Hi {student['full_name']} (`{student['usn']}`)! Ask me about your attendance %, "
                "75% eligibility buffer, what-if projections, recent attendance log, leave requests, or your class advisor."
            ),
            "suggestions": _student_suggestions(),
            "cards": [],
            "refresh_attendance": False,
        }

    stats = _compute_student_stats(conn, student["id"])

    # 4. Submit leave or correction request via chat
    if any(
        p in lower
        for p in ("apply leave", "apply for leave", "request leave", "submit leave", "request correction", "apply correction")
    ):
        target_date = _extract_date(text)
        req_type = "correction" if "correction" in lower else "leave"
        reason_m = re.search(r"(?:reason|for|because)\s*[:\-]?\s*(.+)$", text, re.IGNORECASE)
        reason = reason_m.group(1).strip() if reason_m else f"Submitted {req_type} via Student Copilot"
        if len(reason) > 160:
            reason = reason[:160]
        cur = conn.execute(
            """
            INSERT INTO leave_requests (student_id, class_id, section_id, date, request_type, reason, status)
            VALUES (?, ?, ?, ?, ?, ?, 'pending')
            """,
            (student["id"], student["class_id"], student["section_id"], target_date, req_type, reason),
        )
        conn.commit()
        return {
            "reply": f"Submitted {req_type} request **#{cur.lastrowid}** for `{target_date}` (Reason: _{reason}_). Status: **Pending** faculty review.",
            "suggestions": ["Check my leave requests", "What is my attendance percentage?"],
            "cards": [],
            "refresh_attendance": True,
        }

    # 5. Check student's leave requests
    if "leave" in lower and not any(w in lower for w in ("miss", "bunk", "skip", "can i")):
        rows = conn.execute(
            "SELECT id, date, request_type, reason, status FROM leave_requests WHERE student_id = ? ORDER BY id DESC LIMIT 6",
            (student["id"],),
        ).fetchall()
        if not rows:
            return {
                "reply": "You haven't submitted any leave or correction requests yet.",
                "suggestions": ["Apply leave for today reason medical", "What is my attendance percentage?"],
                "cards": [],
                "refresh_attendance": False,
            }
        items = [f"#{r['id']} · {r['date']} ({r['request_type']}) · {r['status'].upper()} — {r['reason']}" for r in rows]
        return {
            "reply": "Your recent leave & correction requests:\n" + "\n".join(f"- {it}" for it in items),
            "cards": [{"title": "My Leave Requests", "items": items}],
            "suggestions": _student_suggestions(),
            "refresh_attendance": False,
        }

    cls_sec = conn.execute(
        """
        SELECT c.name AS class_name, s.name AS section_name, t.full_name AS teacher_name, t.email AS teacher_email
        FROM users u
        LEFT JOIN classes c ON c.id = u.class_id
        LEFT JOIN sections s ON s.id = u.section_id
        LEFT JOIN users t ON t.id = s.teacher_id
        WHERE u.id = ?
        """,
        (student["id"],),
    ).fetchone()

    # 6. Subject-specific or Subject-wise attendance for student
    mentioned_sub = _find_subject(conn, text, student["class_id"])
    if mentioned_sub:
        s_rows = conn.execute(
            "SELECT status FROM attendance WHERE student_id = ? AND subject_id = ?",
            (student["id"], mentioned_sub["id"]),
        ).fetchall()
        s_total = len(s_rows)
        s_att = sum(1 for r in s_rows if r["status"] in ("present", "late", "excused"))
        s_pct = round((s_att / s_total) * 100, 1) if s_total > 0 else 0.0
        return {
            "reply": (
                f"In **{mentioned_sub['code']} · {mentioned_sub['name']}** "
                f"(Faculty: {mentioned_sub['teacher_name'] or 'TBA'}), your attendance is "
                f"**{s_pct}%** ({s_att}/{s_total} classes)."
            ),
            "cards": [
                {
                    "title": f"{mentioned_sub['code']} · {mentioned_sub['name']}",
                    "metrics": [
                        {"label": "Attendance %", "value": f"{s_pct}%"},
                        {"label": "Attended / Total", "value": f"{s_att} / {s_total}"},
                    ],
                }
            ],
            "suggestions": ["Show my subject-wise attendance", "What is my attendance percentage?"],
            "refresh_attendance": False,
        }

    if any(w in lower for w in ("subject", "subjects", "subject-wise", "subject wise", "courses")):
        subs = conn.execute(
            """
            SELECT sub.id, sub.code, sub.name, u.full_name AS teacher_name
            FROM subjects sub
            LEFT JOIN users u ON u.id = sub.teacher_id
            WHERE sub.class_id = ? AND (sub.section_id IS NULL OR sub.section_id = ?)
            ORDER BY sub.code
            """,
            (student["class_id"], student["section_id"]),
        ).fetchall()
        if not subs:
            return {
                "reply": "No subjects are currently assigned to your class.",
                "suggestions": _student_suggestions(),
                "cards": [],
                "refresh_attendance": False,
            }
        items = []
        for s in subs:
            s_rows = conn.execute(
                "SELECT status FROM attendance WHERE student_id = ? AND subject_id = ?",
                (student["id"], s["id"]),
            ).fetchall()
            s_tot = len(s_rows)
            s_att = sum(1 for r in s_rows if r["status"] in ("present", "late", "excused"))
            s_pct = round((s_att / s_tot) * 100, 1) if s_tot > 0 else 0.0
            items.append(f"{s['code']} · {s['name']}: {s_pct}% ({s_att}/{s_tot}) — {s['teacher_name'] or 'TBA'}")
        return {
            "reply": "Here is your **subject-wise attendance** breakdown:\n" + "\n".join(f"- {it}" for it in items),
            "cards": [{"title": "Subject-Wise Attendance", "items": items}],
            "suggestions": _student_suggestions(),
            "refresh_attendance": False,
        }

    # 6b. Rank & section average
    if any(w in lower for w in ("rank", "standing", "section average", "class average", "peers")):
        peers = conn.execute(
            "SELECT id FROM users WHERE role='student' AND class_id=? AND section_id=?",
            (student["class_id"], student["section_id"]),
        ).fetchall()
        peer_pcts = sorted(
            [_compute_student_stats(conn, p["id"])["percentage"] for p in peers],
            reverse=True,
        )
        section_avg = round(sum(peer_pcts) / len(peer_pcts), 1) if peer_pcts else 0.0
        rank = (peer_pcts.index(stats["percentage"]) + 1) if stats["percentage"] in peer_pcts else 1
        cname = cls_sec["class_name"] if cls_sec and cls_sec["class_name"] else "—"
        sname = cls_sec["section_name"] if cls_sec and cls_sec["section_name"] else "—"
        return {
            "reply": (
                f"In **{cname} · Section {sname}**, your attendance is **{stats['percentage']}%**, "
                f"ranking **#{rank} of {len(peers)}** students (Section Average: **{section_avg}%**)."
            ),
            "suggestions": _student_suggestions(),
            "cards": [],
            "refresh_attendance": False,
        }

    # 7. Class teacher / class & section / USN profile info
    if any(w in lower for w in ("teacher", "advisor", "faculty", "section", "class detail", "my class", "my usn", "profile")):
        cname = cls_sec["class_name"] if cls_sec and cls_sec["class_name"] else "Unassigned"
        sname = cls_sec["section_name"] if cls_sec and cls_sec["section_name"] else "Unassigned"
        tname = cls_sec["teacher_name"] if cls_sec and cls_sec["teacher_name"] else "Not assigned"
        temail = cls_sec["teacher_email"] if cls_sec and cls_sec["teacher_email"] else "—"
        return {
            "reply": (
                f"You are enrolled in **{cname} · Section {sname}** (USN: `{student['usn']}`). "
                f"Your class advisor is **{tname}** ({temail})."
            ),
            "cards": [
                {
                    "title": "Class & Section Profile",
                    "metrics": [
                        {"label": "USN", "value": student["usn"]},
                        {"label": "Class", "value": cname},
                        {"label": "Section", "value": sname},
                        {"label": "Class Advisor", "value": tname},
                    ],
                }
            ],
            "suggestions": _student_suggestions(),
            "refresh_attendance": False,
        }

    # 8. What-if simulator in chat
    what_m = re.search(
        r"(?:what\s+if|if|suppose)\s+(?:i\s+)?.*?\b(miss|skip|bunk|attend)\s+(\d+)\b",
        lower,
    )
    if what_m:
        verb = what_m.group(1)
        n = int(what_m.group(2))
        total = stats["total"] + n
        attended = stats["attended"] + (n if verb == "attend" else 0)
        new_pct = round((attended / total) * 100, 1) if total > 0 else 0.0
        return {
            "reply": (
                f"If you **{verb} {n}** upcoming day(s), your attendance would move from "
                f"**{stats['percentage']}%** to **{new_pct}%** ({attended}/{total})."
            ),
            "suggestions": ["How many classes can I miss?", "What is my attendance percentage?"],
            "cards": [],
            "refresh_attendance": False,
        }

    # 9. 75% target / bunk / leave allowance calculator
    if any(w in lower for w in ("miss", "bunk", "skip", "reach", "need", "eligible", "eligibility", "75", "target", "safe", "take leave", "take a leave", "exam")):
        total = stats["total"]
        attended = stats["attended"]
        pct = stats["percentage"]
        if total == 0:
            return {
                "reply": "You don't have any recorded attendance days yet.",
                "suggestions": _student_suggestions(),
                "cards": [],
                "refresh_attendance": False,
            }

        if pct >= 75.0:
            can_miss = max(0, math.floor((attended / 0.75) - total))
            msg = (
                f"You are at **{pct}%** ({attended}/{total}), meeting the 75% criteria. "
                f"You can safely miss up to **{can_miss}** upcoming day(s) and stay >= 75%."
            )
            metric_label = "Safe Buffer"
            metric_val = f"{can_miss} day(s)"
        else:
            needed = max(1, math.ceil((0.75 * total - attended) / 0.25))
            msg = (
                f"You are currently at **{pct}%** ({attended}/{total}), below 75%. "
                f"You need to attend **{needed}** consecutive day(s) without missing to reach 75%."
            )
            metric_label = "Needed for 75%"
            metric_val = f"{needed} day(s)"

        return {
            "reply": msg,
            "cards": [
                {
                    "title": "75% Eligibility Planner",
                    "metrics": [
                        {"label": "Current %", "value": f"{pct}%"},
                        {"label": "Attended / Total", "value": f"{attended} / {total}"},
                        {"label": metric_label, "value": metric_val},
                    ],
                }
            ],
            "suggestions": ["Show my absences", "What if I attend 5 classes?"],
            "refresh_attendance": False,
        }

    # 10. Specific date check
    if _has_explicit_date(text) or "was i" in lower:
        target_date = _extract_date(text)
        row = conn.execute(
            "SELECT status, remarks FROM attendance WHERE student_id = ? AND date = ?",
            (student["id"], target_date),
        ).fetchone()
        if not row:
            return {
                "reply": f"No attendance record was logged for you on `{target_date}`.",
                "suggestions": _student_suggestions(),
                "cards": [],
                "refresh_attendance": False,
            }
        remark_part = f" (Note: _{row['remarks']}_)" if row["remarks"] else ""
        return {
            "reply": f"On `{target_date}`, your attendance status was **{row['status'].upper()}**{remark_part}.",
            "suggestions": ["What is my attendance percentage?", "Show my absences"],
            "cards": [],
            "refresh_attendance": False,
        }

    # 11. Recent attendance history / log
    if any(w in lower for w in ("recent", "history", "log", "last 5", "last 7", "dates")):
        recent = stats["rows"][:7]
        if not recent:
            return {
                "reply": "No attendance records have been logged for you yet.",
                "suggestions": _student_suggestions(),
                "cards": [],
                "refresh_attendance": False,
            }
        items = [
            f"{r['date']} · {r['status'].title()}" + (f" ({r['remarks']})" if r["remarks"] else "")
            for r in recent
        ]
        return {
            "reply": f"Your last **{len(recent)}** attendance record(s):\n" + "\n".join(f"- {it}" for it in items),
            "cards": [{"title": "Recent Attendance Log", "items": items}],
            "suggestions": _student_suggestions(),
            "refresh_attendance": False,
        }

    # 12. Absences / late log
    if any(w in lower for w in ("absent", "absences", "missed", "late", "excused")):
        missed = [r for r in stats["rows"] if r["status"] in ("absent", "late", "excused")]
        if not missed:
            return {
                "reply": "Perfect record! You have zero absences or late marks on file.",
                "suggestions": _student_suggestions(),
                "cards": [],
                "refresh_attendance": False,
            }
        items = [
            f"{r['date']} · {r['status'].title()}" + (f" ({r['remarks']})" if r["remarks"] else "")
            for r in missed[:8]
        ]
        return {
            "reply": f"Here are your recorded non-present / notable days ({len(missed)} total):\n" + "\n".join(f"- {it}" for it in items),
            "cards": [{"title": "Absence & Late Log", "items": items}],
            "suggestions": ["How many classes do I need to reach 75%?", "What is my attendance percentage?"],
            "refresh_attendance": False,
        }

    # 13. Streak
    if "streak" in lower:
        return {
            "reply": f"Your current consecutive attendance streak is **{stats['streak']}** school day(s)!",
            "suggestions": _student_suggestions(),
            "cards": [],
            "refresh_attendance": False,
        }

    # 14. Overall attendance summary (direct lookups)
    is_advisory = any(w in lower for w in ("why", "how can i", "how do i", "how to", "explain", "advice", "tips", "improve", "recommend"))
    if not is_advisory and any(
        w in lower
        for w in (
            "attendance",
            "percentage",
            "percent",
            "summary",
            "stats",
            "status",
            "how am i",
            "record",
            "present",
            "total days",
            "total classes",
            "attended",
        )
    ):
        return {
            "reply": (
                f"Your overall attendance is **{stats['percentage']}%** "
                f"({stats['attended']} attended out of {stats['total']} school days). "
                f"Current streak: **{stats['streak']}** day(s)."
            ),
            "cards": [
                {
                    "title": f"{student['full_name']} · {student['usn']}",
                    "metrics": [
                        {"label": "Overall %", "value": f"{stats['percentage']}%"},
                        {"label": "Present", "value": str(stats["counts"]["present"])},
                        {"label": "Absent", "value": str(stats["counts"]["absent"])},
                        {"label": "Late / Excused", "value": f"{stats['counts']['late']} / {stats['counts']['excused']}"},
                    ],
                }
            ],
            "suggestions": ["How many classes can I miss?", "Show my recent attendance"],
            "refresh_attendance": False,
        }

    # 15. Gemini reasoning or strict portal-only guardrail
    return _ask_gemini_or_fallback(conn, student, text, role_override="student")
