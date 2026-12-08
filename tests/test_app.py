"""App smoke, security, and regression tests for SproutScan.

Run:
    python -m pytest tests -q
    node --test tests/crop-utils.test.js
"""
import os
import re
import sys
import tempfile

import pyotp

# S1: app refuses to start without SECRET_KEY — tests must supply one
os.environ.setdefault("SECRET_KEY", "test-secret-key")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _client():
    """Build a test client with a throwaway SQLite DB.

    Rebinds both database.DEFAULT_DB_PATH (used by model methods) and
    app_module.db so tests never read or mutate the live plantations.db.
    """
    import app as app_module
    import database as db_module

    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    prev_default = db_module.DEFAULT_DB_PATH
    prev_db = app_module.db

    try:
        db_module.DEFAULT_DB_PATH = tmp.name
        app_module.db = db_module.Database(db_name=tmp.name)
        app_module.db.init_db()
        app_module.LOGIN_ATTEMPTS.clear()
        app_module.app.config["TESTING"] = True
        with app_module.app.test_client() as c:
            yield c
    finally:
        app_module.LOGIN_ATTEMPTS.clear()
        db_module.Database._initialized_paths.discard(os.path.abspath(tmp.name))
        db_module.DEFAULT_DB_PATH = prev_default
        app_module.db = prev_db
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)


def _csrf_token(client, path="/"):
    page = client.get(path)
    m = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
    if not m:
        m = re.search(rb'name="csrf-token" content="([^"]+)"', page.data)
    assert m, f"csrf token not rendered on {path}"
    return m.group(1).decode()


def _user_id_by_username(username):
    import app as app_module

    conn = app_module.db.get_connection()
    row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    assert row is not None, f"user {username} not seeded"
    return row["id"]


def test_login_page_serves():
    for c in _client():
        resp = c.get("/")
        assert resp.status_code in (200, 302)


def test_dashboard_redirects_when_logged_out():
    for c in _client():
        resp = c.get("/dashboard")
        assert resp.status_code == 302


def test_static_css_serves():
    for c in _client():
        resp = c.get("/static/styles/main.css")
        assert resp.status_code == 200


# --- Fix2 regression tests (2026-10-21 re-review blockers) ---

def test_login_page_has_visible_named_username_input():
    for c in _client():
        resp = c.get("/")
        assert resp.status_code == 200
        html = resp.data.decode("utf-8", "replace")
        assert 'id="usernameInput"' in html
        assert 'type="text" id="usernameInput" name="username"' in html, \
            "username input must be a visible text input with a name"
        assert "Password (Default: 123)" not in html


def test_verify_mfa_rejects_bad_token_and_encrypts_secret():
    for c in _client():
        secret = pyotp.random_base32()
        admin_id = _user_id_by_username("admin")
        with c.session_transaction() as sess:
            sess["user_id"] = admin_id
            sess["temp_mfa_secret"] = secret

        totp = pyotp.TOTP(secret)
        valid_code = totp.now()
        bad_code = "000000" if valid_code != "000000" else "111111"

        csrf = _csrf_token(c, "/")
        headers = {"X-CSRFToken": csrf}

        # Null/missing token returns 400 cleanly instead of crashing
        null_resp = c.post("/api/verify-mfa", json={"token": None}, headers=headers)
        assert null_resp.status_code == 400
        assert null_resp.get_json()["success"] is False

        resp = c.post("/api/verify-mfa", json={"token": bad_code}, headers=headers)
        assert resp.status_code == 200
        assert resp.get_json()["success"] is False, "bad TOTP must NOT report success"

        import app as app_module
        conn = app_module.db.get_connection()
        row = conn.execute("SELECT mfa_secret FROM users WHERE id = ?", (admin_id,)).fetchone()
        conn.close()
        assert row["mfa_secret"] is None, "failed verify must not write mfa_secret"

        # Valid code with spaces succeeds and stores encrypted ciphertext
        spaced_code = f"{valid_code[:3]} {valid_code[3:]}"
        resp = c.post("/api/verify-mfa", json={"token": spaced_code}, headers=headers)
        if not resp.get_json().get("success"):
            fresh = totp.now()
            resp = c.post("/api/verify-mfa", json={"token": f"{fresh[:3]} {fresh[3:]}"}, headers=headers)
        assert resp.get_json()["success"] is True

        conn = app_module.db.get_connection()
        stored = conn.execute("SELECT mfa_secret FROM users WHERE id = ?", (admin_id,)).fetchone()["mfa_secret"]
        conn.close()
        assert stored is not None
        assert stored != secret, "mfa_secret must be stored encrypted, not plaintext"


