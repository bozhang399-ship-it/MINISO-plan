PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    commit_hash TEXT NOT NULL,
    imported_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(url, commit_hash)
);

CREATE TABLE IF NOT EXISTS prompt_assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    source_path TEXT NOT NULL,
    normalized_path TEXT NOT NULL,
    version TEXT,
    asset_type TEXT NOT NULL,
    category TEXT,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    body_format TEXT NOT NULL,
    json_metadata TEXT,
    excerpt TEXT,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    line_count INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(source_id, source_path)
);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS asset_tags (
    asset_id INTEGER NOT NULL REFERENCES prompt_assets(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (asset_id, tag_id)
);

CREATE TABLE IF NOT EXISTS import_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT,
    asset_count INTEGER NOT NULL DEFAULT 0,
    note TEXT
);

CREATE TABLE IF NOT EXISTS asset_personal (
    asset_id INTEGER PRIMARY KEY REFERENCES prompt_assets(id) ON DELETE CASCADE,
    favorite INTEGER NOT NULL DEFAULT 0 CHECK (favorite IN (0, 1)),
    rating INTEGER CHECK (rating BETWEEN 1 AND 5),
    user_notes TEXT NOT NULL DEFAULT '',
    last_viewed_at TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS asset_translations (
    asset_id INTEGER NOT NULL REFERENCES prompt_assets(id) ON DELETE CASCADE,
    language TEXT NOT NULL DEFAULT 'zh-CN',
    zh_title TEXT,
    zh_summary TEXT,
    zh_body TEXT,
    glossary_notes TEXT,
    translator TEXT NOT NULL DEFAULT 'local-rule',
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (asset_id, language)
);

CREATE VIRTUAL TABLE IF NOT EXISTS prompt_assets_fts USING fts5(
    title,
    body,
    category,
    source_path,
    content='prompt_assets',
    content_rowid='id'
);

CREATE TRIGGER IF NOT EXISTS prompt_assets_ai AFTER INSERT ON prompt_assets BEGIN
    INSERT INTO prompt_assets_fts(rowid, title, body, category, source_path)
    VALUES (new.id, new.title, new.body, new.category, new.source_path);
END;

CREATE TRIGGER IF NOT EXISTS prompt_assets_ad AFTER DELETE ON prompt_assets BEGIN
    INSERT INTO prompt_assets_fts(prompt_assets_fts, rowid, title, body, category, source_path)
    VALUES ('delete', old.id, old.title, old.body, old.category, old.source_path);
END;

CREATE TRIGGER IF NOT EXISTS prompt_assets_au AFTER UPDATE ON prompt_assets BEGIN
    INSERT INTO prompt_assets_fts(prompt_assets_fts, rowid, title, body, category, source_path)
    VALUES ('delete', old.id, old.title, old.body, old.category, old.source_path);
    INSERT INTO prompt_assets_fts(rowid, title, body, category, source_path)
    VALUES (new.id, new.title, new.body, new.category, new.source_path);
END;

CREATE INDEX IF NOT EXISTS idx_prompt_assets_type ON prompt_assets(asset_type);
CREATE INDEX IF NOT EXISTS idx_prompt_assets_version ON prompt_assets(version);
CREATE INDEX IF NOT EXISTS idx_prompt_assets_category ON prompt_assets(category);
CREATE INDEX IF NOT EXISTS idx_prompt_assets_sha256 ON prompt_assets(sha256);
CREATE INDEX IF NOT EXISTS idx_asset_personal_favorite ON asset_personal(favorite);
CREATE INDEX IF NOT EXISTS idx_asset_translations_language ON asset_translations(language);

CREATE TABLE IF NOT EXISTS project_prompt_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    topic TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    use_case TEXT NOT NULL,
    input_template TEXT NOT NULL,
    prompt_body TEXT NOT NULL,
    expected_output TEXT NOT NULL,
    quality_checks TEXT NOT NULL,
    source_materials TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS project_prompt_personal (
    card_id INTEGER PRIMARY KEY REFERENCES project_prompt_cards(id) ON DELETE CASCADE,
    favorite INTEGER NOT NULL DEFAULT 0 CHECK (favorite IN (0, 1)),
    rating INTEGER CHECK (rating BETWEEN 1 AND 5),
    user_notes TEXT NOT NULL DEFAULT '',
    last_viewed_at TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_project_prompt_cards_topic ON project_prompt_cards(topic);
