"""Append the NV081–NV180 synthetic cohort to the existing local demo, in one transaction."""
from datetime import date
from pathlib import Path
import random
import sqlite3

import bcrypt
from app.core.security import sync_user_role_mapping
from app.db.seed import DEV_DEFAULT_PASSWORD, POSITIONS_BY_DEPT, _generate_full_name


def main():
    db = Path(__file__).resolve().parents[1] / "demo_runtime.db"
    conn = sqlite3.connect(db.as_uri() + "?mode=rw", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    rng = random.Random(180)
    departments = list(POSITIONS_BY_DEPT)
    inserted = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        managers = {r["department_id"]: r["employee_id"] for r in conn.execute(
            "SELECT employee_id,department_id FROM employees WHERE manager_id IS NULL AND role IN ('manager','hr')")}
        for i in range(81,181):
            employee, user = f"NV{i:03}", f"USR{i:03}"
            email = f"{employee.lower()}@demo.example"
            dept = departments[(i-81) % len(departments)]
            name, title = _generate_full_name(rng), rng.choice(POSITIONS_BY_DEPT[dept])
            existing = conn.execute("SELECT email FROM employees WHERE employee_id=?", (employee,)).fetchone()
            if existing:
                account = conn.execute("SELECT username FROM users WHERE user_id=? AND employee_id=?", (user,employee)).fetchone()
                if existing["email"] == email and account and account["username"] == email:
                    continue
                raise ValueError(f"Mã nhân viên đã được sử dụng: {employee}")
            conn.execute("""INSERT INTO employees(employee_id,full_name,department_id,position,manager_id,start_date,role,email)
                VALUES(?,?,?,?,?,?,'employee',?)""", (employee,name,dept,title,managers[dept],date.today().isoformat(),email))
            password = bcrypt.hashpw(DEV_DEFAULT_PASSWORD.encode(),bcrypt.gensalt()).decode()
            conn.execute("INSERT INTO users(user_id,username,password_hash,employee_id) VALUES(?,?,?,?)",
                         (user,email,password,employee))
            sync_user_role_mapping(conn,user,"employee")
            inserted += 1
        conn.commit()
        print(f"Added {inserted} demo employees and accounts.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
