-- schema for harness state, sqlite + postgres friendly
-- this file is the source of truth, keep it in sync with docs/DATA_SCHEMA.md

-- table of projects
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    root_path TEXT NOT NULL UNIQUE,
    default_branch VARCHAR(100) DEFAULT 'main',
    settings_json TEXT DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- table of model providers (hermes-style)
CREATE TABLE IF NOT EXISTS providers (
    id TEXT PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    base_url TEXT NOT NULL,
    protocol_type VARCHAR(50) NOT NULL CHECK (protocol_type IN ('openai', 'anthropic', 'ollama')),
    api_key_encrypted TEXT,
    max_concurrency INTEGER DEFAULT 3 CHECK (max_concurrency > 0),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- catalog of models per provider
CREATE TABLE IF NOT EXISTS models (
    id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    model_identifier VARCHAR(150) NOT NULL,
    context_window INTEGER DEFAULT 128000,
    supports_tools BOOLEAN DEFAULT TRUE,
    is_discovered BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(provider_id, model_identifier)
);

-- table of tasks and project initiatives
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title VARCHAR(255) NOT NULL,
    status VARCHAR(50) NOT NULL CHECK (status IN (
        'CLARIFYING', 'READY_TO_RUN', 'IN_SANDBOX', 'REVIEW_PENDING', 'CHANGES_REQUESTED', 'MERGED', 'REJECTED'
    )),
    branch_name VARCHAR(150) NOT NULL,
    worktree_path TEXT,
    spec_markdown TEXT,
    task_tree_json TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP
);

-- step-by-step questions of the adaptive interview
CREATE TABLE IF NOT EXISTS clarification_questions (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    step_index INTEGER NOT NULL,
    question_text TEXT NOT NULL,
    reasoning TEXT,
    options_json TEXT,
    user_answer TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    answered_at TIMESTAMP,
    UNIQUE(task_id, step_index)
);

-- local pull requests (git-bus)
CREATE TABLE IF NOT EXISTS pull_requests (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE CASCADE,
    source_branch VARCHAR(150) NOT NULL,
    target_branch VARCHAR(150) DEFAULT 'main',
    diff_stat TEXT,
    reviewer_verdict VARCHAR(50) CHECK (reviewer_verdict IN ('PENDING', 'APPROVED', 'CHANGES_REQUESTED')),
    reviewer_critique TEXT,
    reviewed_commit_sha VARCHAR(40),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    merged_at TIMESTAMP
);

-- metrics of agent runs and token usage
CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    model_id TEXT REFERENCES models(id) ON DELETE SET NULL,
    agent_role VARCHAR(50) NOT NULL CHECK (agent_role IN ('WORKER', 'REVIEWER', 'CLARIFIER')),
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    duration_ms INTEGER DEFAULT 0,
    exit_code INTEGER DEFAULT 0,
    status VARCHAR(50) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- append-only public execution timeline; payloads contain metadata, never prompts or secrets
CREATE TABLE IF NOT EXISTS execution_events (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    node_id VARCHAR(100),
    event_type VARCHAR(50) NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- per-node worker progress, resume skips DONE nodes on reruns
CREATE TABLE IF NOT EXISTS worker_progress (
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    node_id VARCHAR(100) NOT NULL,
    sha VARCHAR(40) NOT NULL DEFAULT '',
    status VARCHAR(50) NOT NULL DEFAULT 'DONE',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (task_id, node_id)
);

-- security and change audit log
CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    entity_name VARCHAR(50) NOT NULL,
    entity_id TEXT NOT NULL,
    action_type VARCHAR(50) NOT NULL,
    actor VARCHAR(50) NOT NULL,
    details_json TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- dialog memory: every model turn and tool call, searchable via fts5 (sqlite only)
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL DEFAULT '',
    agent_role VARCHAR(50) NOT NULL DEFAULT 'WORKER',
    role VARCHAR(20) NOT NULL CHECK (role IN ('system', 'user', 'assistant', 'tool')),
    content TEXT NOT NULL,
    tool_name VARCHAR(100),
    tokens INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_messages_task ON messages(task_id, id);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);

CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    content, tool_name, content='messages', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, content, tool_name) VALUES (new.id, new.content, new.tool_name);
END;
CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, content, tool_name) VALUES ('delete', old.id, old.content, old.tool_name);
END;

-- indexes for fast lookups
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_clarification_task ON clarification_questions(task_id);
CREATE INDEX IF NOT EXISTS idx_agent_runs_task ON agent_runs(task_id);
CREATE INDEX IF NOT EXISTS idx_execution_events_task ON execution_events(task_id, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at);

-- view for token spend per project (handy for the diploma)
CREATE VIEW IF NOT EXISTS view_project_resource_usage AS
SELECT
    p.id AS project_id,
    p.name AS project_name,
    COUNT(DISTINCT t.id) AS total_tasks,
    COUNT(DISTINCT pr.id) AS total_prs,
    COALESCE(SUM(ar.prompt_tokens), 0) AS total_prompt_tokens,
    COALESCE(SUM(ar.completion_tokens), 0) AS total_completion_tokens,
    COALESCE(SUM(ar.duration_ms) / 1000.0, 0) AS total_runtime_seconds
FROM projects p
LEFT JOIN tasks t ON t.project_id = p.id
LEFT JOIN pull_requests pr ON pr.task_id = t.id
LEFT JOIN agent_runs ar ON ar.task_id = t.id
GROUP BY p.id, p.name;
