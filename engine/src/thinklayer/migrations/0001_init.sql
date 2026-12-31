-- 작업 공간(workspace)이 격리 경계다. 내부 프로젝트와 고객별 외주를 분리한다.
CREATE TABLE workspaces (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key text NOT NULL UNIQUE CHECK (key ~ '^[a-z0-9][a-z0-9-]*$'),
    name text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('internal', 'client')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE projects (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workspace_id bigint NOT NULL REFERENCES workspaces,
    key text NOT NULL CHECK (key ~ '^[a-z0-9][a-z0-9-]*$'),
    name text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('infra', 'product', 'client')),
    repo_url text,
    meta jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, key),
    UNIQUE (workspace_id, id)
);

-- 요구사항·제약·결정·선호. 내용은 item_revisions에 쌓고 덮어쓰지 않는다.
CREATE TABLE items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workspace_id bigint NOT NULL,
    project_id bigint NOT NULL,
    kind text NOT NULL CHECK (kind IN ('requirement', 'constraint', 'decision', 'preference')),
    key text NOT NULL CHECK (key ~ '^[a-z0-9][a-z0-9-]*$'),
    confirmed_revision int,  -- 사람이 승인한 버전. 에이전트 역할은 쓸 수 없다.
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, key),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, project_id) REFERENCES projects (workspace_id, id)
);

CREATE TABLE item_revisions (
    workspace_id bigint NOT NULL,
    item_id bigint NOT NULL,
    revision int NOT NULL CHECK (revision > 0),
    action text NOT NULL DEFAULT 'set' CHECK (action IN ('set', 'retire')),
    title text NOT NULL CHECK (btrim(title) <> ''),
    content text NOT NULL,
    rationale text NOT NULL DEFAULT '',
    alternatives jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(alternatives) = 'array'),
    source text NOT NULL DEFAULT '',
    actor_kind text NOT NULL CHECK (actor_kind IN ('human', 'agent')),
    actor text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, revision),
    FOREIGN KEY (workspace_id, item_id) REFERENCES items (workspace_id, id)
);
ALTER TABLE items ADD FOREIGN KEY (id, confirmed_revision) REFERENCES item_revisions (item_id, revision);

CREATE TABLE approvals (
    workspace_id bigint NOT NULL REFERENCES workspaces,
    item_id bigint NOT NULL,
    revision int NOT NULL,
    decision text NOT NULL CHECK (decision IN ('approved', 'rejected')),
    decided_by text NOT NULL,
    reason text NOT NULL DEFAULT '',
    decided_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, revision),
    FOREIGN KEY (item_id, revision) REFERENCES item_revisions (item_id, revision)
);

-- 에이전트의 작업 시도 하나. task_ref와 dispatch_ref는 Orca의 ID를 가리킨다.
CREATE TABLE runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workspace_id bigint NOT NULL,
    project_id bigint NOT NULL,
    goal text NOT NULL CHECK (btrim(goal) <> ''),
    task_ref text,
    dispatch_ref text,
    base_commit text,
    continues_run_id bigint,
    status text NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'unverified', 'failed', 'blocked', 'handed_off', 'cancelled')),
    summary text NOT NULL DEFAULT '',
    next_step text NOT NULL DEFAULT '',
    actor_kind text NOT NULL CHECK (actor_kind IN ('human', 'agent')),
    actor text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    UNIQUE (project_id, id),
    CHECK ((status = 'running') = (ended_at IS NULL)),
    FOREIGN KEY (workspace_id, project_id) REFERENCES projects (workspace_id, id),
    FOREIGN KEY (project_id, continues_run_id) REFERENCES runs (project_id, id)
);
CREATE INDEX ON runs (project_id, id DESC);
CREATE INDEX ON runs (project_id, task_ref) WHERE task_ref IS NOT NULL;

CREATE FUNCTION runs_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status <> 'running' THEN
        RAISE EXCEPTION 'run % is already finished', OLD.id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER runs_final BEFORE UPDATE ON runs FOR EACH ROW EXECUTE FUNCTION runs_final();

