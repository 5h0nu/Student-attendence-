import os
import sqlite3
from datetime import date, timedelta
from werkzeug.security import generate_password_hash

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "attendance.db")


def get_db(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: str | None = None) -> None:
    conn = get_db(db_path)
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS classes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usn TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            email TEXT UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('admin', 'teacher', 'student')),
            subject TEXT,
            class_id INTEGER REFERENCES classes(id) ON DELETE SET NULL,
            section_id INTEGER REFERENCES sections(id) ON DELETE SET NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS sections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            teacher_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            UNIQUE(class_id, name)
        );

        CREATE TABLE IF NOT EXISTS subjects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            section_id INTEGER REFERENCES sections(id) ON DELETE CASCADE,
            teacher_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS teacher_assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            section_id INTEGER NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
            subject TEXT NOT NULL DEFAULT 'General',
            UNIQUE(teacher_id, class_id, section_id)
        );

        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            section_id INTEGER NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
            subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
            date TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('present', 'absent', 'late', 'excused')),
            marked_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            remarks TEXT DEFAULT '',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_att_stu_date_subj
        ON attendance(student_id, date, COALESCE(subject_id, 0));

        CREATE TABLE IF NOT EXISTS leave_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            section_id INTEGER NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
            subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
            date TEXT NOT NULL,
            request_type TEXT NOT NULL DEFAULT 'leave' CHECK(request_type IN ('leave', 'correction')),
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
            reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            review_note TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            sender TEXT NOT NULL CHECK(sender IN ('user', 'bot')),
            message TEXT NOT NULL,
            payload_json TEXT DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    conn.commit()
    conn.close()


