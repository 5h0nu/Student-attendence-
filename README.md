# AttendIQ — USN Attendance System & AI Copilot

A modern **Student Attendance Management System** with **USN + Password** login, **Teacher** and **Student** portals, **Class & Section** organization, leave/correction workflows, analytics charts, persistent **SQLite** database storage, and a role-aware **Attendance Copilot Chatbot**.

## Where All Data Is Stored

All records are stored locally in a single relational SQLite database file:
- **File path**: `c:\Users\ADMIN\Desktop\sadik\attendance.db`
- **Tables**:
  - `users` — Teachers (`FAC001`, ...) and Students (`1MS24CS001`, ...) with PBKDF2-hashed passwords
  - `classes` & `sections` — Class and Section structure with assigned class advisors
  - `teacher_assignments` — Faculty-to-section mappings
  - `attendance` — Daily attendance status (`present`, `absent`, `late`, `excused`) and remarks
  - `leave_requests` — Student leave/correction requests and faculty approval state
  - `chat_messages` — Persistent Teacher & Student chatbot conversation history

You can also inspect live database file path, size, and row counts anytime by clicking **DB Storage** in the top navigation bar.

## Demo Login Credentials (USN + Password)

| Role | USN / Faculty ID | Name | Password |
| --- | --- | --- | --- |
| Administration | `ADM001` | Dr. Rajeshwari Rao | `admin123` |
| Teacher | `FAC001` | Prof. Ananya Sharma | `teacher123` |
| Teacher | `FAC002` | Mr. Vikram Mehta | `teacher123` |
| Student | `1MS24CS001` | Aarav Verma (Good standing) | `student123` |
| Student | `1MS24CS003` | Rohan Gupta (`<75%` Alert) | `student123` |

## Run Locally & Tests

```powershell
python app.py
```

Run tests:

```powershell
python -m unittest discover -s tests -v
```
