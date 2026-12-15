import hmac
import hashlib
import json
import os
import re
import secrets
import sqlite3
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, g, jsonify, request, send_file, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "hash-password":
    import getpass
    password = getpass.getpass("Password: ")
    if len(password) < 16:
        sys.exit("Use a password of at least 16 characters.")
    if password != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    print(generate_password_hash(password))
    sys.exit(0)

DATA = Path(os.environ.get("DATA_DIR", "data")).resolve()
SECRET = os.environ.get("SECRET_KEY", "")
PASSWORD_HASH = os.environ.get("PASSWORD_HASH", "")
PAGES_ORIGIN = os.environ.get("PAGES_ORIGIN", "").rstrip("/")
if len(SECRET) < 32 or not PASSWORD_HASH.startswith(("scrypt:", "pbkdf2:")):
    raise RuntimeError("Set a SECRET_KEY of at least 32 characters and a PASSWORD_HASH.")
if PAGES_ORIGIN:
    origin = urlsplit(PAGES_ORIGIN)
    if (origin.scheme != "https" or not origin.hostname or origin.username or origin.password
            or origin.path or origin.query or origin.fragment):
        raise RuntimeError("PAGES_ORIGIN must be an HTTPS origin without a path.")

DATA.mkdir(parents=True, exist_ok=True)
(DATA / "files").mkdir(exist_ok=True)
app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config.update(
    SECRET_KEY=SECRET,
    MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_MB", "1024")) * 1024 * 1024,
    SESSION_COOKIE_SECURE=os.environ.get("INSECURE_LOCAL_HTTP") != "1",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Strict",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
)


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DATA / "app.sqlite3", timeout=30)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


def token_digest(token):
    return hmac.new(SECRET.encode("utf-8"), token.encode("utf-8"), hashlib.sha256).hexdigest()


with app.app_context():
    db().executescript("""
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS groups (
            id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
            name TEXT NOT NULL, UNIQUE(project_id, name)
        );
        CREATE TABLE IF NOT EXISTS files (
            id TEXT PRIMARY KEY, project_id INTEGER REFERENCES projects(id),
            group_id INTEGER REFERENCES groups(id), name TEXT NOT NULL,
            size INTEGER NOT NULL, created INTEGER NOT NULL,
            tags TEXT NOT NULL DEFAULT '[]', brand TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS login_failures (created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS api_tokens (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS download_tickets (
            digest TEXT PRIMARY KEY, file_id TEXT NOT NULL, expires INTEGER NOT NULL
        );
    """)
    db().commit()
    connection = db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        columns = {row["name"]: row for row in connection.execute("PRAGMA table_info(files)")}
        for name, default in (("tags", "'[]'"), ("brand", "''"), ("status", "''")):
            if name not in columns:
                connection.execute(f"ALTER TABLE files ADD COLUMN {name} TEXT NOT NULL DEFAULT {default}")
        if columns["project_id"]["notnull"]:
            connection.execute("""
                CREATE TABLE files_migrated (
                    id TEXT PRIMARY KEY, project_id INTEGER REFERENCES projects(id),
                    group_id INTEGER REFERENCES groups(id), name TEXT NOT NULL,
                    size INTEGER NOT NULL, created INTEGER NOT NULL,
                    tags TEXT NOT NULL DEFAULT '[]', brand TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT ''
                )
            """)
            connection.execute("""
                INSERT INTO files_migrated (id, project_id, group_id, name, size, created, tags, brand, status)
                SELECT id, project_id, group_id, name, size, created, tags, brand, status FROM files
            """)
            connection.execute("DROP TABLE files")
            connection.execute("ALTER TABLE files_migrated RENAME TO files")
        connection.commit()
    except Exception:
        connection.rollback()
        raise


@app.teardown_appcontext
def close_db(error):
    if "db" in g:
        g.db.close()


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    if PAGES_ORIGIN and request.headers.get("Origin") == PAGES_ORIGIN:
        response.headers["Access-Control-Allow-Origin"] = PAGES_ORIGIN
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response.headers.add("Vary", "Origin")
    return response


@app.errorhandler(HTTPException)
def handle_error(error):
    return jsonify(error=error.description), error.code


@app.errorhandler(sqlite3.IntegrityError)
def integrity_error(error):
    db().rollback()
    return jsonify(error="That name already exists or the selected location is invalid."), 400


