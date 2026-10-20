# Схема базы данных и модель хранения (DATA_SCHEMA)

> Документ регламентирует структуру данных системы в соответствии с требованиями третьей нормальной формы (3НФ), принципами реляционной целостности и профессионального модуля **ПМ.11** («Разработка, администрирование и защита баз данных»).

---

## 1. Концептуальная диаграмма сущностей (ERD)

```mermaid
erDiagram
    PROJECTS ||--o{ TASKS : contains
    PROVIDERS ||--o{ MODELS : offers
    TASKS ||--o{ CLARIFICATION_QUESTIONS : clarifies
    TASKS ||--o{ AGENT_RUNS : executes
    TASKS ||--o| PULL_REQUESTS : generates
    MODELS ||--o{ AGENT_RUNS : powers
    TASKS ||--o{ AUDIT_LOGS : logs

    PROJECTS {
        uuid id PK
        string name
        string root_path
        string default_branch
        datetime created_at
    }

    PROVIDERS {
        uuid id PK
        string name
        string base_url
        string protocol_type
        int max_concurrency
        boolean is_active
    }

    MODELS {
        uuid id PK
        uuid provider_id FK
        string model_identifier
        int context_window
        boolean supports_tools
    }

    TASKS {
        uuid id PK
        uuid project_id FK
        string title
        string status
        string branch_name
        string worktree_path
        text spec_markdown
        datetime created_at
    }

    CLARIFICATION_QUESTIONS {
        uuid id PK
        uuid task_id FK
        int step_index
        text question_text
        text options_json
        text user_answer
        datetime answered_at
    }

    PULL_REQUESTS {
        uuid id PK
        uuid task_id FK
        string source_branch
        string target_branch
        text diff_stat
        string reviewer_verdict
        text reviewer_critique
        datetime merged_at
    }

    AGENT_RUNS {
        uuid id PK
        uuid task_id FK
        uuid model_id FK
        string agent_role
        int prompt_tokens
        int completion_tokens
        int duration_ms
        string status
    }

    AUDIT_LOGS {
        uuid id PK
        string entity_name
        uuid entity_id
        string action_type
        string actor
        text details_json
        datetime created_at
    }
```

---

## 2. Физическая схема DDL (PostgreSQL / SQLite совместимая)

```sql
-- Таблица проектов
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    root_path TEXT NOT NULL UNIQUE,
    default_branch VARCHAR(100) DEFAULT 'main',
    settings_json TEXT DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Таблица провайдеров моделей (Hermes-Style)
CREATE TABLE providers (
    id TEXT PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    base_url TEXT NOT NULL,
    protocol_type VARCHAR(50) NOT NULL CHECK (protocol_type IN ('openai', 'anthropic', 'ollama')),
    api_key_encrypted TEXT,
    max_concurrency INTEGER DEFAULT 3 CHECK (max_concurrency > 0),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Каталог моделей провайдера
CREATE TABLE models (
    id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    model_identifier VARCHAR(150) NOT NULL,
    context_window INTEGER DEFAULT 128000,
    supports_tools BOOLEAN DEFAULT TRUE,
    is_discovered BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(provider_id, model_identifier)
);

-- Таблица задач и проектных инициатив
CREATE TABLE tasks (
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

-- Пошаговые вопросы адаптивного интервью
CREATE TABLE clarification_questions (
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

-- Локальные Pull Request (Git-Bus)
CREATE TABLE pull_requests (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE CASCADE,
    source_branch VARCHAR(150) NOT NULL,
    target_branch VARCHAR(150) DEFAULT 'main',
    diff_stat TEXT,
    reviewer_verdict VARCHAR(50) CHECK (reviewer_verdict IN ('PENDING', 'APPROVED', 'CHANGES_REQUESTED')),
    reviewer_critique TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    merged_at TIMESTAMP
);

-- Метрики запусков агентов и потребления токенов
CREATE TABLE agent_runs (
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

-- Журнал аудита безопасности и изменений
CREATE TABLE audit_logs (
    id TEXT PRIMARY KEY,
    entity_name VARCHAR(50) NOT NULL,
    entity_id TEXT NOT NULL,
    action_type VARCHAR(50) NOT NULL,
    actor VARCHAR(50) NOT NULL,
    details_json TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Индексы для оптимизации выборок
CREATE INDEX idx_tasks_project ON tasks(project_id);
CREATE INDEX idx_tasks_status ON tasks(status);
CREATE INDEX idx_clarification_task ON clarification_questions(task_id);
CREATE INDEX idx_agent_runs_task ON agent_runs(task_id);
CREATE INDEX idx_audit_created ON audit_logs(created_at);
```

---

## 3. Аналитические представления (Views для диплома)

```sql
-- Представление для подсчета совокупных расходов токенов по проектам
CREATE VIEW view_project_resource_usage AS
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
```

## Память диалогов (`messages`, `messages_fts`)

- `messages` — append-only лог реплик (`system`/`user`/`assistant`/`tool`) с привязкой к `task_id`, `agent_role`, `tool_name`.
  Перед записью текст проходит `harness.memory.redact` (ключи, токены, `password=`), как и `execution_events`.
- `messages_fts` — внешний FTS5-индекс по `content` и `tool_name` (триггеры `messages_ai`/`messages_ad`, токенайзер `unicode61`, кириллица работает).
  Только SQLite; при переходе на Postgres заменить на `tsvector`.
- Поиск: `harness memory search "<запрос>" [--task ID] --json`. Старые интервью из `clarification_questions` импортируются при первом поиске.
