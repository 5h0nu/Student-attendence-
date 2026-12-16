import csv
import io
import json
import math
import os
from datetime import date
from functools import wraps

from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from chatbot import _compute_student_stats, handle_chat_message
from db import DB_PATH, get_db, init_db, is_postgres, seed_db


def create_app(db_path: str | None = None) -> Flask:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    load_dotenv(os.path.join(base_dir, ".env"))
    app = Flask(
        __name__,
        template_folder=os.path.join(base_dir, "templates"),
        static_folder=os.path.join(base_dir, "static"),
    )
    app.config["SECRET_KEY"] = os.environ.get(
        "FLASK_SECRET_KEY", "attendiq-dev-secret-key-2026"
    )
    app.config["DB_PATH"] = db_path or DB_PATH

    init_db(app.config["DB_PATH"])
    seed_db(app.config["DB_PATH"])

    def get_conn():
        if "db" not in g:
            g.db = get_db(app.config["DB_PATH"])
        return g.db

    @app.teardown_appcontext
    def close_conn(exception=None):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    def current_user():
        uid = session.get("user_id")
        if not uid:
            return None
        return get_conn().execute(
            """
            SELECT u.*, c.name AS class_name, s.name AS section_name
            FROM users u
            LEFT JOIN classes c ON c.id = u.class_id
            LEFT JOIN sections s ON s.id = u.section_id
            WHERE u.id = ?
            """,
            (uid,),
        ).fetchone()

    def _dashboard_endpoint(role: str) -> str:
        if role == "admin":
            return "admin_dashboard"
        if role == "teacher":
            return "teacher_dashboard"
        return "student_dashboard"

    def login_required(role: str | None = None):
        def decorator(fn):
            @wraps(fn)
            def wrapper(*args, **kwargs):
                user = current_user()
                if not user:
                    if request.path.startswith("/api/"):
                        return jsonify({"error": "Authentication required"}), 401
                    return redirect(url_for("login_page"))
                if role and user["role"] != role:
                    if request.path.startswith("/api/"):
                        return jsonify({"error": f"Forbidden: {role} role required"}), 403
                    return redirect(url_for(_dashboard_endpoint(user["role"])))
                return fn(*args, **kwargs)

            return wrapper

        return decorator

    # ── Page Routes ────────────────────────────────────────────────────────────

    @app.route("/")
    def index():
        user = current_user()
        if not user:
            return redirect(url_for("login_page"))
        return redirect(url_for(_dashboard_endpoint(user["role"])))

    @app.route("/login")
    def login_page():
        user = current_user()
        if user:
            return redirect(url_for(_dashboard_endpoint(user["role"])))
        default_role = request.args.get("role", "student")
        if default_role not in ("admin", "teacher", "student"):
            default_role = "student"
        return render_template("login.html", default_role=default_role)

    @app.route("/login/admin")
    def login_admin_page():
        user = current_user()
        if user:
            return redirect(url_for(_dashboard_endpoint(user["role"])))
        return render_template("login.html", default_role="admin")

    @app.route("/login/teacher")
    def login_teacher_page():
        user = current_user()
        if user:
            return redirect(url_for(_dashboard_endpoint(user["role"])))
        return render_template("login.html", default_role="teacher")

    @app.route("/login/student")
    def login_student_page():
        user = current_user()
        if user:
            return redirect(url_for(_dashboard_endpoint(user["role"])))
        return render_template("login.html", default_role="student")

    @app.route("/logout")
    def logout_page():
        session.clear()
        return redirect(url_for("login_page"))

    @app.route("/admin")
    @login_required("admin")
    def admin_dashboard():
        user = current_user()
        return render_template(
            "admin.html",
            user=dict(user),
            today=date.today().isoformat(),
        )

    @app.route("/teacher")
    @login_required("teacher")
    def teacher_dashboard():
        user = current_user()
        return render_template(
            "teacher.html",
            user=dict(user),
            today=date.today().isoformat(),
        )

    @app.route("/student")
    @login_required("student")
    def student_dashboard():
        user = current_user()
        return render_template(
            "student.html",
            user=dict(user),
            today=date.today().isoformat(),
        )

    # ── Auth & Storage Info APIs ───────────────────────────────────────────────

    @app.route("/api/classes", methods=["GET"])
    def list_classes():
        conn = get_conn()
        classes = conn.execute("SELECT id, name FROM classes ORDER BY id").fetchall()
        result = []
        for c in classes:
            secs = conn.execute(
                """
                SELECT s.id, s.name, s.teacher_id, u.full_name AS teacher_name,
                       (SELECT COUNT(*) FROM users st WHERE st.role='student' AND st.section_id = s.id) AS student_count
                FROM sections s
                LEFT JOIN users u ON u.id = s.teacher_id
                WHERE s.class_id = ?
                ORDER BY s.name
                """,
                (c["id"],),
            ).fetchall()
            result.append(
                {
                    "id": c["id"],
                    "name": c["name"],
                    "sections": [dict(s) for s in secs],
                }
            )
        return jsonify({"classes": result})

    @app.route("/api/system/storage", methods=["GET"])
    @login_required()
    def api_storage_info():
        conn = get_conn()
        pg = is_postgres(app.config["DB_PATH"])
        db_file = os.path.abspath(app.config["DB_PATH"])
        size_kb: str | float = (
            "Managed Cloud"
            if pg
            else (round(os.path.getsize(db_file) / 1024, 2) if os.path.exists(db_file) else 0)
        )
        tables = [
            "users",
            "classes",
            "sections",
            "subjects",
            "teacher_assignments",
            "attendance",
            "leave_requests",
            "chat_messages",
        ]
        counts = {}
        for t in tables:
            counts[t] = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        return jsonify(
            {
                "engine": "PostgreSQL (Cloud / Vercel DATABASE_URL)" if pg else "SQLite 3 (Local File)",
                "db_path": "Managed PostgreSQL via DATABASE_URL" if pg else db_file,
                "size_kb": size_kb,
                "tables": counts,
            }
        )

    @app.route("/api/auth/login", methods=["POST"])
    def api_login():
        data = request.get_json(silent=True) or {}
        identifier = (data.get("usn") or data.get("email") or "").strip()
        password = data.get("password") or ""
        role = (data.get("role") or "").strip().lower()

        if not identifier or not password:
            return jsonify({"error": "USN and password are required."}), 400

        conn = get_conn()
        user = conn.execute(
            "SELECT * FROM users WHERE UPPER(usn) = UPPER(?) OR LOWER(email) = LOWER(?)",
            (identifier, identifier),
        ).fetchone()
        if not user or not check_password_hash(user["password_hash"], password):
            return jsonify({"error": "Invalid USN or password."}), 401

        if role in ("admin", "teacher", "student") and user["role"] != role:
            role_label = "Administration" if user["role"] == "admin" else user["role"].title()
            return (
                jsonify(
                    {
                        "error": f"USN {user['usn']} is registered under {role_label}. Please switch to the {role_label} Login tab."
                    }
                ),
                403,
            )

        session["user_id"] = user["id"]
        session["role"] = user["role"]
        redirect_url = url_for(_dashboard_endpoint(user["role"]))
        return jsonify(
            {
                "message": "Signed in successfully.",
                "role": user["role"],
                "usn": user["usn"],
                "redirect": redirect_url,
            }
        )

    @app.route("/api/auth/register", methods=["POST"])
    def api_register():
        data = request.get_json(silent=True) or {}
        usn = (data.get("usn") or "").strip().upper()
        full_name = (data.get("full_name") or "").strip()
        email = (data.get("email") or "").strip().lower() or None
        password = data.get("password") or ""
        role = (data.get("role") or "").strip().lower()

        if role not in ("teacher", "student"):
            return jsonify({"error": "Role must be teacher or student."}), 400
        if not usn or not full_name or len(password) < 6:
            return jsonify({"error": "USN, full name, and password (6+ chars) are required."}), 400

        conn = get_conn()
        if conn.execute("SELECT id FROM users WHERE UPPER(usn) = ?", (usn,)).fetchone():
            return jsonify({"error": f"USN {usn} is already registered."}), 409
        if email and conn.execute("SELECT id FROM users WHERE LOWER(email) = ?", (email,)).fetchone():
            return jsonify({"error": "An account with that email already exists."}), 409

        if role == "student":
            class_id = data.get("class_id")
            section_id = data.get("section_id")
            if not class_id or not section_id:
                return jsonify({"error": "Students must select a Class and Section."}), 400
            sec = conn.execute(
                "SELECT id FROM sections WHERE id = ? AND class_id = ?", (section_id, class_id)
            ).fetchone()
            if not sec:
                return jsonify({"error": "Selected section does not belong to the selected class."}), 400
            cur = conn.execute(
                """
                INSERT INTO users (usn, full_name, email, password_hash, role, class_id, section_id)
                VALUES (?, ?, ?, ?, 'student', ?, ?)
                """,
                (usn, full_name, email, generate_password_hash(password), class_id, section_id),
            )
        else:
            subject = (data.get("subject") or "General").strip()
            cur = conn.execute(
                """
                INSERT INTO users (usn, full_name, email, password_hash, role, subject)
                VALUES (?, ?, ?, ?, 'teacher', ?)
                """,
                (usn, full_name, email, generate_password_hash(password), subject),
            )

        conn.commit()
        new_id = cur.lastrowid
        session["user_id"] = new_id
        session["role"] = role
        redirect_url = url_for("teacher_dashboard" if role == "teacher" else "student_dashboard")
        return jsonify(
            {
                "message": "Account created successfully.",
                "role": role,
                "usn": usn,
                "redirect": redirect_url,
            }
        ), 201

    @app.route("/api/auth/logout", methods=["POST"])
    def api_logout():
        session.clear()
        return jsonify({"message": "Logged out", "redirect": url_for("login_page")})

    @app.route("/api/auth/me", methods=["GET"])
    @login_required()
    def api_me():
        conn = get_conn()
        raw_user = current_user()
        user = dict(raw_user)
        user.pop("password_hash", None)

        details: dict = {}
        if user["role"] == "student":
            stats = _compute_student_stats(conn, user["id"])
            adv = conn.execute(
                """
                SELECT t.full_name, t.email, t.usn
                FROM sections s LEFT JOIN users t ON t.id = s.teacher_id
                WHERE s.id = ?
                """,
                (user["section_id"],),
            ).fetchone()
            subs = conn.execute(
                """
                SELECT sub.code, sub.name, u.full_name AS teacher_name
                FROM subjects sub LEFT JOIN users u ON u.id = sub.teacher_id
                WHERE sub.class_id = ? AND (sub.section_id IS NULL OR sub.section_id = ?)
                ORDER BY sub.code
                """,
                (user["class_id"], user["section_id"]),
            ).fetchall()
            details = {
                "advisor_name": adv["full_name"] if adv else None,
                "advisor_email": adv["email"] if adv else None,
                "overall_percentage": stats["percentage"],
                "attended": stats["attended"],
                "total": stats["total"],
                "streak": stats["streak"],
                "subjects": [dict(s) for s in subs],
            }
        elif user["role"] == "teacher":
            secs = conn.execute(
                """
                SELECT c.name AS class_name, s.name AS section_name,
                       (SELECT COUNT(*) FROM users st WHERE st.role='student' AND st.section_id = s.id) AS student_count
                FROM sections s JOIN classes c ON c.id = s.class_id
                WHERE s.teacher_id = ?
                ORDER BY c.id, s.name
                """,
                (user["id"],),
            ).fetchall()
            subs = conn.execute(
                """
                SELECT sub.code, sub.name, c.name AS class_name, sec.name AS section_name
                FROM subjects sub
                JOIN classes c ON c.id = sub.class_id
                LEFT JOIN sections sec ON sec.id = sub.section_id
                WHERE sub.teacher_id = ?
                ORDER BY c.id, sub.code
                """,
                (user["id"],),
            ).fetchall()
            details = {
                "advised_sections": [dict(s) for s in secs],
                "teaching_subjects": [dict(s) for s in subs],
            }
        else:
            details = {
                "classes_count": conn.execute("SELECT COUNT(*) FROM classes").fetchone()[0],
                "sections_count": conn.execute("SELECT COUNT(*) FROM sections").fetchone()[0],
                "subjects_count": conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0],
                "teachers_count": conn.execute("SELECT COUNT(*) FROM users WHERE role='teacher'").fetchone()[0],
                "students_count": conn.execute("SELECT COUNT(*) FROM users WHERE role='student'").fetchone()[0],
            }

        return jsonify({"user": user, "details": details})

    @app.route("/api/auth/profile", methods=["POST"])
    @login_required()
    def api_update_profile():
        conn = get_conn()
        user = current_user()
        data = request.get_json(silent=True) or {}
        full_name = (data.get("full_name") or "").strip()
        email = (data.get("email") or "").strip().lower() or None
        subject = (data.get("subject") or "").strip()
        new_password = data.get("new_password") or ""

        if not full_name:
            return jsonify({"error": "Full name cannot be empty."}), 400
        if email:
            dup = conn.execute(
                "SELECT id FROM users WHERE LOWER(email) = ? AND id != ?", (email, user["id"])
            ).fetchone()
            if dup:
                return jsonify({"error": "Another account already uses that email."}), 409
        if new_password and len(new_password) < 6:
            return jsonify({"error": "New password must be at least 6 characters."}), 400

        if user["role"] in ("teacher", "admin"):
            conn.execute(
                "UPDATE users SET full_name = ?, email = ?, subject = ? WHERE id = ?",
                (full_name, email, subject or user["subject"], user["id"]),
            )
        else:
            conn.execute(
                "UPDATE users SET full_name = ?, email = ? WHERE id = ?",
                (full_name, email, user["id"]),
            )

        if new_password:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), user["id"]),
            )
        conn.commit()
        return jsonify({"message": "Profile updated successfully."})

    # ── Teacher APIs ───────────────────────────────────────────────────────────

    @app.route("/api/teacher/roster", methods=["GET"])
    @login_required("teacher")
    def api_teacher_roster():
        conn = get_conn()
        class_id = request.args.get("class_id", type=int)
        section_id = request.args.get("section_id", type=int)
        subject_id = request.args.get("subject_id", type=int)
        target_date = (request.args.get("date") or date.today().isoformat()).strip()

        if not class_id or not section_id:
            first_sec = conn.execute(
                "SELECT id, class_id FROM sections ORDER BY class_id, name LIMIT 1"
            ).fetchone()
            if not first_sec:
                return jsonify({"students": [], "subjects": [], "summary": {}, "date": target_date})
            class_id = first_sec["class_id"]
            section_id = first_sec["id"]

        sec_info = conn.execute(
            """
            SELECT s.id AS section_id, s.name AS section_name, c.id AS class_id, c.name AS class_name,
                   t.full_name AS teacher_name
            FROM sections s
            JOIN classes c ON c.id = s.class_id
            LEFT JOIN users t ON t.id = s.teacher_id
            WHERE s.id = ? AND c.id = ?
            """,
            (section_id, class_id),
        ).fetchone()

        if not sec_info:
            return jsonify({"error": "Class/Section not found."}), 404

        subj_rows = conn.execute(
            """
            SELECT sub.id, sub.code, sub.name, sub.teacher_id, u.full_name AS teacher_name
            FROM subjects sub
            LEFT JOIN users u ON u.id = sub.teacher_id
            WHERE sub.class_id = ? AND (sub.section_id IS NULL OR sub.section_id = ?)
            ORDER BY sub.code
            """,
            (class_id, section_id),
        ).fetchall()

        if subject_id is None and subj_rows:
            subject_id = subj_rows[0]["id"]

        if subject_id:
            students = conn.execute(
                """
                SELECT u.id, u.usn, u.full_name, u.email,
                       a.status AS day_status, a.remarks AS day_remarks
                FROM users u
                LEFT JOIN attendance a
                    ON a.student_id = u.id AND a.date = ? AND a.subject_id = ?
                WHERE u.role = 'student' AND u.class_id = ? AND u.section_id = ?
                ORDER BY u.usn, u.full_name
                """,
                (target_date, subject_id, class_id, section_id),
            ).fetchall()
        else:
            students = conn.execute(
                """
                SELECT u.id, u.usn, u.full_name, u.email,
                       a.status AS day_status, a.remarks AS day_remarks
                FROM users u
                LEFT JOIN attendance a
                    ON a.student_id = u.id AND a.date = ? AND a.subject_id IS NULL
                WHERE u.role = 'student' AND u.class_id = ? AND u.section_id = ?
                ORDER BY u.usn, u.full_name
                """,
                (target_date, class_id, section_id),
            ).fetchall()

        enriched = []
        counts = {"present": 0, "absent": 0, "late": 0, "excused": 0, "unmarked": 0}
        low_attendance_count = 0

        for stu in students:
            stats = _compute_student_stats(conn, stu["id"])
            if subject_id:
                sub_rows = conn.execute(
                    "SELECT status FROM attendance WHERE student_id = ? AND subject_id = ?",
                    (stu["id"], subject_id),
                ).fetchall()
                sub_total = len(sub_rows)
                sub_att = sum(1 for r in sub_rows if r["status"] in ("present", "late", "excused"))
                sub_pct = round((sub_att / sub_total) * 100, 1) if sub_total > 0 else 0.0
            else:
                sub_pct = stats["percentage"]

            status = stu["day_status"] or "unmarked"
            counts[status] = counts.get(status, 0) + 1
            if stats["total"] > 0 and stats["percentage"] < 75.0:
                low_attendance_count += 1
            enriched.append(
                {
                    "id": stu["id"],
                    "usn": stu["usn"],
                    "full_name": stu["full_name"],
                    "email": stu["email"] or "",
                    "day_status": stu["day_status"],
                    "day_remarks": stu["day_remarks"] or "",
                    "subject_percentage": sub_pct,
                    "overall_percentage": stats["percentage"],
                    "total_days": stats["total"],
                    "attended_days": stats["attended"],
                    "streak": stats["streak"],
                }
            )

        total_students = len(enriched)
        attended_today = counts["present"] + counts["late"] + counts["excused"]
        marked_today = total_students - counts["unmarked"]
        today_rate = round((attended_today / marked_today) * 100, 1) if marked_today > 0 else 0.0
        pending_leaves = conn.execute(
            "SELECT COUNT(*) FROM leave_requests WHERE status = 'pending'"
        ).fetchone()[0]

        return jsonify(
            {
                "section_info": dict(sec_info),
                "subjects": [dict(s) for s in subj_rows],
                "selected_subject_id": subject_id,
                "date": target_date,
                "students": enriched,
                "summary": {
                    "total_students": total_students,
                    "marked_today": marked_today,
                    "today_rate": today_rate,
                    "low_attendance_count": low_attendance_count,
                    "pending_leaves": pending_leaves,
                    "counts": counts,
                },
            }
        )

    @app.route("/api/teacher/analytics", methods=["GET"])
    @login_required("teacher")
    def api_teacher_analytics():
        conn = get_conn()
        class_id = request.args.get("class_id", type=int)
        section_id = request.args.get("section_id", type=int)
        subject_id = request.args.get("subject_id", type=int)

        if subject_id:
            trend_rows = conn.execute(
                """
                SELECT date,
                       COUNT(*) AS total,
                       SUM(CASE WHEN status IN ('present', 'late', 'excused') THEN 1 ELSE 0 END) AS attended
                FROM attendance
                WHERE class_id = ? AND section_id = ? AND subject_id = ?
                GROUP BY date
                ORDER BY date DESC
                LIMIT 10
                """,
                (class_id, section_id, subject_id),
            ).fetchall()
        else:
            trend_rows = conn.execute(
                """
                SELECT date,
                       COUNT(*) AS total,
                       SUM(CASE WHEN status IN ('present', 'late', 'excused') THEN 1 ELSE 0 END) AS attended
                FROM attendance
                WHERE class_id = ? AND section_id = ?
                GROUP BY date
                ORDER BY date DESC
                LIMIT 10
                """,
                (class_id, section_id),
            ).fetchall()
        trend = [
            {
                "date": r["date"],
                "rate": round((r["attended"] / r["total"]) * 100, 1) if r["total"] else 0.0,
            }
            for r in reversed(trend_rows)
        ]

        # Section-wise overall comparison
        sec_rows = conn.execute(
            """
            SELECT s.id, c.name AS class_name, s.name AS section_name
            FROM sections s JOIN classes c ON c.id = s.class_id
            ORDER BY c.id, s.name
            """
        ).fetchall()
        sections_cmp = []
        for s in sec_rows:
            stus = conn.execute(
                "SELECT id FROM users WHERE role='student' AND section_id=?", (s["id"],)
            ).fetchall()
            pcts = [_compute_student_stats(conn, st["id"])["percentage"] for st in stus]
            avg = round(sum(pcts) / len(pcts), 1) if pcts else 0.0
            sections_cmp.append(
                {
                    "label": f"{s['class_name']} · {s['section_name']}",
                    "average": avg,
                    "students": len(stus),
                }
            )

        return jsonify({"trend": trend, "sections": sections_cmp})

    @app.route("/api/teacher/students/<int:student_id>", methods=["GET"])
    @login_required("teacher")
    def api_teacher_student_detail(student_id: int):
        conn = get_conn()
        stu = conn.execute(
            """
            SELECT u.id, u.usn, u.full_name, u.email, c.name AS class_name, s.name AS section_name
            FROM users u
            LEFT JOIN classes c ON c.id = u.class_id
            LEFT JOIN sections s ON s.id = u.section_id
            WHERE u.id = ? AND u.role = 'student'
            """,
            (student_id,),
        ).fetchone()
        if not stu:
            return jsonify({"error": "Student not found"}), 404
        stats = _compute_student_stats(conn, student_id)
        history = [
            {"date": r["date"], "status": r["status"], "remarks": r["remarks"] or ""}
            for r in stats["rows"]
        ]
        return jsonify(
            {
                "student": dict(stu),
                "stats": {
                    "percentage": stats["percentage"],
                    "attended": stats["attended"],
                    "total": stats["total"],
                    "streak": stats["streak"],
                    "counts": stats["counts"],
                },
                "history": history,
            }
        )

    @app.route("/api/teacher/attendance", methods=["POST"])
    @login_required("teacher")
    def api_teacher_mark_attendance():
        conn = get_conn()
        teacher = current_user()
        data = request.get_json(silent=True) or {}
        target_date = (data.get("date") or date.today().isoformat()).strip()
        default_subject_id = data.get("subject_id") or None
        records = data.get("records") or []

        if not isinstance(records, list) or not records:
            return jsonify({"error": "Attendance records list is required."}), 400

        updated = 0
        for rec in records:
            student_id = rec.get("student_id")
            status = (rec.get("status") or "").strip().lower()
            remarks = (rec.get("remarks") or "").strip()
            subj_id = rec.get("subject_id") if rec.get("subject_id") is not None else default_subject_id
            if status not in ("present", "absent", "late", "excused"):
                return jsonify({"error": f"Invalid status '{status}'."}), 400
            stu = conn.execute(
                "SELECT id, class_id, section_id FROM users WHERE id = ? AND role = 'student'",
                (student_id,),
            ).fetchone()
            if not stu:
                return jsonify({"error": f"Student {student_id} not found."}), 404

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
                (stu["id"], stu["class_id"], stu["section_id"], subj_id, target_date, status, teacher["id"], remarks),
            )
            updated += 1

        conn.commit()
        return jsonify({"message": f"Saved {updated} attendance record(s) for {target_date}.", "updated": updated})

    @app.route("/api/teacher/leaves", methods=["GET"])
    @login_required("teacher")
    def api_teacher_leaves():
        conn = get_conn()
        rows = conn.execute(
            """
            SELECT lr.id, lr.date, lr.request_type, lr.reason, lr.status, lr.review_note, lr.created_at,
                   u.usn, u.full_name, c.name AS class_name, s.name AS section_name
            FROM leave_requests lr
            JOIN users u ON u.id = lr.student_id
            JOIN classes c ON c.id = lr.class_id
            JOIN sections s ON s.id = lr.section_id
            ORDER BY CASE WHEN lr.status = 'pending' THEN 0 ELSE 1 END, lr.id DESC
            """
        ).fetchall()
        return jsonify({"requests": [dict(r) for r in rows]})

    @app.route("/api/teacher/leaves/<int:req_id>/review", methods=["POST"])
    @login_required("teacher")
    def api_teacher_review_leave(req_id: int):
        conn = get_conn()
        teacher = current_user()
        data = request.get_json(silent=True) or {}
        decision = (data.get("decision") or "").strip().lower()
        note = (data.get("note") or "").strip()

        if decision not in ("approved", "rejected"):
            return jsonify({"error": "Decision must be 'approved' or 'rejected'."}), 400

        req_row = conn.execute("SELECT * FROM leave_requests WHERE id = ?", (req_id,)).fetchone()
        if not req_row:
            return jsonify({"error": "Leave request not found."}), 404

        conn.execute(
            "UPDATE leave_requests SET status = ?, reviewed_by = ?, review_note = ? WHERE id = ?",
            (decision, teacher["id"], note or f"{decision.title()} by {teacher['full_name']}", req_id),
        )

        if decision == "approved":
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
                    f"Approved {req_row['request_type']}: {req_row['reason']}",
                ),
            )

        conn.commit()
        return jsonify({"message": f"Request #{req_id} {decision}."})

    @app.route("/api/teacher/classes", methods=["POST"])
    @login_required("teacher")
    def api_teacher_create_class():
        conn = get_conn()
        teacher = current_user()
        data = request.get_json(silent=True) or {}
        class_name = (data.get("class_name") or "").strip()
        section_name = (data.get("section_name") or "A").strip().upper()

        if not class_name or not section_name:
            return jsonify({"error": "Class name and section name are required."}), 400

        existing_cls = conn.execute(
            "SELECT id FROM classes WHERE LOWER(name) = LOWER(?)", (class_name,)
        ).fetchone()
        if existing_cls:
            class_id = existing_cls["id"]
        else:
            cur = conn.execute("INSERT INTO classes (name) VALUES (?)", (class_name,))
            class_id = cur.lastrowid

        existing_sec = conn.execute(
            "SELECT id FROM sections WHERE class_id = ? AND UPPER(name) = UPPER(?)",
            (class_id, section_name),
        ).fetchone()
        if existing_sec:
            return jsonify({"error": f"{class_name} Section {section_name} already exists."}), 409

        sec_cur = conn.execute(
            "INSERT INTO sections (class_id, name, teacher_id) VALUES (?, ?, ?)",
            (class_id, section_name, teacher["id"]),
        )
        conn.commit()
        return (
            jsonify(
                {
                    "message": f"Created {class_name} · Section {section_name}.",
                    "class_id": class_id,
                    "section_id": sec_cur.lastrowid,
                }
            ),
            201,
        )

    @app.route("/api/teacher/students", methods=["POST"])
    @login_required("teacher")
    def api_teacher_add_student():
        conn = get_conn()
        data = request.get_json(silent=True) or {}
        usn = (data.get("usn") or "").strip().upper()
        full_name = (data.get("full_name") or "").strip()
        email = (data.get("email") or "").strip().lower() or None
        class_id = data.get("class_id")
        section_id = data.get("section_id")
        password = data.get("password") or "student123"

        if not usn or not full_name or not class_id or not section_id:
            return jsonify({"error": "USN, full name, class, and section are required."}), 400

        if conn.execute("SELECT id FROM users WHERE UPPER(usn) = ?", (usn,)).fetchone():
            return jsonify({"error": f"USN {usn} already exists."}), 409
        if email and conn.execute("SELECT id FROM users WHERE LOWER(email) = ?", (email,)).fetchone():
            return jsonify({"error": "A user with this email already exists."}), 409

        sec = conn.execute(
            "SELECT id FROM sections WHERE id = ? AND class_id = ?", (section_id, class_id)
        ).fetchone()
        if not sec:
            return jsonify({"error": "Invalid class and section combination."}), 400

        cur = conn.execute(
            """
            INSERT INTO users (usn, full_name, email, password_hash, role, class_id, section_id)
            VALUES (?, ?, ?, ?, 'student', ?, ?)
            """,
            (usn, full_name, email, generate_password_hash(password), class_id, section_id),
        )
        conn.commit()
        return jsonify({"message": f"Enrolled {full_name} ({usn}).", "student_id": cur.lastrowid}), 201

    @app.route("/api/teacher/export", methods=["GET"])
    @login_required("teacher")
    def api_teacher_export_csv():
        conn = get_conn()
        class_id = request.args.get("class_id", type=int)
        section_id = request.args.get("section_id", type=int)
        subject_id = request.args.get("subject_id", type=int)
        target_date = (request.args.get("date") or date.today().isoformat()).strip()

        if not class_id or not section_id:
            return jsonify({"error": "class_id and section_id are required."}), 400

        sec_info = conn.execute(
            """
            SELECT c.name AS class_name, s.name AS section_name
            FROM sections s JOIN classes c ON c.id = s.class_id
            WHERE s.id = ? AND c.id = ?
            """,
            (section_id, class_id),
        ).fetchone()
        if not sec_info:
            return jsonify({"error": "Class/Section not found."}), 404

        subj_label = "General"
        if subject_id:
            sub_row = conn.execute("SELECT code, name FROM subjects WHERE id = ?", (subject_id,)).fetchone()
            if sub_row:
                subj_label = f"{sub_row['code']} - {sub_row['name']}"
            students = conn.execute(
                """
                SELECT u.id, u.usn, u.full_name, u.email, a.status, a.remarks
                FROM users u
                LEFT JOIN attendance a ON a.student_id = u.id AND a.date = ? AND a.subject_id = ?
                WHERE u.role = 'student' AND u.class_id = ? AND u.section_id = ?
                ORDER BY u.usn, u.full_name
                """,
                (target_date, subject_id, class_id, section_id),
            ).fetchall()
        else:
            students = conn.execute(
                """
                SELECT u.id, u.usn, u.full_name, u.email, a.status, a.remarks
                FROM users u
                LEFT JOIN attendance a ON a.student_id = u.id AND a.date = ? AND a.subject_id IS NULL
                WHERE u.role = 'student' AND u.class_id = ? AND u.section_id = ?
                ORDER BY u.usn, u.full_name
                """,
                (target_date, class_id, section_id),
            ).fetchall()

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "USN",
                "Student Name",
                "Email",
                "Class",
                "Section",
                "Subject",
                "Date",
                "Day Status",
                "Remarks",
                "Overall Attendance %",
                "Attended Days",
                "Total Days",
            ]
        )
        for stu in students:
            st = _compute_student_stats(conn, stu["id"])
            writer.writerow(
                [
                    stu["usn"],
                    stu["full_name"],
                    stu["email"] or "",
                    sec_info["class_name"],
                    sec_info["section_name"],
                    subj_label,
                    target_date,
                    (stu["status"] or "unmarked").title(),
                    stu["remarks"] or "",
                    f"{st['percentage']}%",
                    st["attended"],
                    st["total"],
                ]
            )

        filename = f"attendance_{sec_info['class_name'].replace(' ', '_')}_{sec_info['section_name']}_{target_date}.csv"
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # ── Student APIs ───────────────────────────────────────────────────────────

    @app.route("/api/student/dashboard", methods=["GET"])
    @login_required("student")
    def api_student_dashboard():
        conn = get_conn()
        student = current_user()
        stats = _compute_student_stats(conn, student["id"])

        sec_info = conn.execute(
            """
            SELECT c.name AS class_name, s.name AS section_name,
                   t.full_name AS teacher_name, t.email AS teacher_email, t.subject AS teacher_subject
            FROM users u
            LEFT JOIN classes c ON c.id = u.class_id
            LEFT JOIN sections s ON s.id = u.section_id
            LEFT JOIN users t ON t.id = s.teacher_id
            WHERE u.id = ?
            """,
            (student["id"],),
        ).fetchone()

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

        total = stats["total"]
        attended = stats["attended"]
        pct = stats["percentage"]
        if total == 0:
            planner = {"eligible": True, "label": "No classes logged yet", "value": "—"}
        elif pct >= 75.0:
            can_miss = max(0, math.floor((attended / 0.75) - total))
            planner = {
                "eligible": True,
                "label": "Safe miss buffer (to stay >= 75%)",
                "value": f"{can_miss} day(s)",
            }
        else:
            needed = max(1, math.ceil((0.75 * total - attended) / 0.25))
            planner = {
                "eligible": False,
                "label": "Consecutive days needed for 75%",
                "value": f"{needed} day(s)",
            }

        history_rows = conn.execute(
            """
            SELECT a.date, a.status, a.remarks, a.subject_id,
                   sub.code AS subject_code, sub.name AS subject_name
            FROM attendance a
            LEFT JOIN subjects sub ON sub.id = a.subject_id
            WHERE a.student_id = ?
            ORDER BY a.date DESC, sub.code ASC
            """,
            (student["id"],),
        ).fetchall()
        history = [
            {
                "date": r["date"],
                "status": r["status"],
                "remarks": r["remarks"] or "",
                "subject_id": r["subject_id"],
                "subject_code": r["subject_code"] or "GEN",
                "subject_name": r["subject_name"] or "General",
            }
            for r in history_rows
        ]

        subj_rows = conn.execute(
            """
            SELECT sub.id, sub.code, sub.name, t.full_name AS teacher_name
            FROM subjects sub
            LEFT JOIN users t ON t.id = sub.teacher_id
            WHERE sub.class_id = ? AND (sub.section_id IS NULL OR sub.section_id = ?)
            ORDER BY sub.code
            """,
            (student["class_id"], student["section_id"]),
        ).fetchall()
        subjects_breakdown = []
        for s in subj_rows:
            s_logs = [h for h in history if h["subject_id"] == s["id"]]
            s_total = len(s_logs)
            s_att = sum(1 for h in s_logs if h["status"] in ("present", "late", "excused"))
            s_pct = round((s_att / s_total) * 100, 1) if s_total > 0 else 0.0
            subjects_breakdown.append(
                {
                    "id": s["id"],
                    "code": s["code"],
                    "name": s["name"],
                    "teacher_name": s["teacher_name"] or "TBA",
                    "attended": s_att,
                    "total": s_total,
                    "percentage": s_pct,
                }
            )

        leaves = conn.execute(
            """
            SELECT id, date, request_type, reason, status, review_note, created_at
            FROM leave_requests
            WHERE student_id = ?
            ORDER BY id DESC
            """,
            (student["id"],),
        ).fetchall()

        return jsonify(
            {
                "profile": {
                    "id": student["id"],
                    "usn": student["usn"],
                    "full_name": student["full_name"],
                    "email": student["email"] or "",
                    "class_name": sec_info["class_name"] if sec_info else None,
                    "section_name": sec_info["section_name"] if sec_info else None,
                    "teacher_name": sec_info["teacher_name"] if sec_info else None,
                    "teacher_email": sec_info["teacher_email"] if sec_info else None,
                    "teacher_subject": sec_info["teacher_subject"] if sec_info else None,
                    "section_strength": len(peers),
                    "section_average": section_avg,
                    "section_rank": rank,
                },
                "stats": {
                    "total": total,
                    "attended": attended,
                    "percentage": pct,
                    "streak": stats["streak"],
                    "counts": stats["counts"],
                    "planner": planner,
                },
                "subjects": subjects_breakdown,
                "history": history,
                "leaves": [dict(l) for l in leaves],
            }
        )

    @app.route("/api/student/leaves", methods=["POST"])
    @login_required("student")
    def api_student_submit_leave():
        conn = get_conn()
        student = current_user()
        data = request.get_json(silent=True) or {}
        target_date = (data.get("date") or date.today().isoformat()).strip()
        request_type = (data.get("request_type") or "leave").strip().lower()
        reason = (data.get("reason") or "").strip()

        if request_type not in ("leave", "correction"):
            return jsonify({"error": "Invalid request type."}), 400
        if not reason:
            return jsonify({"error": "Please provide a reason."}), 400

        cur = conn.execute(
            """
            INSERT INTO leave_requests (student_id, class_id, section_id, date, request_type, reason, status)
            VALUES (?, ?, ?, ?, ?, ?, 'pending')
            """,
            (student["id"], student["class_id"], student["section_id"], target_date, request_type, reason),
        )
        conn.commit()
        return jsonify({"message": f"Submitted {request_type} request #{cur.lastrowid}.", "id": cur.lastrowid}), 201

    # ── Administration APIs ────────────────────────────────────────────────────

    @app.route("/api/admin/overview", methods=["GET"])
    @login_required("admin")
    def api_admin_overview():
        conn = get_conn()
        teachers = conn.execute(
            """
            SELECT u.id, u.usn, u.full_name, u.email, u.subject, u.created_at
            FROM users u
            WHERE u.role = 'teacher'
            ORDER BY u.usn
            """
        ).fetchall()

        teacher_list = []
        for t in teachers:
            secs = conn.execute(
                """
                SELECT s.id, c.name AS class_name, s.name AS section_name
                FROM sections s
                JOIN classes c ON c.id = s.class_id
                WHERE s.teacher_id = ?
                ORDER BY c.id, s.name
                """,
                (t["id"],),
            ).fetchall()
            t_dict = dict(t)
            t_dict["assigned_sections"] = [f"{s['class_name']} · Sec {s['section_name']}" for s in secs]
            teacher_list.append(t_dict)

        sections = conn.execute(
            """
            SELECT s.id AS section_id, s.name AS section_name, c.id AS class_id, c.name AS class_name,
                   s.teacher_id, u.usn AS teacher_usn, u.full_name AS teacher_name,
                   (SELECT COUNT(*) FROM users st WHERE st.role='student' AND st.section_id = s.id) AS student_count
            FROM sections s
            JOIN classes c ON c.id = s.class_id
            LEFT JOIN users u ON u.id = s.teacher_id
            ORDER BY c.id, s.name
            """
        ).fetchall()

        students = conn.execute(
            """
            SELECT u.id, u.usn, u.full_name, u.email, c.name AS class_name, s.name AS section_name
            FROM users u
            LEFT JOIN classes c ON c.id = u.class_id
            LEFT JOIN sections s ON s.id = u.section_id
            WHERE u.role = 'student'
            ORDER BY c.id, s.name, u.usn
            """
        ).fetchall()
        student_list = []
        for st in students:
            stats = _compute_student_stats(conn, st["id"])
            st_dict = dict(st)
            st_dict["percentage"] = stats["percentage"]
            st_dict["attended"] = stats["attended"]
            st_dict["total"] = stats["total"]
            student_list.append(st_dict)

        subjects = conn.execute(
            """
            SELECT sub.id, sub.code, sub.name, sub.class_id, sub.section_id, sub.teacher_id,
                   c.name AS class_name, sec.name AS section_name,
                   u.usn AS teacher_usn, u.full_name AS teacher_name
            FROM subjects sub
            JOIN classes c ON c.id = sub.class_id
            LEFT JOIN sections sec ON sec.id = sub.section_id
            LEFT JOIN users u ON u.id = sub.teacher_id
            ORDER BY c.id, sub.code
            """
        ).fetchall()

        sections_enriched = []
        for s in sections:
            s_dict = dict(s)
            sec_subs = conn.execute(
                """
                SELECT sub.id, sub.code, sub.name, sub.teacher_id,
                       u.usn AS teacher_usn, u.full_name AS teacher_name
                FROM subjects sub
                LEFT JOIN users u ON u.id = sub.teacher_id
                WHERE sub.class_id = ? AND (sub.section_id IS NULL OR sub.section_id = ?)
                ORDER BY sub.code
                """,
                (s["class_id"], s["section_id"]),
            ).fetchall()
            s_dict["subjects"] = [dict(sub) for sub in sec_subs]
            sections_enriched.append(s_dict)

        classes_count = conn.execute("SELECT COUNT(*) FROM classes").fetchone()[0]
        return jsonify(
            {
                "kpis": {
                    "classes": classes_count,
                    "sections": len(sections),
                    "subjects": len(subjects),
                    "teachers": len(teacher_list),
                    "students": len(student_list),
                },
                "teachers": teacher_list,
                "sections": sections_enriched,
                "subjects": [dict(s) for s in subjects],
                "students": student_list,
            }
        )

    @app.route("/api/admin/subjects", methods=["POST"])
    @login_required("admin")
    def api_admin_create_subject():
        conn = get_conn()
        data = request.get_json(silent=True) or {}
        code = (data.get("code") or "").strip().upper()
        name = (data.get("name") or "").strip()
        class_id = data.get("class_id")
        section_id = data.get("section_id") or None
        teacher_id = data.get("teacher_id") or None

        if not code or not name or not class_id:
            return jsonify({"error": "Subject code, name, and class are required."}), 400
        if conn.execute("SELECT id FROM subjects WHERE UPPER(code) = ?", (code,)).fetchone():
            return jsonify({"error": f"Subject code {code} already exists."}), 409

        cur = conn.execute(
            """
            INSERT INTO subjects (code, name, class_id, section_id, teacher_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (code, name, class_id, section_id, teacher_id),
        )
        conn.commit()
        return jsonify({"message": f"Added subject {code} · {name}.", "subject_id": cur.lastrowid}), 201

    @app.route("/api/admin/appoint-subject", methods=["POST"])
    @login_required("admin")
    def api_admin_appoint_subject_teacher():
        conn = get_conn()
        data = request.get_json(silent=True) or {}
        subject_id = data.get("subject_id")
        teacher_id = data.get("teacher_id")
        if not subject_id or not teacher_id:
            return jsonify({"error": "subject_id and teacher_id are required."}), 400
        sub = conn.execute("SELECT id, code, name FROM subjects WHERE id = ?", (subject_id,)).fetchone()
        teacher = conn.execute(
            "SELECT id, usn, full_name FROM users WHERE id = ? AND role = 'teacher'",
            (teacher_id,),
        ).fetchone()
        if not sub or not teacher:
            return jsonify({"error": "Subject or teacher not found."}), 404
        conn.execute("UPDATE subjects SET teacher_id = ? WHERE id = ?", (teacher["id"], sub["id"]))
        conn.commit()
        return jsonify(
            {
                "message": f"Appointed {teacher['full_name']} ({teacher['usn']}) to teach {sub['code']} · {sub['name']}."
            }
        )

    @app.route("/api/admin/teachers", methods=["POST"])
    @login_required("admin")
    def api_admin_add_teacher():
        conn = get_conn()
        data = request.get_json(silent=True) or {}
        usn = (data.get("usn") or "").strip().upper()
        full_name = (data.get("full_name") or "").strip()
        subject = (data.get("subject") or "General").strip()
        email = (data.get("email") or "").strip().lower() or None
        password = data.get("password") or "teacher123"

        if not usn or not full_name or len(password) < 6:
            return jsonify({"error": "Faculty USN, full name, and password (6+ chars) are required."}), 400
        if conn.execute("SELECT id FROM users WHERE UPPER(usn) = ?", (usn,)).fetchone():
            return jsonify({"error": f"USN {usn} already exists."}), 409
        if email and conn.execute("SELECT id FROM users WHERE LOWER(email) = ?", (email,)).fetchone():
            return jsonify({"error": "A user with this email already exists."}), 409

        cur = conn.execute(
            """
            INSERT INTO users (usn, full_name, email, password_hash, role, subject)
            VALUES (?, ?, ?, ?, 'teacher', ?)
            """,
            (usn, full_name, email, generate_password_hash(password), subject),
        )
        conn.commit()
        return jsonify({"message": f"Added Teacher {full_name} ({usn}).", "teacher_id": cur.lastrowid}), 201

    @app.route("/api/admin/classes", methods=["POST"])
    @login_required("admin")
    def api_admin_create_class_section():
        conn = get_conn()
        data = request.get_json(silent=True) or {}
        class_name = (data.get("class_name") or "").strip()
        section_name = (data.get("section_name") or "A").strip().upper()
        teacher_id = data.get("teacher_id") or None

        if not class_name or not section_name:
            return jsonify({"error": "Class name and section name are required."}), 400

        if teacher_id:
            t_row = conn.execute("SELECT id, subject FROM users WHERE id = ? AND role = 'teacher'", (teacher_id,)).fetchone()
            if not t_row:
                return jsonify({"error": "Selected teacher not found."}), 404
        else:
            t_row = None

        existing_cls = conn.execute(
            "SELECT id FROM classes WHERE LOWER(name) = LOWER(?)", (class_name,)
        ).fetchone()
        if existing_cls:
            class_id = existing_cls["id"]
        else:
            class_id = conn.execute("INSERT INTO classes (name) VALUES (?)", (class_name,)).lastrowid

        if conn.execute(
            "SELECT id FROM sections WHERE class_id = ? AND UPPER(name) = UPPER(?)",
            (class_id, section_name),
        ).fetchone():
            return jsonify({"error": f"{class_name} Section {section_name} already exists."}), 409

        sec_id = conn.execute(
            "INSERT INTO sections (class_id, name, teacher_id) VALUES (?, ?, ?)",
            (class_id, section_name, t_row["id"] if t_row else None),
        ).lastrowid

        if t_row:
            conn.execute(
                """
                INSERT INTO teacher_assignments (teacher_id, class_id, section_id, subject)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(teacher_id, class_id, section_id) DO NOTHING
                """,
                (t_row["id"], class_id, sec_id, t_row["subject"] or "Class Advisor"),
            )

        conn.commit()
        return jsonify(
            {
                "message": f"Created {class_name} · Section {section_name}.",
                "class_id": class_id,
                "section_id": sec_id,
            }
        ), 201

    @app.route("/api/admin/appoint", methods=["POST"])
    @login_required("admin")
    def api_admin_appoint_teacher():
        conn = get_conn()
        data = request.get_json(silent=True) or {}
        section_id = data.get("section_id")
        teacher_id = data.get("teacher_id")
        subject_id = data.get("subject_id") or None
        set_as_advisor = data.get("set_as_advisor")

        if not section_id or not teacher_id:
            return jsonify({"error": "Both section_id and teacher_id are required."}), 400

        sec = conn.execute(
            """
            SELECT s.id, s.class_id, s.name AS section_name, c.name AS class_name
            FROM sections s JOIN classes c ON c.id = s.class_id
            WHERE s.id = ?
            """,
            (section_id,),
        ).fetchone()
        if not sec:
            return jsonify({"error": "Section not found."}), 404

        teacher = conn.execute(
            "SELECT id, usn, full_name, subject FROM users WHERE id = ? AND role = 'teacher'",
            (teacher_id,),
        ).fetchone()
        if not teacher:
            return jsonify({"error": "Teacher not found."}), 404

        sub = None
        if subject_id:
            sub = conn.execute(
                """
                SELECT id, code, name, class_id, section_id
                FROM subjects
                WHERE id = ? AND class_id = ? AND (section_id IS NULL OR section_id = ?)
                """,
                (subject_id, sec["class_id"], sec["id"]),
            ).fetchone()
            if not sub:
                return jsonify({"error": "Selected subject does not belong to this Class & Section."}), 400
            conn.execute("UPDATE subjects SET teacher_id = ? WHERE id = ?", (teacher["id"], sub["id"]))

        # Set as Class Advisor when no specific subject is selected, or when explicitly requested
        if not sub or set_as_advisor:
            conn.execute("UPDATE sections SET teacher_id = ? WHERE id = ?", (teacher["id"], sec["id"]))

        assign_label = f"{sub['code']} - {sub['name']}" if sub else (teacher["subject"] or "Class Advisor")
        conn.execute(
            """
            INSERT INTO teacher_assignments (teacher_id, class_id, section_id, subject)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(teacher_id, class_id, section_id) DO UPDATE SET subject = excluded.subject
            """,
            (teacher["id"], sec["class_id"], sec["id"], assign_label),
        )
        conn.commit()
        if sub:
            msg = (
                f"Appointed {teacher['full_name']} ({teacher['usn']}) for {sub['code']} · {sub['name']} "
                f"in {sec['class_name']} · Section {sec['section_name']}."
            )
        else:
            msg = f"Appointed {teacher['full_name']} ({teacher['usn']}) as Advisor for {sec['class_name']} · Section {sec['section_name']}."
        return jsonify({"message": msg})

    @app.route("/api/admin/students", methods=["POST"])
    @login_required("admin")
    def api_admin_add_student():
        conn = get_conn()
        data = request.get_json(silent=True) or {}
        usn = (data.get("usn") or "").strip().upper()
        full_name = (data.get("full_name") or "").strip()
        email = (data.get("email") or "").strip().lower() or None
        class_id = data.get("class_id")
        section_id = data.get("section_id")
        password = data.get("password") or "student123"

        if not usn or not full_name or not class_id or not section_id:
            return jsonify({"error": "USN, full name, class, and section are required."}), 400
        if conn.execute("SELECT id FROM users WHERE UPPER(usn) = ?", (usn,)).fetchone():
            return jsonify({"error": f"USN {usn} already exists."}), 409
        if email and conn.execute("SELECT id FROM users WHERE LOWER(email) = ?", (email,)).fetchone():
            return jsonify({"error": "A user with this email already exists."}), 409

        sec = conn.execute(
            "SELECT id FROM sections WHERE id = ? AND class_id = ?", (section_id, class_id)
        ).fetchone()
        if not sec:
            return jsonify({"error": "Invalid class and section combination."}), 400

        cur = conn.execute(
            """
            INSERT INTO users (usn, full_name, email, password_hash, role, class_id, section_id)
            VALUES (?, ?, ?, ?, 'student', ?, ?)
            """,
            (usn, full_name, email, generate_password_hash(password), class_id, section_id),
        )
        conn.commit()
        return jsonify({"message": f"Enrolled {full_name} ({usn}).", "student_id": cur.lastrowid}), 201

    # ── Chatbot APIs ───────────────────────────────────────────────────────────

    @app.route("/api/chat/history", methods=["GET"])
    @login_required()
    def api_chat_history():
        conn = get_conn()
        user = current_user()
        rows = conn.execute(
            "SELECT id, sender, message, payload_json, created_at FROM chat_messages WHERE user_id = ? ORDER BY id ASC",
            (user["id"],),
        ).fetchall()

        if not rows:
            welcome = handle_chat_message(conn, user, "help")
            payload_str = json.dumps(
                {
                    "cards": welcome.get("cards", []),
                    "suggestions": welcome.get("suggestions", []),
                }
            )
            cur = conn.execute(
                "INSERT INTO chat_messages (user_id, sender, message, payload_json) VALUES (?, 'bot', ?, ?)",
                (user["id"], welcome["reply"], payload_str),
            )
            conn.commit()
            rows = conn.execute(
                "SELECT id, sender, message, payload_json, created_at FROM chat_messages WHERE id = ?",
                (cur.lastrowid,),
            ).fetchall()

        messages = []
        for r in rows:
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except json.JSONDecodeError:
                payload = {}
            messages.append(
                {
                    "id": r["id"],
                    "sender": r["sender"],
                    "message": r["message"],
                    "cards": payload.get("cards", []),
                    "suggestions": payload.get("suggestions", []),
                    "created_at": r["created_at"],
                }
            )
        return jsonify({"messages": messages})

    @app.route("/api/chat/message", methods=["POST"])
    @login_required()
    def api_chat_message():
        conn = get_conn()
        user = current_user()
        data = request.get_json(silent=True) or {}
        message = (data.get("message") or "").strip()
        if not message:
            return jsonify({"error": "Message cannot be empty."}), 400

        conn.execute(
            "INSERT INTO chat_messages (user_id, sender, message, payload_json) VALUES (?, 'user', ?, '{}')",
            (user["id"], message),
        )

        bot_resp = handle_chat_message(conn, user, message)
        payload_str = json.dumps(
            {
                "cards": bot_resp.get("cards", []),
                "suggestions": bot_resp.get("suggestions", []),
            }
        )
        cur = conn.execute(
            "INSERT INTO chat_messages (user_id, sender, message, payload_json) VALUES (?, 'bot', ?, ?)",
            (user["id"], bot_resp["reply"], payload_str),
        )
        conn.commit()

        return jsonify(
            {
                "bot_message": {
                    "id": cur.lastrowid,
                    "sender": "bot",
                    "message": bot_resp["reply"],
                    "cards": bot_resp.get("cards", []),
                    "suggestions": bot_resp.get("suggestions", []),
                },
                "refresh_attendance": bool(bot_resp.get("refresh_attendance", False)),
            }
        )

    @app.route("/api/chat/clear", methods=["POST"])
    @login_required()
    def api_chat_clear():
        conn = get_conn()
        user = current_user()
        conn.execute("DELETE FROM chat_messages WHERE user_id = ?", (user["id"],))
        conn.commit()
        return jsonify({"message": "Conversation cleared."})

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