@app.before_request
def protect():
    if request.path.startswith("/static/") or request.path == "/":
        return
    if request.method == "OPTIONS" and request.path.startswith("/api/"):
        if not PAGES_ORIGIN or request.headers.get("Origin") != PAGES_ORIGIN:
            abort(403)
        return "", 204
    if request.path.startswith("/api/download/") and request.method == "GET":
        return
    authorization = request.headers.get("Authorization", "")
    if authorization:
        if not PAGES_ORIGIN or request.headers.get("Origin") != PAGES_ORIGIN or not authorization.startswith("Bearer "):
            abort(401, "Please sign in.")
        token = authorization[7:]
        digest = token_digest(token)
        if not db().execute("SELECT 1 FROM api_tokens WHERE digest=? AND expires>?", (digest, int(time.time()))).fetchone():
            abort(401, "Session expired. Please sign in again.")
        g.api_token = digest
        return
    if request.path == "/api/login" and request.method == "POST" and PAGES_ORIGIN and request.headers.get("Origin") == PAGES_ORIGIN:
        if not request.is_json:
            abort(400, "Expected JSON.")
        return
    if request.path == "/api/session" and request.method == "GET":
        return
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        token = session.get("csrf", "")
        if not token or not hmac.compare_digest(token, request.headers.get("X-CSRF-Token", "")):
            abort(403, "Invalid request token. Refresh the page and try again.")
    if request.path != "/api/login" and not session.get("authenticated"):
        abort(401, "Please sign in.")


@app.get("/")
def index():
    return send_file(Path(__file__).parent / "index.html")


@app.get("/api/session")
def get_session():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return jsonify(authenticated=bool(session.get("authenticated")), csrf=session["csrf"])


@app.post("/api/login")
def login():
    if request.content_length is None or request.content_length > 4096:
        abort(413, "Sign-in request is too large.")
    password = (request.get_json(silent=True) or {}).get("password", "")
    if not isinstance(password, str) or len(password) > 1024:
        abort(400, "Invalid password.")
    now = int(time.time())
    connection = db()
    connection.execute("BEGIN IMMEDIATE")
    connection.execute("DELETE FROM login_failures WHERE created < ?", (now - 900,))
    if connection.execute("SELECT COUNT(*) FROM login_failures").fetchone()[0] >= 8:
        connection.commit()
        abort(429, "Too many sign-in attempts. Try again in 15 minutes.")
    if not check_password_hash(PASSWORD_HASH, password):
        connection.execute("INSERT INTO login_failures VALUES (?)", (now,))
        connection.commit()
        abort(401, "Incorrect password.")
    connection.execute("DELETE FROM login_failures")
    if PAGES_ORIGIN and request.headers.get("Origin") == PAGES_ORIGIN:
        token = secrets.token_urlsafe(32)
        connection.execute("DELETE FROM api_tokens WHERE expires<=?", (now,))
        connection.execute("INSERT INTO api_tokens VALUES (?, ?)",
                           (token_digest(token), now + 12 * 3600))
        connection.commit()
        return jsonify(token=token)
    connection.commit()
    session.clear()
    session["authenticated"] = True
    session.permanent = True
    session["csrf"] = secrets.token_urlsafe(32)
    return jsonify(csrf=session["csrf"])


@app.post("/api/logout")
def logout():
    if hasattr(g, "api_token"):
        db().execute("DELETE FROM api_tokens WHERE digest=?", (g.api_token,))
        db().commit()
    session.clear()
    return "", 204


def clean_name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120:
        abort(400, "Names must be between 1 and 120 characters.")
    return value.strip()