def test_permanent_delete_with_csrf_token():
    for c in _client():
        import app as app_module
        conn = app_module.db.get_connection()
        cur = conn.execute(
            "INSERT INTO plantations (number, name, date_created, is_deleted, date_deleted) "
            "VALUES ('B3-TEST', 'Delete Me', '21/10/2026', 1, '21/10/2026')"
        )
        pid = cur.lastrowid
        conn.commit()
        conn.close()

        with c.session_transaction() as sess:
            sess["user_id"] = _user_id_by_username("admin")

        token = _csrf_token(c, "/farms/deleted")

        resp = c.post(
            f"/plantations/{pid}/permanent-delete",
            data={"csrf_token": token},
            follow_redirects=True,
        )
        assert resp.status_code == 200, "permanent delete with token must not 400"

        conn = app_module.db.get_connection()
        remaining = conn.execute(
            "SELECT COUNT(*) AS n FROM plantations WHERE id = ?", (pid,)
        ).fetchone()["n"]
        conn.close()
        assert remaining == 0, "plantation must be hard-deleted"


# --- P0/P1/P2 security & regression tests ---

def test_rbac_farmer_gets_403_on_delete_restore_and_audit():
    for c in _client():
        import app as app_module
        from database import Crop, PestLogFolder, PestLogEntry, Report

        # Seed records in throwaway DB
        conn = app_module.db.get_connection()
        pid = conn.execute(
            "INSERT INTO plantations (number, name, date_created, is_deleted) "
            "VALUES ('F01', 'Alpha Farm', '01/01/2026', 0)"
        ).lastrowid
        del_pid = conn.execute(
            "INSERT INTO plantations (number, name, date_created, is_deleted, date_deleted) "
            "VALUES ('F02', 'Deleted Farm', '01/01/2026', 1, '02/01/2026')"
        ).lastrowid
        conn.commit()
        conn.close()

        Crop.create("Cherry Tomato", "Vegetable", "test")
        cid = Crop.get_all_with_stages()[0]["id"]

        folder = PestLogFolder(number="01", name="Test Folder").save()
        PestLogEntry(
            folder_id=folder.id,
            plantation=1,
            plant_name="Tomato",
            issue="Aphids",
            remarks="Leaf curl",
            staff_name="Farmer John",
        ).save()
        eid = PestLogEntry.get_by_folder(folder.id)[0].id

        Report(staff_name="System Admin", category="H", description="Lens dusty", remarks="").save()
        rid = Report.get_all()[0].id

        # Log in as farmer (non-admin)
        farmer_id = _user_id_by_username("john")
        with c.session_transaction() as sess:
            sess["user_id"] = farmer_id

        csrf = _csrf_token(c, "/dashboard")
        headers = {"X-CSRFToken": csrf}

        assert c.post("/api/farms/bulk-delete", json={"ids": [pid]}, headers=headers).status_code == 403
        assert c.post(f"/plantations/{pid}/delete", data={"csrf_token": csrf}).status_code == 403
        assert c.post(f"/plantations/{del_pid}/permanent-delete", data={"csrf_token": csrf}).status_code == 403
        assert c.post(f"/plantations/{del_pid}/restore", data={"csrf_token": csrf}).status_code == 403
        assert c.post(f"/reports/delete/{rid}", data={"csrf_token": csrf}).status_code == 403
        assert c.delete(f"/api/crops/{cid}", headers=headers).status_code == 403
        assert c.post(f"/pest-logs/folder/{folder.id}/delete", headers=headers).status_code == 403
        assert c.post(f"/pest-logs/entry/{eid}/delete", headers=headers).status_code == 403
        assert c.get("/api/admin/audit").status_code == 403

        # Admin can still access /api/admin/audit
        with c.session_transaction() as sess:
            sess["user_id"] = _user_id_by_username("admin")
        audit_resp = c.get("/api/admin/audit")
        assert audit_resp.status_code == 200
        assert "users" in audit_resp.get_json()


def test_ai_profiles_get_returns_200_list():
    for c in _client():
        with c.session_transaction() as sess:
            sess["user_id"] = _user_id_by_username("admin")

        resp = c.get("/api/ai-profiles")
        assert resp.status_code == 200
        data = resp.get_json()
        assert isinstance(data, list) and len(data) >= 1
        assert "crop_name" in data[0]