def seed_db(db_path: str | None = None) -> None:
    conn = get_db(db_path)
    cur = conn.cursor()

    existing_users = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if existing_users > 0:
        conn.close()
        return

    # 1. Classes
    class_names = ["CSE Sem 3", "CSE Sem 5", "ECE Sem 3"]
    class_ids: dict[str, int] = {}
    for cname in class_names:
        cur.execute("INSERT INTO classes (name) VALUES (?)", (cname,))
        class_ids[cname] = cur.lastrowid

    # 2. Administration & Teachers
    cur.execute(
        """
        INSERT INTO users (usn, full_name, email, password_hash, role, subject)
        VALUES (?, ?, ?, ?, 'admin', ?)
        """,
        ("ADM001", "Dr. Rajeshwari Rao", "admin@college.edu", generate_password_hash("admin123"), "Academic Dean & Administration"),
    )

    teachers = [
        ("FAC001", "Prof. Ananya Sharma", "ananya@college.edu", "teacher123", "Data Structures & Algorithms"),
        ("FAC002", "Mr. Vikram Mehta", "vikram@college.edu", "teacher123", "Operating Systems & Networks"),
    ]
    teacher_ids: list[int] = []
    for usn, name, email, pw, subj in teachers:
        cur.execute(
            """
            INSERT INTO users (usn, full_name, email, password_hash, role, subject)
            VALUES (?, ?, ?, ?, 'teacher', ?)
            """,
            (usn, name, email, generate_password_hash(pw), subj),
        )
        teacher_ids.append(cur.lastrowid)

    t1, t2 = teacher_ids

    # 3. Sections
    sections_spec = [
        ("CSE Sem 3", "A", t1),
        ("CSE Sem 3", "B", t1),
        ("CSE Sem 5", "A", t2),
        ("CSE Sem 5", "B", t2),
        ("ECE Sem 3", "A", t1),
    ]
    section_ids: dict[tuple[str, str], int] = {}
    for cname, sname, tid in sections_spec:
        cid = class_ids[cname]
        cur.execute(
            "INSERT INTO sections (class_id, name, teacher_id) VALUES (?, ?, ?)",
            (cid, sname, tid),
        )
        sid = cur.lastrowid
        section_ids[(cname, sname)] = sid
        cur.execute(
            "INSERT OR IGNORE INTO teacher_assignments (teacher_id, class_id, section_id, subject) VALUES (?, ?, ?, ?)",
            (tid, cid, sid, "Class Advisor"),
        )

    # 4. Subjects (per Class, applying to all sections of that class when section_id is NULL)
    subjects_spec = [
        ("CS301", "Data Structures & Algorithms", "CSE Sem 3", t1),
        ("CS302", "Discrete Mathematics", "CSE Sem 3", t1),
        ("CS303", "Digital Logic & Computer Org", "CSE Sem 3", t2),
        ("CS501", "Operating Systems", "CSE Sem 5", t2),
        ("CS502", "Database Management Systems", "CSE Sem 5", t1),
        ("EC301", "Signals & Systems", "ECE Sem 3", t1),
        ("EC302", "Analog Electronic Circuits", "ECE Sem 3", t2),
    ]
    class_subjects: dict[int, list[tuple[int, int]]] = {}
    for code, sname, cname, tid in subjects_spec:
        cid = class_ids[cname]
        cur.execute(
            """
            INSERT INTO subjects (code, name, class_id, section_id, teacher_id)
            VALUES (?, ?, ?, NULL, ?)
            """,
            (code, sname, cid, tid),
        )
        subj_id = cur.lastrowid
        class_subjects.setdefault(cid, []).append((subj_id, tid))

    # 5. Students with realistic USNs
    students_spec = [
        ("1MS24CS001", "Aarav Verma", "aarav@college.edu", "CSE Sem 3", "A"),
        ("1MS24CS002", "Priya Patel", "priya@college.edu", "CSE Sem 3", "A"),
        ("1MS24CS003", "Rohan Gupta", "rohan@college.edu", "CSE Sem 3", "A"),
        ("1MS24CS004", "Sneha Nair", "sneha@college.edu", "CSE Sem 3", "A"),
        ("1MS24CS005", "Kabir Khan", "kabir@college.edu", "CSE Sem 3", "A"),
        ("1MS24CS006", "Meera Joshi", "meera@college.edu", "CSE Sem 3", "A"),
        ("1MS24CS051", "Ishaan Roy", "ishaan@college.edu", "CSE Sem 3", "B"),
        ("1MS24CS052", "Diya Kulkarni", "diya@college.edu", "CSE Sem 3", "B"),
        ("1MS24CS053", "Arjun Reddy", "arjun@college.edu", "CSE Sem 3", "B"),
        ("1MS24CS054", "Zoya Ali", "zoya@college.edu", "CSE Sem 3", "B"),
        ("1MS23CS001", "Vivaan Malhotra", "vivaan@college.edu", "CSE Sem 5", "A"),
        ("1MS23CS002", "Anika Das", "anika@college.edu", "CSE Sem 5", "A"),
        ("1MS23CS003", "Siddharth Iyer", "siddharth@college.edu", "CSE Sem 5", "A"),
        ("1MS23CS004", "Naina Kapoor", "naina@college.edu", "CSE Sem 5", "A"),
        ("1MS23CS051", "Devansh Tiwari", "devansh@college.edu", "CSE Sem 5", "B"),
        ("1MS23CS052", "Tanya Bose", "tanya@college.edu", "CSE Sem 5", "B"),
        ("1MS24EC001", "Aditya Rao", "aditya@college.edu", "ECE Sem 3", "A"),
        ("1MS24EC002", "Riya Sen", "riya@college.edu", "ECE Sem 3", "A"),
    ]

    student_records: list[tuple[int, int, int, int]] = []
    student_pw = generate_password_hash("student123")
    for idx, (usn, full_name, email, cname, sname) in enumerate(students_spec):
        cid = class_ids[cname]
        sid = section_ids[(cname, sname)]
        cur.execute(
            """
            INSERT INTO users (usn, full_name, email, password_hash, role, class_id, section_id)
            VALUES (?, ?, ?, ?, 'student', ?, ?)
            """,
            (usn, full_name, email, student_pw, cid, sid),
        )
        student_records.append((cur.lastrowid, cid, sid, idx))

    # 6. Seed 10 school days of subject-wise attendance ending today
    today = date.today()
    school_days: list[date] = []
    cursor_day = today
    while len(school_days) < 10:
        if cursor_day.weekday() < 5 or cursor_day == today:
            school_days.append(cursor_day)
        cursor_day -= timedelta(days=1)
    school_days.reverse()

    for day_idx, d in enumerate(school_days):
        d_str = d.isoformat()
        for stu_id, cid, sid, stu_idx in student_records:
            for s_offset, (subj_id, subj_tid) in enumerate(class_subjects.get(cid, [])):
                if stu_idx in (2, 8, 12):  # Low attendance (<75%)
                    if (day_idx + stu_idx + s_offset) % 3 == 0:
                        status = "present"
                    elif (day_idx + stu_idx + s_offset) % 5 == 0:
                        status = "late"
                    else:
                        status = "absent"
                elif stu_idx in (1, 5, 10):  # High attendance
                    status = "late" if (day_idx == 4 and s_offset == 0 and stu_idx == 1) else "present"
                else:
                    mod = (day_idx * 7 + stu_idx * 3 + s_offset * 5) % 11
                    if mod == 0:
                        status = "absent"
                    elif mod == 1:
                        status = "late"
                    elif mod == 2 and day_idx % 4 == 0:
                        status = "excused"
                    else:
                        status = "present"

                remark = ""
                if status == "late":
                    remark = "Arrived 10 mins late"
                elif status == "excused":
                    remark = "Approved medical/event leave"
                elif status == "absent" and d == today and s_offset == 0:
                    remark = "Uninformed absence"

                cur.execute(
                    """
                    INSERT INTO attendance (student_id, class_id, section_id, subject_id, date, status, marked_by, remarks)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (stu_id, cid, sid, subj_id, d_str, status, subj_tid, remark),
                )

    # 7. Sample pending leave requests
    cur.execute(
        """
        INSERT INTO leave_requests (student_id, class_id, section_id, date, request_type, reason, status)
        VALUES (?, ?, ?, ?, 'leave', 'Participating in inter-college hackathon', 'pending')
        """,
        (student_records[2][0], student_records[2][1], student_records[2][2], today.isoformat()),
    )
    cur.execute(
        """
        INSERT INTO leave_requests (student_id, class_id, section_id, date, request_type, reason, status)
        VALUES (?, ?, ?, ?, 'correction', 'Biometric scanner missed morning check-in', 'pending')
        """,
        (student_records[0][0], student_records[0][1], student_records[0][2], (today - timedelta(days=1)).isoformat()),
    )

    conn.commit()
    conn.close()