def validate_location(project_id, group_id):
    if project_id is not None and (type(project_id) is not int or not db().execute(
            "SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone()):
        abort(400, "Select a valid project.")
    if group_id is not None and (type(group_id) is not int or project_id is None or not db().execute(
            "SELECT 1 FROM groups WHERE id=? AND project_id=?", (group_id, project_id)).fetchone()):
        abort(400, "Select a group in this project.")


def clean_metadata(value, label):
    if not isinstance(value, str) or len(value.strip()) > 120:
        abort(400, f"{label} must be 120 characters or fewer.")
    return value.strip()


@app.get("/api/library")
def library():
    connection = db()
    files = []
    for row in connection.execute("SELECT * FROM files ORDER BY created DESC"):
        file = dict(row)
        file["tags"] = json.loads(file["tags"])
        files.append(file)
    return jsonify(
        projects=[dict(row) for row in connection.execute("SELECT * FROM projects ORDER BY name")],
        groups=[dict(row) for row in connection.execute("SELECT * FROM groups ORDER BY name")],
        files=files,
    )


@app.post("/api/projects")
def create_project():
    name = clean_name((request.get_json(silent=True) or {}).get("name"))
    cursor = db().execute("INSERT INTO projects (name) VALUES (?)", (name,))
    db().commit()
    return jsonify(id=cursor.lastrowid), 201


@app.post("/api/groups")
def create_group():
    body = request.get_json(silent=True) or {}
    name = clean_name(body.get("name"))
    project_id = body.get("project_id")
    if not isinstance(project_id, int) or not db().execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
        abort(400, "Select a valid project.")
    cursor = db().execute("INSERT INTO groups (project_id, name) VALUES (?, ?)", (project_id, name))
    db().commit()
    return jsonify(id=cursor.lastrowid), 201


@app.post("/api/files")
def upload():
    project_value = request.form.get("project_id")
    project_id = request.form.get("project_id", type=int) if project_value else None
    group_value = request.form.get("group_id")
    group_id = request.form.get("group_id", type=int) if group_value else None
    file = request.files.get("file")
    if project_value and project_id is None:
        abort(400, "Select a valid project.")
    if group_value and group_id is None:
        abort(400, "Select a group in this project.")
    validate_location(project_id, group_id)
    if not file or not file.filename:
        abort(400, "Select a file.")
    name = secure_filename(file.filename)[:240]
    if not name:
        abort(400, "Invalid filename.")
    file_id = uuid.uuid4().hex
    path = DATA / "files" / file_id
    try:
        file.save(path)
        size = path.stat().st_size
        db().execute("INSERT INTO files (id, project_id, group_id, name, size, created) VALUES (?, ?, ?, ?, ?, ?)",
                     (file_id, project_id, group_id, name, size, int(time.time())))
        db().commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return jsonify(id=file_id), 201


@app.route("/api/files/<file_id>", methods=["GET", "PATCH", "DELETE"])
def file_detail(file_id):
    if not re.fullmatch(r"[a-f0-9]{32}", file_id):
        abort(404)
    row = db().execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if row is None:
        abort(404)
    path = DATA / "files" / file_id
    if request.method == "GET":
        return send_file(path, mimetype="application/octet-stream", as_attachment=True,
                         download_name=row["name"], conditional=False)
    if request.method == "PATCH":
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not body or set(body) - {"project_id", "group_id", "tags", "brand", "status"}:
            abort(400, "Select valid file details.")
        project_id = body.get("project_id", row["project_id"])
        group_id = body.get("group_id", None if project_id != row["project_id"] else row["group_id"])
        validate_location(project_id, group_id)
        tags = body.get("tags", json.loads(row["tags"]))
        if not isinstance(tags, list) or len(tags) > 20:
            abort(400, "Use up to 20 tags.")
        tags = [clean_name(tag) for tag in tags]
        if any("," in tag for tag in tags) or len({tag.casefold() for tag in tags}) != len(tags):
            abort(400, "Tags must be unique and cannot contain commas.")
        brand = clean_metadata(body.get("brand", row["brand"]), "Brand")
        status = clean_metadata(body.get("status", row["status"]), "Status")
        db().execute("UPDATE files SET project_id=?, group_id=?, tags=?, brand=?, status=? WHERE id=?",
                     (project_id, group_id, json.dumps(tags, ensure_ascii=False), brand, status, file_id))
        db().commit()
        return "", 204
    # Keep metadata if unlink fails; never report success for a failed deletion.
    path.unlink()
    db().execute("DELETE FROM files WHERE id=?", (file_id,))
    db().commit()
    return "", 204


@app.post("/api/files/<file_id>/ticket")
def create_download_ticket(file_id):
    if not hasattr(g, "api_token"):
        abort(403)
    if not re.fullmatch(r"[a-f0-9]{32}", file_id) or not db().execute(
            "SELECT 1 FROM files WHERE id=?", (file_id,)).fetchone():
        abort(404)
    ticket = secrets.token_urlsafe(32)
    now = int(time.time())
    db().execute("DELETE FROM download_tickets WHERE expires<=?", (now,))
    db().execute("INSERT INTO download_tickets VALUES (?, ?, ?)",
                 (token_digest(ticket), file_id, now + 60))
    db().commit()
    return jsonify(ticket=ticket)


@app.get("/api/download/<ticket>")
def download_ticket(ticket):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", ticket):
        abort(404)
    digest = token_digest(ticket)
    connection = db()
    connection.execute("BEGIN IMMEDIATE")
    row = connection.execute(
        "SELECT files.* FROM download_tickets JOIN files ON files.id=download_tickets.file_id "
        "WHERE digest=? AND expires>?", (digest, int(time.time()))).fetchone()
    connection.execute("DELETE FROM download_tickets WHERE digest=?", (digest,))
    connection.commit()
    if row is None:
        abort(404)
    return send_file(DATA / "files" / row["id"], mimetype="application/octet-stream",
                     as_attachment=True, download_name=row["name"], conditional=False)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
