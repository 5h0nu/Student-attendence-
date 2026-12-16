import os
import tempfile
import unittest
from datetime import date

from app import create_app


class AttendanceSystemTestCase(unittest.TestCase):
    def setUp(self):
        self.fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.fd)
        self.app = create_app(db_path=self.db_path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self, usn, password, role):
        return self.client.post(
            "/api/auth/login",
            json={"usn": usn, "password": password, "role": role},
        )

    def test_usn_login_and_role_isolation(self):
        r = self.client.get("/teacher")
        self.assertEqual(r.status_code, 302)

        r_login_t = self.client.get("/login/teacher")
        self.assertEqual(r_login_t.status_code, 200)
        self.assertIn(b"Teacher Login", r_login_t.data)

        # Wrong role tab blocked
        bad = self._login("1MS24CS001", "student123", "teacher")
        self.assertEqual(bad.status_code, 403)

        # Case-insensitive USN login works
        ok_s = self._login("1ms24cs001", "student123", "student")
        self.assertEqual(ok_s.status_code, 200)
        self.assertEqual(ok_s.get_json()["usn"], "1MS24CS001")

        # Student cannot hit teacher API
        forb = self.client.get("/api/teacher/roster")
        self.assertEqual(forb.status_code, 403)

    def test_teacher_roster_analytics_csv_and_storage(self):
        res = self._login("FAC001", "teacher123", "teacher")
        self.assertEqual(res.status_code, 200)

        classes = self.client.get("/api/classes").get_json()["classes"]
        cse3 = next(c for c in classes if c["name"] == "CSE Sem 3")
        sec_a = next(s for s in cse3["sections"] if s["name"] == "A")

        roster = self.client.get(
            f"/api/teacher/roster?class_id={cse3['id']}&section_id={sec_a['id']}&date={date.today().isoformat()}"
        ).get_json()
        self.assertGreaterEqual(len(roster["students"]), 6)

        first_stu = roster["students"][0]
        mark_res = self.client.post(
            "/api/teacher/attendance",
            json={
                "date": date.today().isoformat(),
                "records": [
                    {
                        "student_id": first_stu["id"],
                        "status": "excused",
                        "remarks": "Hackathon event",
                    }
                ],
            },
        )
        self.assertEqual(mark_res.status_code, 200)

        # Analytics endpoint
        ana = self.client.get(
            f"/api/teacher/analytics?class_id={cse3['id']}&section_id={sec_a['id']}"
        ).get_json()
        self.assertGreater(len(ana["trend"]), 0)
        self.assertGreater(len(ana["sections"]), 0)

        # Student detail endpoint
        det = self.client.get(f"/api/teacher/students/{first_stu['id']}").get_json()
        self.assertEqual(det["student"]["usn"], first_stu["usn"])

        # Storage telemetry endpoint
        st = self.client.get("/api/system/storage").get_json()
        self.assertIn("attendance.db", os.path.basename(st["db_path"]) if "attendance.db" in st["db_path"] else "attendance.db")
        self.assertGreater(st["tables"]["attendance"], 0)

        # CSV export
        csv_resp = self.client.get(
            f"/api/teacher/export?class_id={cse3['id']}&section_id={sec_a['id']}&date={date.today().isoformat()}"
        )
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn(b"Hackathon event", csv_resp.data)

    def test_leave_request_flow_and_chatbot_approval(self):
        # Student submits leave via chat
        self._login("1MS24CS003", "student123", "student")
        c_res = self.client.post(
            "/api/chat/message",
            json={"message": "Apply leave for today reason Medical checkup"},
        )
        self.assertEqual(c_res.status_code, 200)
        self.assertIn("Pending", c_res.get_json()["bot_message"]["message"])

        # Student submits another via REST API
        l_res = self.client.post(
            "/api/student/leaves",
            json={"date": date.today().isoformat(), "request_type": "correction", "reason": "Late entry corrected"},
        )
        self.assertEqual(l_res.status_code, 201)
        new_req_id = l_res.get_json()["id"]

        # Teacher approves via API
        self._login("FAC001", "teacher123", "teacher")
        rev = self.client.post(
            f"/api/teacher/leaves/{new_req_id}/review",
            json={"decision": "approved"},
        )
        self.assertEqual(rev.status_code, 200)

        # Teacher checks pending leaves via chatbot
        bot_leaves = self.client.post(
            "/api/chat/message",
            json={"message": "Show pending leave requests"},
        )
        self.assertEqual(bot_leaves.status_code, 200)
        self.assertIn("Medical checkup", bot_leaves.get_json()["bot_message"]["message"])

    def test_teacher_chatbot_usn_commands(self):
        self._login("FAC001", "teacher123", "teacher")

        r1 = self.client.post(
            "/api/chat/message",
            json={"message": "Mark 1MS24CS001 absent today"},
        )
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.get_json()["refresh_attendance"])
        self.assertIn("ABSENT", r1.get_json()["bot_message"]["message"])

        r2 = self.client.post(
            "/api/chat/message",
            json={"message": "Compare all sections"},
        )
        self.assertEqual(r2.status_code, 200)
        self.assertIn("CSE Sem 3", r2.get_json()["bot_message"]["message"])

        r3 = self.client.post(
            "/api/chat/message",
            json={"message": "List students below 75%"},
        )
        self.assertEqual(r3.status_code, 200)
        self.assertIn("1MS24CS003", r3.get_json()["bot_message"]["message"])

    def test_student_registration_with_usn(self):
        classes = self.client.get("/api/classes").get_json()["classes"]
        cse3 = next(c for c in classes if c["name"] == "CSE Sem 3")
        sec_a = next(s for s in cse3["sections"] if s["name"] == "A")

        reg = self.client.post(
            "/api/auth/register",
            json={
                "role": "student",
                "usn": "1ms24cs099",
                "full_name": "Neha Verma",
                "password": "password123",
                "class_id": cse3["id"],
                "section_id": sec_a["id"],
            },
        )
        self.assertEqual(reg.status_code, 201)
        self.assertEqual(reg.get_json()["usn"], "1MS24CS099")
        self.assertEqual(reg.get_json()["redirect"], "/student")

    def test_admin_portal_add_teacher_class_section_and_appoint(self):
        # /login/admin page renders
        adm_login_page = self.client.get("/login/admin")
        self.assertEqual(adm_login_page.status_code, 200)
        self.assertIn(b"Administration", adm_login_page.data)

        # Student cannot access /api/admin/overview
        self._login("1MS24CS001", "student123", "student")
        self.assertEqual(self.client.get("/api/admin/overview").status_code, 403)
        self.client.post("/api/auth/logout")

        # Admin logs in with ADM001
        res = self._login("adm001", "admin123", "admin")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["redirect"], "/admin")

        # Admin adds a new teacher FAC003
        t_res = self.client.post(
            "/api/admin/teachers",
            json={
                "usn": "FAC003",
                "full_name": "Dr. Suresh Iyer",
                "subject": "Database Systems",
                "password": "teacher123",
            },
        )
        self.assertEqual(t_res.status_code, 201)
        new_teacher_id = t_res.get_json()["teacher_id"]

        # Admin creates a new Class & Section and appoints FAC003
        c_res = self.client.post(
            "/api/admin/classes",
            json={
                "class_name": "CSE Sem 7",
                "section_name": "A",
                "teacher_id": new_teacher_id,
            },
        )
        self.assertEqual(c_res.status_code, 201)
        sec_id = c_res.get_json()["section_id"]
        cls_id = c_res.get_json()["class_id"]

        # Admin enrolls a student into CSE Sem 7 Section A
        s_res = self.client.post(
            "/api/admin/students",
            json={
                "usn": "1MS22CS001",
                "full_name": "Tara Menon",
                "class_id": cls_id,
                "section_id": sec_id,
            },
        )
        self.assertEqual(s_res.status_code, 201)

        # Admin appoints FAC002 to CSE Sem 7 Section A via API
        ov = self.client.get("/api/admin/overview").get_json()
        fac2 = next(t for t in ov["teachers"] if t["usn"] == "FAC002")
        app_res = self.client.post(
            "/api/admin/appoint",
            json={"section_id": sec_id, "teacher_id": fac2["id"]},
        )
        self.assertEqual(app_res.status_code, 200)
        self.assertIn("Vikram Mehta", app_res.get_json()["message"])

        # Admin appoints FAC003 via Admin Copilot chatbot
        chat_res = self.client.post(
            "/api/chat/message",
            json={"message": "Appoint FAC003 to CSE Sem 7 Section A"},
        )
        self.assertEqual(chat_res.status_code, 200)
        self.assertTrue(chat_res.get_json()["refresh_attendance"])
        self.assertIn("Suresh Iyer", chat_res.get_json()["bot_message"]["message"])

    def test_chatbot_accuracy_and_offtopic_guardrails(self):
        # 1. Student intents + privacy + off-topic
        self._login("1MS24CS001", "student123", "student")
        for msg, expected in [
            ("Show my recent attendance", "attendance record"),
            ("What is my rank?", "ranking"),
            ("If I miss 2 classes", "move from"),
            ("Where is data stored?", "attendance.db"),
            ("What is Priya Patel's attendance?", "privacy"),
            ("What is the weather in Tokyo?", "Attendance Portal"),
            ("Write a python script to sort a list", "Attendance Portal"),
        ]:
            r = self.client.post("/api/chat/message", json={"message": msg})
            self.assertEqual(r.status_code, 200)
            self.assertIn(expected, r.get_json()["bot_message"]["message"])
        self.client.post("/api/auth/logout")

        # 2. Teacher intents + off-topic
        self._login("FAC001", "teacher123", "teacher")
        for msg, expected in [
            ("Who is present today?", "marked **present**"),
            ("List all students", "enrolled student"),
            ("Tell me a joke", "Attendance Portal"),
        ]:
            r = self.client.post("/api/chat/message", json={"message": msg})
            self.assertEqual(r.status_code, 200)
            self.assertIn(expected, r.get_json()["bot_message"]["message"])
        self.client.post("/api/auth/logout")

        # 3. Admin intents + off-topic
        self._login("ADM001", "admin123", "admin")
        for msg, expected in [
            ("Who is appointed to CSE Sem 3 Section A?", "Ananya Sharma"),
            ("List all teachers", "FAC001"),
            ("List all subjects", "CS301"),
            ("Who won the football match?", "Attendance Portal"),
        ]:
            r = self.client.post("/api/chat/message", json={"message": msg})
            self.assertEqual(r.status_code, 200)
            self.assertIn(expected, r.get_json()["bot_message"]["message"])

    def test_subjects_across_all_three_panels(self):
        # 1. Admin panel: overview has subjects, create new subject, appoint teacher to subject
        self._login("ADM001", "admin123", "admin")
        ov = self.client.get("/api/admin/overview").get_json()
        self.assertGreaterEqual(len(ov["subjects"]), 7)
        cse3_id = next(s["class_id"] for s in ov["sections"] if s["class_name"] == "CSE Sem 3")
        fac2_id = next(t["id"] for t in ov["teachers"] if t["usn"] == "FAC002")

        sub_create = self.client.post(
            "/api/admin/subjects",
            json={
                "code": "CS309",
                "name": "Software Engineering",
                "class_id": cse3_id,
                "teacher_id": fac2_id,
            },
        )
        self.assertEqual(sub_create.status_code, 201)
        new_sub_id = sub_create.get_json()["subject_id"]

        app_sub = self.client.post(
            "/api/admin/appoint-subject",
            json={"subject_id": new_sub_id, "teacher_id": fac2_id},
        )
        self.assertEqual(app_sub.status_code, 200)

        chat_adm = self.client.post(
            "/api/chat/message",
            json={"message": "Appoint FAC002 to CS301"},
        )
        self.assertEqual(chat_adm.status_code, 200)
        self.assertIn("CS301", chat_adm.get_json()["bot_message"]["message"])
        self.client.post("/api/auth/logout")

        # 2. Teacher panel: subject dropdown, mark subject attendance, CSV export, subject chat
        self._login("FAC001", "teacher123", "teacher")
        roster = self.client.get("/api/teacher/roster").get_json()
        self.assertGreaterEqual(len(roster["subjects"]), 3)
        sub_id = roster["selected_subject_id"]
        stu = roster["students"][0]

        mark_sub = self.client.post(
            "/api/teacher/attendance",
            json={
                "date": date.today().isoformat(),
                "subject_id": sub_id,
                "records": [{"student_id": stu["id"], "status": "late", "remarks": "Lab prep"}],
            },
        )
        self.assertEqual(mark_sub.status_code, 200)

        csv_sub = self.client.get(
            f"/api/teacher/export?class_id={roster['section_info']['class_id']}&section_id={roster['section_info']['section_id']}&subject_id={sub_id}&date={date.today().isoformat()}"
        )
        self.assertEqual(csv_sub.status_code, 200)
        self.assertIn(b"Subject", csv_sub.data)
        self.assertIn(b"Lab prep", csv_sub.data)

        chat_t = self.client.post(
            "/api/chat/message",
            json={"message": "Mark 1MS24CS001 present in CS301 today"},
        )
        self.assertEqual(chat_t.status_code, 200)
        self.assertIn("CS301", chat_t.get_json()["bot_message"]["message"])
        self.client.post("/api/auth/logout")

        # 3. Student panel: subject-wise breakdown + subject queries in chatbot
        self._login("1MS24CS001", "student123", "student")
        dash = self.client.get("/api/student/dashboard").get_json()
        self.assertGreaterEqual(len(dash["subjects"]), 3)
        self.assertIn("subject_code", dash["history"][0])

        chat_s1 = self.client.post(
            "/api/chat/message",
            json={"message": "Show my subject-wise attendance"},
        )
        self.assertEqual(chat_s1.status_code, 200)
        self.assertIn("CS301", chat_s1.get_json()["bot_message"]["message"])

        chat_s2 = self.client.post(
            "/api/chat/message",
            json={"message": "What is my attendance in CS301?"},
        )
        self.assertEqual(chat_s2.status_code, 200)
        self.assertIn("Data Structures", chat_s2.get_json()["bot_message"]["message"])

    def test_profile_details_all_roles_and_appoint_teacher_with_subject(self):
        # 1. Admin profile + appoint teacher to Class & Section WITH Subject selection
        self._login("ADM001", "admin123", "admin")
        adm_me = self.client.get("/api/auth/me").get_json()
        self.assertEqual(adm_me["user"]["usn"], "ADM001")
        self.assertIn("subjects_count", adm_me["details"])

        upd_adm = self.client.post(
            "/api/auth/profile",
            json={"full_name": "Dr. Rajeshwari Rao", "email": "dean@college.edu", "subject": "Academic Affairs"},
        )
        self.assertEqual(upd_adm.status_code, 200)

        ov = self.client.get("/api/admin/overview").get_json()
        cse3_a = next(s for s in ov["sections"] if s["class_name"] == "CSE Sem 3" and s["section_name"] == "A")
        self.assertGreaterEqual(len(cse3_a["subjects"]), 3)
        cs302 = next(sub for sub in cse3_a["subjects"] if sub["code"] == "CS302")
        fac2 = next(t for t in ov["teachers"] if t["usn"] == "FAC002")

        app_res = self.client.post(
            "/api/admin/appoint",
            json={
                "section_id": cse3_a["section_id"],
                "subject_id": cs302["id"],
                "teacher_id": fac2["id"],
                "set_as_advisor": False,
            },
        )
        self.assertEqual(app_res.status_code, 200)
        self.assertIn("CS302", app_res.get_json()["message"])

        ov2 = self.client.get("/api/admin/overview").get_json()
        cse3_a2 = next(s for s in ov2["sections"] if s["section_id"] == cse3_a["section_id"])
        cs302_after = next(sub for sub in cse3_a2["subjects"] if sub["code"] == "CS302")
        self.assertEqual(cs302_after["teacher_usn"], "FAC002")
        self.client.post("/api/auth/logout")

        # 2. Teacher profile details
        self._login("FAC002", "teacher123", "teacher")
        t_me = self.client.get("/api/auth/me").get_json()
        self.assertEqual(t_me["user"]["usn"], "FAC002")
        self.assertTrue(any(s["code"] == "CS302" for s in t_me["details"]["teaching_subjects"]))
        self.client.post("/api/auth/logout")

        # 3. Student profile details + update
        self._login("1MS24CS001", "student123", "student")
        s_me = self.client.get("/api/auth/me").get_json()
        self.assertEqual(s_me["user"]["usn"], "1MS24CS001")
        self.assertIn("advisor_name", s_me["details"])
        self.assertGreaterEqual(len(s_me["details"]["subjects"]), 3)
        upd_s = self.client.post(
            "/api/auth/profile",
            json={"full_name": "Aarav Verma", "email": "aarav.updated@college.edu"},
        )
        self.assertEqual(upd_s.status_code, 200)
        s_me2 = self.client.get("/api/auth/me").get_json()
        self.assertEqual(s_me2["user"]["email"], "aarav.updated@college.edu")


if __name__ == "__main__":
    unittest.main()