-- 추가만 가능한 이력. fix와 verification의 parent_id는 해당 failure를 가리킨다.
CREATE TABLE events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workspace_id bigint NOT NULL,
    project_id bigint NOT NULL,
    run_id bigint,
    parent_id bigint,
    kind text NOT NULL CHECK (kind IN
        ('attempt', 'success', 'failure', 'fix', 'verification', 'change', 'ui_change', 'feedback', 'knowledge_gap', 'note')),
    title text NOT NULL CHECK (btrim(title) <> ''),
    detail text NOT NULL DEFAULT '',
    outcome text CHECK (outcome IN ('passed', 'failed')),
    reproduce text,
    data jsonb NOT NULL DEFAULT '{}',
    idempotency_key text,
    actor_kind text NOT NULL CHECK (actor_kind IN ('human', 'agent')),
    actor text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, id),
    UNIQUE (project_id, idempotency_key),
    CHECK ((kind = 'verification') = (outcome IS NOT NULL)),
    CHECK (kind <> 'fix' OR parent_id IS NOT NULL),
    FOREIGN KEY (workspace_id, project_id) REFERENCES projects (workspace_id, id),
    FOREIGN KEY (project_id, run_id) REFERENCES runs (project_id, id),
    FOREIGN KEY (project_id, parent_id) REFERENCES events (project_id, id)
);
CREATE INDEX ON events (project_id, kind, id DESC);
CREATE INDEX ON events (run_id);
CREATE INDEX ON events (parent_id) WHERE parent_id IS NOT NULL;

-- 실패의 현재 상태. 수정만 하고 검증하지 않은 것은 해결로 보지 않는다.
CREATE VIEW failures WITH (security_invoker = true) AS
SELECT f.*,
    CASE WHEN last.kind = 'verification' AND last.outcome = 'passed' THEN 'resolved'
         WHEN last.kind = 'fix' THEN 'fix_unverified'
         ELSE 'open' END AS state,
    fix.title AS fix_title, fix.detail AS fix_detail
FROM events f
LEFT JOIN LATERAL (SELECT kind, outcome FROM events
    WHERE parent_id = f.id AND kind IN ('fix', 'verification') ORDER BY id DESC LIMIT 1) last ON true
LEFT JOIN LATERAL (SELECT title, detail FROM events
    WHERE parent_id = f.id AND kind = 'fix' ORDER BY id DESC LIMIT 1) fix ON true
WHERE f.kind = 'failure';

-- 에이전트 권한: 읽기, 제안, 기록만. 승인·확정·삭제·이력 수정은 권한 자체가 없다.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'thinklayer_agent') THEN
        CREATE ROLE thinklayer_agent NOLOGIN;
    END IF;
END $$;
GRANT USAGE ON SCHEMA public TO thinklayer_agent;
GRANT SELECT ON workspaces, projects, items, item_revisions, approvals, runs, events, failures TO thinklayer_agent;
GRANT INSERT (workspace_id, project_id, kind, key) ON items TO thinklayer_agent;
GRANT INSERT ON item_revisions, runs, events TO thinklayer_agent;
GRANT UPDATE (status, summary, next_step, ended_at) ON runs TO thinklayer_agent;

CREATE FUNCTION current_workspace_id() RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS
$$ SELECT id FROM public.workspaces WHERE key = current_setting('thinklayer.workspace', true) $$;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['workspaces', 'projects', 'items', 'item_revisions', 'approvals', 'runs', 'events'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY agent_read ON %I FOR SELECT TO thinklayer_agent USING (%I = (SELECT current_workspace_id()))',
            t, CASE t WHEN 'workspaces' THEN 'id' ELSE 'workspace_id' END);
    END LOOP;
    FOREACH t IN ARRAY ARRAY['item_revisions', 'runs', 'events'] LOOP
        EXECUTE format('CREATE POLICY agent_insert ON %I FOR INSERT TO thinklayer_agent
            WITH CHECK (workspace_id = (SELECT current_workspace_id()) AND actor_kind = ''agent'')', t);
    END LOOP;
END $$;
CREATE POLICY agent_insert ON items FOR INSERT TO thinklayer_agent
    WITH CHECK (workspace_id = (SELECT current_workspace_id()));
CREATE POLICY agent_update ON runs FOR UPDATE TO thinklayer_agent
    USING (workspace_id = (SELECT current_workspace_id()));
