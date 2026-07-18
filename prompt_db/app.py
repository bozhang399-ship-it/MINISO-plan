from __future__ import annotations

import argparse
import json
import mimetypes
import sqlite3
from contextlib import closing
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

if __package__:
    from .project_prompt_cards import seed_project_prompt_cards
else:
    from project_prompt_cards import seed_project_prompt_cards

APP_DIR = Path(__file__).resolve().parent
WEB_DIR = APP_DIR / "web"
DB_PATH = APP_DIR / "prompt_assets.sqlite"
SCHEMA_PATH = APP_DIR / "schema.sql"
MAX_JSON_BODY_BYTES = 1_000_000


def dict_rows(cursor: sqlite3.Cursor) -> list[dict]:
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    with SCHEMA_PATH.open("r", encoding="utf-8") as schema:
        conn.executescript(schema.read())
    seed_project_prompt_cards(conn)
    conn.commit()
    return conn


def parse_bool(value: str | None) -> bool | None:
    if value is None or value == "":
        return None
    return value.lower() in {"1", "true", "yes", "on"}


def parse_json_boolean(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true"}:
            return True
        if normalized in {"0", "false"}:
            return False
    raise ValueError("favorite must be a boolean, 0 or 1, or 'true'/'false'")


def parse_rating(value: object) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("rating must be an integer from 1 to 5")
    if isinstance(value, int):
        rating = value
    elif isinstance(value, str) and value.strip().isdigit():
        rating = int(value.strip())
    else:
        raise ValueError("rating must be an integer from 1 to 5")
    if rating == 0:
        return None
    if not 1 <= rating <= 5:
        raise ValueError("rating must be an integer from 1 to 5")
    return rating


def sanitize_limit(value: str | None, default: int = 40, maximum: int = 200) -> int:
    try:
        parsed = int(value or default)
    except ValueError:
        return default
    return max(1, min(parsed, maximum))


def sanitize_offset(value: str | None) -> int:
    try:
        parsed = int(value or 0)
    except ValueError:
        return 0
    return max(0, parsed)


def fts_query(raw: str) -> str:
    terms = [term.strip().replace('"', " ") for term in raw.split() if term.strip()]
    if not terms:
        return ""
    return " OR ".join(f'"{term}"' for term in terms)


class PromptDbHandler(BaseHTTPRequestHandler):
    server_version = "PromptDb/1.0"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/project-prompts/facets":
            self.handle_project_prompt_facets()
            return
        if parsed.path == "/api/project-prompts":
            self.handle_project_prompts(parse_qs(parsed.query))
            return
        if parsed.path.startswith("/api/project-prompts/"):
            self.handle_project_prompt_detail(parsed.path)
            return
        if parsed.path == "/api/facets":
            self.handle_facets()
            return
        if parsed.path == "/api/assets":
            self.handle_assets(parse_qs(parsed.query))
            return
        if parsed.path.startswith("/api/assets/"):
            self.handle_asset_detail(parsed.path)
            return
        self.handle_static(parsed.path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path.endswith("/personal") and parsed.path.startswith("/api/project-prompts/"):
                self.handle_update_project_prompt_personal(parsed.path)
                return
            if parsed.path.endswith("/view") and parsed.path.startswith("/api/project-prompts/"):
                self.handle_mark_project_prompt_viewed(parsed.path)
                return
            if parsed.path.endswith("/personal") and parsed.path.startswith("/api/assets/"):
                self.handle_update_personal(parsed.path)
                return
            if parsed.path.endswith("/view") and parsed.path.startswith("/api/assets/"):
                self.handle_mark_viewed(parsed.path)
                return
            self.send_error(HTTPStatus.NOT_FOUND)
        except ValueError as error:
            self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)

    def log_message(self, format: str, *args: object) -> None:
        return

    def send_json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def read_json(self) -> dict:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return {}
        if not raw_length.isdecimal():
            raise ValueError("Content-Length must be a non-negative integer")
        length = int(raw_length)
        if length > MAX_JSON_BODY_BYTES:
            raise ValueError("JSON request body is too large")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError("JSON request body is incomplete")
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("JSON request body must be UTF-8") from error
        try:
            payload = json.loads(decoded)
        except json.JSONDecodeError as error:
            raise ValueError("JSON request body is malformed") from error
        if not isinstance(payload, dict):
            raise ValueError("JSON request body must be an object")
        return payload

    def asset_id_from_path(self, path: str, suffix: str = "") -> int | None:
        trimmed = path.removeprefix("/api/assets/")
        if suffix and trimmed.endswith(suffix):
            trimmed = trimmed[: -len(suffix)]
        try:
            return int(unquote(trimmed).strip("/"))
        except ValueError:
            return None

    def project_prompt_slug_from_path(self, path: str, suffix: str = "") -> str | None:
        trimmed = path.removeprefix("/api/project-prompts/")
        if suffix and trimmed.endswith(suffix):
            trimmed = trimmed[: -len(suffix)]
        slug = unquote(trimmed).strip("/")
        if not slug or "/" in slug:
            return None
        return slug

    def handle_static(self, path: str) -> None:
        if path in {"", "/"}:
            target = WEB_DIR / "index.html"
        else:
            relative = Path(unquote(path.lstrip("/")))
            target = (WEB_DIR / relative).resolve()
            if not str(target).startswith(str(WEB_DIR.resolve())):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
        if not target.exists() or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content = target.read_bytes()
        mime_type, _ = mimetypes.guess_type(target.name)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime_type or "application/octet-stream")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def handle_facets(self) -> None:
        with closing(connect()) as conn:
            payload = {
                "types": dict_rows(conn.execute(
                    "SELECT asset_type AS value, COUNT(*) AS count FROM prompt_assets GROUP BY asset_type ORDER BY count DESC"
                )),
                "versions": dict_rows(conn.execute(
                    "SELECT version AS value, COUNT(*) AS count FROM prompt_assets GROUP BY version ORDER BY version"
                )),
                "categories": dict_rows(conn.execute(
                    "SELECT category AS value, COUNT(*) AS count FROM prompt_assets GROUP BY category ORDER BY count DESC, value LIMIT 80"
                )),
            }
        self.send_json(payload)

    def handle_project_prompt_facets(self) -> None:
        with closing(connect()) as conn:
            payload = {
                "topics": dict_rows(conn.execute(
                    """
                    SELECT topic AS value, COUNT(*) AS count
                    FROM project_prompt_cards
                    GROUP BY topic
                    ORDER BY MIN(sort_order), topic
                    """
                )),
            }
        self.send_json(payload)

    def handle_project_prompts(self, query: dict[str, list[str]]) -> None:
        topic = query.get("topic", [""])[0].strip()
        search = query.get("q", [""])[0].strip()
        favorite = parse_bool(query.get("favorite", [""])[0])
        limit = sanitize_limit(query.get("limit", [""])[0])
        offset = sanitize_offset(query.get("offset", [""])[0])

        where: list[str] = []
        params: list[object] = []
        if topic:
            where.append("c.topic = ?")
            params.append(topic)
        if search:
            like = f"%{search}%"
            where.append("(c.title LIKE ? OR c.summary LIKE ? OR c.use_case LIKE ? OR c.prompt_body LIKE ?)")
            params.extend((like, like, like, like))
        if favorite is not None:
            where.append("COALESCE(p.favorite, 0) = ?")
            params.append(1 if favorite else 0)

        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        with closing(connect()) as conn:
            total = conn.execute(
                f"""
                SELECT COUNT(*)
                FROM project_prompt_cards c
                LEFT JOIN project_prompt_personal p ON p.card_id = c.id
                {where_sql}
                """,
                params,
            ).fetchone()[0]
            rows = dict_rows(conn.execute(
                f"""
                SELECT c.slug, c.topic, c.title, c.summary, c.use_case,
                       COALESCE(p.favorite, 0) AS favorite, p.rating
                FROM project_prompt_cards c
                LEFT JOIN project_prompt_personal p ON p.card_id = c.id
                {where_sql}
                ORDER BY COALESCE(p.favorite, 0) DESC, c.sort_order, c.title COLLATE NOCASE
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ))
        self.send_json({"items": rows, "total": total, "limit": limit, "offset": offset})

    def handle_project_prompt_detail(self, path: str) -> None:
        slug = self.project_prompt_slug_from_path(path)
        if slug is None:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        with closing(connect()) as conn:
            cursor = conn.execute(
                """
                SELECT c.*, COALESCE(p.favorite, 0) AS favorite, p.rating, p.user_notes,
                       p.last_viewed_at, p.updated_at AS personal_updated_at
                FROM project_prompt_cards c
                LEFT JOIN project_prompt_personal p ON p.card_id = c.id
                WHERE c.slug = ?
                """,
                (slug,),
            )
            row = cursor.fetchone()
            if row is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            columns = [column[0] for column in cursor.description]
        self.send_json(dict(zip(columns, row)))

    def handle_update_project_prompt_personal(self, path: str) -> None:
        slug = self.project_prompt_slug_from_path(path, "/personal")
        if slug is None:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        payload = self.read_json()
        favorite = 1 if parse_json_boolean(payload.get("favorite", False)) else 0
        rating = parse_rating(payload.get("rating"))
        user_notes = str(payload.get("user_notes", ""))

        with closing(connect()) as conn:
            card = conn.execute("SELECT id FROM project_prompt_cards WHERE slug = ?", (slug,)).fetchone()
            if card is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            conn.execute(
                """
                INSERT INTO project_prompt_personal(card_id, favorite, rating, user_notes, updated_at)
                VALUES (?, ?, ?, ?, datetime('now'))
                ON CONFLICT(card_id) DO UPDATE SET
                    favorite = excluded.favorite,
                    rating = excluded.rating,
                    user_notes = excluded.user_notes,
                    updated_at = datetime('now')
                """,
                (card[0], favorite, rating, user_notes),
            )
            conn.commit()
        self.send_json({"ok": True})

    def handle_mark_project_prompt_viewed(self, path: str) -> None:
        slug = self.project_prompt_slug_from_path(path, "/view")
        if slug is None:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        with closing(connect()) as conn:
            card = conn.execute("SELECT id FROM project_prompt_cards WHERE slug = ?", (slug,)).fetchone()
            if card is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            conn.execute(
                """
                INSERT INTO project_prompt_personal(card_id, last_viewed_at, updated_at)
                VALUES (?, datetime('now'), datetime('now'))
                ON CONFLICT(card_id) DO UPDATE SET
                    last_viewed_at = datetime('now'),
                    updated_at = datetime('now')
                """,
                (card[0],),
            )
            conn.commit()
        self.send_json({"ok": True})

    def handle_assets(self, query: dict[str, list[str]]) -> None:
        search = query.get("q", [""])[0].strip()
        asset_type = query.get("type", [""])[0].strip()
        version = query.get("version", [""])[0].strip()
        category = query.get("category", [""])[0].strip()
        favorite = parse_bool(query.get("favorite", [""])[0])
        limit = sanitize_limit(query.get("limit", [""])[0])
        offset = sanitize_offset(query.get("offset", [""])[0])

        where = []
        params: list[object] = []
        join_fts = False
        if search:
            join_fts = True
            where.append("prompt_assets_fts MATCH ?")
            params.append(fts_query(search))
        if asset_type:
            where.append("a.asset_type = ?")
            params.append(asset_type)
        if version:
            where.append("a.version = ?")
            params.append(version)
        if category:
            where.append("a.category = ?")
            params.append(category)
        if favorite is not None:
            where.append("COALESCE(p.favorite, 0) = ?")
            params.append(1 if favorite else 0)

        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        fts_join = "JOIN prompt_assets_fts f ON f.rowid = a.id" if join_fts else ""
        order_sql = "ORDER BY bm25(f), a.title COLLATE NOCASE" if join_fts else "ORDER BY COALESCE(p.favorite, 0) DESC, a.updated_at DESC, a.title COLLATE NOCASE"

        sql = f"""
            SELECT
                a.id, a.title, a.asset_type, a.version, a.category, a.source_path,
                a.body_format, a.excerpt, a.size_bytes, a.line_count,
                COALESCE(p.favorite, 0) AS favorite, p.rating, p.user_notes, p.last_viewed_at,
                tr.zh_title, tr.zh_summary, tr.translator AS translation_source
            FROM prompt_assets a
            LEFT JOIN asset_personal p ON p.asset_id = a.id
            LEFT JOIN asset_translations tr ON tr.asset_id = a.id AND tr.language = 'zh-CN'
            {fts_join}
            {where_sql}
            {order_sql}
            LIMIT ? OFFSET ?
        """
        count_sql = f"""
            SELECT COUNT(*)
            FROM prompt_assets a
            LEFT JOIN asset_personal p ON p.asset_id = a.id
            {fts_join}
            {where_sql}
        """
        with connect() as conn:
            try:
                total = conn.execute(count_sql, params).fetchone()[0]
                rows = dict_rows(conn.execute(sql, [*params, limit, offset]))
            except sqlite3.OperationalError:
                like = f"%{search}%"
                fallback_where = [clause for clause in where if clause != "prompt_assets_fts MATCH ?"]
                fallback_params = params[1:] if search else params
                if search:
                    fallback_where.append("(a.title LIKE ? OR a.body LIKE ? OR a.source_path LIKE ?)")
                    fallback_params = [*fallback_params, like, like, like]
                fallback_sql_where = f"WHERE {' AND '.join(fallback_where)}" if fallback_where else ""
                total = conn.execute(
                    f"""
                    SELECT COUNT(*)
                    FROM prompt_assets a
                    LEFT JOIN asset_personal p ON p.asset_id = a.id
                    {fallback_sql_where}
                    """,
                    fallback_params,
                ).fetchone()[0]
                rows = dict_rows(conn.execute(
                    f"""
                    SELECT
                        a.id, a.title, a.asset_type, a.version, a.category, a.source_path,
                        a.body_format, a.excerpt, a.size_bytes, a.line_count,
                        COALESCE(p.favorite, 0) AS favorite, p.rating, p.user_notes, p.last_viewed_at,
                        tr.zh_title, tr.zh_summary, tr.translator AS translation_source
                    FROM prompt_assets a
                    LEFT JOIN asset_personal p ON p.asset_id = a.id
                    LEFT JOIN asset_translations tr ON tr.asset_id = a.id AND tr.language = 'zh-CN'
                    {fallback_sql_where}
                    ORDER BY COALESCE(p.favorite, 0) DESC, a.updated_at DESC, a.title COLLATE NOCASE
                    LIMIT ? OFFSET ?
                    """,
                    [*fallback_params, limit, offset],
                ))

        self.send_json({"items": rows, "total": total, "limit": limit, "offset": offset})

    def handle_asset_detail(self, path: str) -> None:
        asset_id = self.asset_id_from_path(path)
        if asset_id is None:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        with connect() as conn:
            row = conn.execute(
                """
                SELECT
                    a.*, COALESCE(p.favorite, 0) AS favorite, p.rating, p.user_notes, p.last_viewed_at,
                    tr.zh_title, tr.zh_summary, tr.zh_body, tr.glossary_notes,
                    tr.translator AS translation_source, tr.updated_at AS translation_updated_at
                FROM prompt_assets a
                LEFT JOIN asset_personal p ON p.asset_id = a.id
                LEFT JOIN asset_translations tr ON tr.asset_id = a.id AND tr.language = 'zh-CN'
                WHERE a.id = ?
                """,
                (asset_id,),
            ).fetchone()
            if not row:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            columns = [column[0] for column in conn.execute(
                """
                SELECT
                    a.*, COALESCE(p.favorite, 0) AS favorite, p.rating, p.user_notes, p.last_viewed_at,
                    tr.zh_title, tr.zh_summary, tr.zh_body, tr.glossary_notes,
                    tr.translator AS translation_source, tr.updated_at AS translation_updated_at
                FROM prompt_assets a
                LEFT JOIN asset_personal p ON p.asset_id = a.id
                LEFT JOIN asset_translations tr ON tr.asset_id = a.id AND tr.language = 'zh-CN'
                WHERE a.id = ?
                """,
                (asset_id,),
            ).description]
            tags = [
                item[0]
                for item in conn.execute(
                    """
                    SELECT t.name
                    FROM tags t
                    JOIN asset_tags at ON at.tag_id = t.id
                    WHERE at.asset_id = ?
                    ORDER BY t.name
                    """,
                    (asset_id,),
                ).fetchall()
            ]
        payload = dict(zip(columns, row))
        payload["tags"] = tags
        self.send_json(payload)

    def handle_update_personal(self, path: str) -> None:
        asset_id = self.asset_id_from_path(path, "/personal")
        if asset_id is None:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        payload = self.read_json()
        favorite = 1 if parse_json_boolean(payload.get("favorite", False)) else 0
        rating = payload.get("rating")
        if rating in {"", 0, "0"}:
            rating = None
        if rating is not None:
            rating = max(1, min(5, int(rating)))
        user_notes = str(payload.get("user_notes", ""))

        with connect() as conn:
            exists = conn.execute("SELECT 1 FROM prompt_assets WHERE id = ?", (asset_id,)).fetchone()
            if not exists:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            conn.execute(
                """
                INSERT INTO asset_personal(asset_id, favorite, rating, user_notes, updated_at)
                VALUES (?, ?, ?, ?, datetime('now'))
                ON CONFLICT(asset_id) DO UPDATE SET
                    favorite = excluded.favorite,
                    rating = excluded.rating,
                    user_notes = excluded.user_notes,
                    updated_at = datetime('now')
                """,
                (asset_id, favorite, rating, user_notes),
            )
            conn.commit()
        self.send_json({"ok": True})

    def handle_mark_viewed(self, path: str) -> None:
        asset_id = self.asset_id_from_path(path, "/view")
        if asset_id is None:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        with connect() as conn:
            exists = conn.execute("SELECT 1 FROM prompt_assets WHERE id = ?", (asset_id,)).fetchone()
            if not exists:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            conn.execute(
                """
                INSERT INTO asset_personal(asset_id, last_viewed_at, updated_at)
                VALUES (?, datetime('now'), datetime('now'))
                ON CONFLICT(asset_id) DO UPDATE SET
                    last_viewed_at = datetime('now'),
                    updated_at = datetime('now')
                """,
                (asset_id,),
            )
            conn.commit()
        self.send_json({"ok": True})


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local prompt database web UI.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    with connect():
        pass
    server = ThreadingHTTPServer((args.host, args.port), PromptDbHandler)
    print(f"Prompt DB UI running at http://{args.host}:{args.port}/")
    server.serve_forever()


if __name__ == "__main__":
    main()