def test_maintenance_returns_200_with_decrypted_incident():
    for c in _client():
        import app as app_module
        from database import IncidentLog

        conn = app_module.db.get_connection()
        pid = conn.execute(
            "INSERT INTO plantations (number, name, date_created) VALUES ('M01', 'North Greenhouse', '01/01/2026')"
        ).lastrowid
        conn.commit()
        conn.close()

        IncidentLog(
            plantation_id=pid,
            issue="Drip line pressure drop",
            category="Irrigation",
            severity="High",
            reporter_name="System Admin",
            remarks="Valve B3 leaking",
        ).save()

        with c.session_transaction() as sess:
            sess["user_id"] = _user_id_by_username("admin")

        resp = c.get("/maintenance")
        assert resp.status_code == 200
        html = resp.data.decode("utf-8", "replace")
        assert "North Greenhouse" in html
        assert "Drip line pressure drop" in html
        assert "Valve B3 leaking" in html
        assert "gAAAAA" not in html


def test_reports_xss_sanitized_and_escaped():
    for c in _client():
        from database import Report

        with c.session_transaction() as sess:
            sess["user_id"] = _user_id_by_username("admin")

        # Insert raw malicious payload directly to test read-time defense-in-depth too
        Report(
            staff_name="System Admin",
            category="S",
            description='<p><strong>Sensor</strong> alert <script>alert("xss")</script><img src=x onerror="alert(2)"></p>',
            remarks='<script>alert("remarks")</script><svg onload=alert(3)>',
        ).save()

        resp = c.get("/reports")
        assert resp.status_code == 200
        html = resp.data.decode("utf-8", "replace")
        assert "<script>alert(" not in html
        assert "onerror=" not in html
        assert "<svg" not in html
        assert "<img src=x" not in html
        assert "<strong>Sensor</strong> alert" in html
        assert "&lt;script&gt;alert(&#34;remarks&#34;)&lt;/script&gt;" in html
        assert "&lt;svg onload=alert(3)&gt;" in html


def test_csp_allows_active_cdns_and_loads_crop_utils():
    for c in _client():
        with c.session_transaction() as sess:
            sess["user_id"] = _user_id_by_username("admin")

        resp = c.get("/dashboard")
        assert resp.status_code == 200
        csp = resp.headers.get("Content-Security-Policy", "")
        assert "https://cdn.jsdelivr.net" in csp
        assert "https://cdn.quilljs.com" in csp
        assert "https://unpkg.com" in csp
        html = resp.data.decode("utf-8", "replace")
        assert "js/crop-utils.js" in html


def test_bulk_delete_guards_empty_ids_and_missing_objects_404():
    for c in _client():
        with c.session_transaction() as sess:
            sess["user_id"] = _user_id_by_username("admin")

        csrf = _csrf_token(c, "/dashboard")
        headers = {"X-CSRFToken": csrf}

        assert c.post("/api/farms/bulk-delete", json={"ids": []}, headers=headers).status_code == 400
        assert c.post("/api/farms/bulk-delete", json={"ids": ["bad", -1, True]}, headers=headers).status_code == 400
        assert c.get("/pest-logs/entry/99999").status_code == 404
        assert c.get("/reports/update/99999").status_code == 404
        assert c.get("/api/farms/99999/zones").status_code == 404
        assert c.post("/plantation/99999/log/add", data={"csrf_token": csrf}).status_code == 404


def test_switch_role_rate_limited_and_crop_view_isolated():
    for c in _client():
        from database import Crop

        with c.session_transaction() as sess:
            sess["user_id"] = _user_id_by_username("admin")

        # Verify /crop_view reads from isolated throwaway DB (not hardcoded plantations.db)
        Crop.create("Isolated Test Crop", "Vegetable", "test-only")
        crop_resp = c.get("/crop_view")
        assert crop_resp.status_code == 200
        assert b"Isolated Test Crop" in crop_resp.data

        # Verify switch_role enforces login_allowed() lockout on 11th failed attempt
        csrf = _csrf_token(c, "/dashboard")
        headers = {"X-CSRFToken": csrf}
        for _ in range(10):
            r = c.post(
                "/api/switch_role",
                json={"username": "john", "password": "wrong-password"},
                headers=headers,
            )
            assert r.status_code == 200
            assert r.get_json()["success"] is False

        r11 = c.post(
            "/api/switch_role",
            json={"username": "john", "password": "wrong-password"},
            headers=headers,
        )
        assert r11.status_code == 429
