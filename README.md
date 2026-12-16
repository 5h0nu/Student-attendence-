# AttendIQ — USN Attendance System & AI Copilot

A modern **Student Attendance Management System** with **USN + Password** login, **Administration**, **Teacher**, and **Student** portals, **Class, Section & Subject** organization, leave/correction workflows, profile management, and a **Gemini-powered Attendance Copilot**.

## Dual-Database Support (Local SQLite + Vercel Cloud PostgreSQL)

- **Local Development**: Automatically uses SQLite at `attendance.db` with zero setup.
- **Vercel Deployment**: Automatically switches to **PostgreSQL** (`psycopg2-binary`) when `DATABASE_URL` (or `POSTGRES_URL`) is configured (e.g., **Neon Postgres** from the Vercel Storage / Marketplace tab).

## Demo Login Credentials (USN + Password)

| Role | USN / Faculty ID | Name | Password |
| --- | --- | --- | --- |
| Administration | `ADM001` | Dr. Rajeshwari Rao | `admin123` |
| Teacher | `FAC001` | Prof. Ananya Sharma | `teacher123` |
| Teacher | `FAC002` | Mr. Vikram Mehta | `teacher123` |
| Student | `1MS24CS001` | Aarav Verma (Good standing) | `student123` |
| Student | `1MS24CS003` | Rohan Gupta (`<75%` Alert) | `student123` |

## Run Locally

```powershell
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`.

## Deploy to Vercel (Frontend + Backend + Postgres DB)

1. Import this GitHub repository into **Vercel**.
2. In your Vercel project, go to **Storage / Marketplace** and connect **Neon Postgres** (or **Supabase Postgres**), which sets `DATABASE_URL` automatically.
3. Under **Project Settings -> Environment Variables**, add:
   - `FLASK_SECRET_KEY` = `<random-long-secret>`
   - `GEMINI_API_KEY` = `<your-gemini-api-key>`
   - `GEMINI_MODEL` = `gemini-3.5-flash-lite`
4. Deploy! `vercel.json` routes all traffic directly to `app.py` via `@vercel/python`, and `db.py` auto-creates and seeds the PostgreSQL tables on first boot.

## Running Tests

```powershell
python -m unittest discover -s tests -v
```
