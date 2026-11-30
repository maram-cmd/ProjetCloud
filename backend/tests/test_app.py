"""Unit tests for the Flask API.

The database is replaced by a fake (unittest.mock), so these tests run
without Docker and without MariaDB:

    cd backend
    python -m venv .venv && . .venv/bin/activate
    pip install -r requirements-dev.txt
    pytest -v
"""
from unittest.mock import MagicMock

import mysql.connector
import pytest

import app as app_module


@pytest.fixture
def client():
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as client:
        yield client


@pytest.fixture
def db(monkeypatch):
    """Replace get_db_connection() with a fake connection and return its cursor."""
    cursor = MagicMock()
    conn = MagicMock()
    conn.cursor.return_value = cursor
    monkeypatch.setattr(app_module, "get_db_connection", lambda: conn)
    cursor.conn = conn   # so tests can check commit() / close()
    return cursor


@pytest.fixture
def db_down(monkeypatch):
    """Make every database connection fail, like when MariaDB is stopped."""
    def fail():
        raise mysql.connector.Error("Can't connect to MySQL server on 'db:3306'")
    monkeypatch.setattr(app_module, "get_db_connection", fail)


# ---------- Health ----------

def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "service": "backend"}


# ---------- validate_name ----------

@pytest.mark.parametrize("data, expected", [
    ({"name": "Alice"}, ("Alice", None)),
    ({"name": "  Bob  "}, ("Bob", None)),                       # spaces removed
    ({"name": "x" * 100}, ("x" * 100, None)),                   # max length is OK
    ({}, (None, "The field 'name' is required.")),
    ([], (None, "The field 'name' is required.")),              # not an object
    ({"name": 42}, (None, "The field 'name' must be text.")),
    ({"name": None}, (None, "The field 'name' must be text.")),
    ({"name": "   "}, (None, "The name cannot be empty.")),
    ({"name": "x" * 101}, (None, "The name must be at most 100 characters.")),
])
def test_validate_name(data, expected):
    assert app_module.validate_name(data) == expected


# ---------- GET /api/students ----------

def test_list_students(client, db):
    db.fetchall.return_value = [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}]
    response = client.get("/api/students")
    assert response.status_code == 200
    assert response.get_json() == {
        "count": 2,
        "students": [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}],
    }
    db.conn.close.assert_called_once()


def test_list_students_db_down(client, db_down):
    response = client.get("/api/students")
    assert response.status_code == 503
    # The real error is logged, never sent to the client
    assert response.get_json() == {"error": "Database unavailable"}


# ---------- POST /api/students ----------

def test_create_student(client, db):
    db.lastrowid = 7
    response = client.post("/api/students", json={"name": "  Alice Martin "})
    assert response.status_code == 201
    assert response.get_json() == {"id": 7, "name": "Alice Martin"}
    # Parameterized query: the name is passed separately, never put into the SQL text
    db.execute.assert_called_once_with("INSERT INTO students (name) VALUES (%s)", ("Alice Martin",))
    db.conn.commit.assert_called_once()
    db.conn.close.assert_called_once()


def test_create_student_sql_injection_is_stored_as_text(client, db):
    db.lastrowid = 8
    evil = "Robert'); DROP TABLE students;--"
    response = client.post("/api/students", json={"name": evil})
    assert response.status_code == 201
    db.execute.assert_called_once_with("INSERT INTO students (name) VALUES (%s)", (evil,))


def test_create_student_invalid_name(client, db):
    response = client.post("/api/students", json={"name": ""})
    assert response.status_code == 400
    assert response.get_json() == {"error": "The name cannot be empty."}
    db.execute.assert_not_called()


def test_create_student_not_json(client, db):
    response = client.post("/api/students", data="name=Alice",
                           content_type="application/x-www-form-urlencoded")
    assert response.status_code == 415
    db.execute.assert_not_called()


def test_create_student_bad_json(client, db):
    response = client.post("/api/students", data="{not json",
                           content_type="application/json")
    assert response.status_code == 400
    assert response.get_json() == {"error": "The request body is not valid JSON."}


def test_create_student_body_too_large(client, db):
    response = client.post("/api/students", json={"name": "x" * 20_000})
    assert response.status_code == 413
    assert response.get_json() == {"error": "Request body too large."}


def test_create_student_db_down(client, db_down):
    response = client.post("/api/students", json={"name": "Alice"})
    assert response.status_code == 503


# ---------- PUT /api/students/<id> ----------

def test_update_student(client, db):
    db.fetchone.return_value = (3,)          # the student exists
    response = client.put("/api/students/3", json={"name": " Alice Dupont "})
    assert response.status_code == 200
    assert response.get_json() == {"id": 3, "name": "Alice Dupont"}
    db.execute.assert_any_call("UPDATE students SET name = %s WHERE id = %s", ("Alice Dupont", 3))
    db.conn.commit.assert_called_once()
    db.conn.close.assert_called_once()


def test_update_student_same_name_is_not_404(client, db):
    # MariaDB reports 0 changed rows when the name does not change;
    # the API must still answer 200 because the student exists.
    db.fetchone.return_value = (3,)
    db.rowcount = 0
    response = client.put("/api/students/3", json={"name": "Same"})
    assert response.status_code == 200


def test_update_student_not_found(client, db):
    db.fetchone.return_value = None
    response = client.put("/api/students/999", json={"name": "Nobody"})
    assert response.status_code == 404
    assert response.get_json() == {"error": "Student 999 does not exist."}
    db.conn.commit.assert_not_called()


def test_update_student_invalid_name(client, db):
    response = client.put("/api/students/3", json={"name": "x" * 101})
    assert response.status_code == 400
    db.execute.assert_not_called()


def test_update_student_not_json(client, db):
    response = client.put("/api/students/3", data="Alice", content_type="text/plain")
    assert response.status_code == 415


def test_update_student_db_down(client, db_down):
    response = client.put("/api/students/3", json={"name": "Alice"})
    assert response.status_code == 503


# ---------- DELETE /api/students/<id> ----------

def test_delete_student(client, db):
    db.rowcount = 1
    response = client.delete("/api/students/5")
    assert response.status_code == 200
    assert response.get_json() == {"message": "Student 5 deleted.", "id": 5}
    db.execute.assert_called_once_with("DELETE FROM students WHERE id = %s", (5,))
    db.conn.commit.assert_called_once()


def test_delete_student_not_found(client, db):
    db.rowcount = 0
    response = client.delete("/api/students/999")
    assert response.status_code == 404
    assert response.get_json() == {"error": "Student 999 does not exist."}


def test_delete_student_db_down(client, db_down):
    response = client.delete("/api/students/5")
    assert response.status_code == 503


# ---------- Routing errors are JSON too ----------

def test_non_integer_id_is_404_json(client):
    response = client.delete("/api/students/abc")
    assert response.status_code == 404
    assert response.get_json() == {"error": "Not found."}


def test_wrong_method_is_405_json(client):
    response = client.patch("/api/students")
    assert response.status_code == 405
    assert response.get_json() == {"error": "Method not allowed."}
