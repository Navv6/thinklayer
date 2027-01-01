-- Knowledge, Data MCP가 읽을 자료. 사람만 등록하고 에이전트는 자기 작업 공간의 목록만 읽는다.
CREATE TABLE public.sources (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workspace_id bigint NOT NULL REFERENCES public.workspaces,
    area text NOT NULL CHECK (area IN ('knowledge', 'data')),
    key text NOT NULL CHECK (key ~ '^[a-z0-9][a-z0-9-]*$'),
    name text NOT NULL CHECK (btrim(name) <> ''),
    kind text NOT NULL,
    location text NOT NULL CHECK (btrim(location) <> ''),
    origin text NOT NULL DEFAULT '',      -- 출처와 이용 조건
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, area, key),
    CHECK (kind IN ('docs', 'csv', 'json', 'sqlite', 'https') AND (area = 'knowledge') = (kind = 'docs'))
);
ALTER TABLE public.sources ENABLE ROW LEVEL SECURITY;
CREATE POLICY agent_read ON public.sources FOR SELECT TO thinklayer_agent
    USING (workspace_id = (SELECT public.current_workspace_id()));
GRANT SELECT ON public.sources TO thinklayer_agent;

-- 공유는 모두 꺼진 채로 시작한다. business는 금액을 뺀 업무와 금액 포함을 나눈다.
ALTER TABLE studio.projects
    ADD COLUMN share_evaluation boolean NOT NULL DEFAULT false,
    ADD COLUMN share_business text NOT NULL DEFAULT 'off' CHECK (share_business IN ('off', 'work', 'money'));

-- 일반 프로젝트의 시험, 요구사항 충족, 계획 대조 판정
CREATE FUNCTION public.project_evaluation(project_key text, selected_run bigint DEFAULT NULL)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT jsonb_build_object(
        'run_id', r.id, 'label', r.label, 'status', r.status,
        'requirements', coalesce((
            SELECT jsonb_agg(jsonb_build_object('id',q.id,'title',q.title,'acceptance',q.acceptance,
                'required',q.required) ORDER BY q.id)
            FROM studio.requirements q WHERE q.run_id=r.id AND q.scope='in'), '[]'::jsonb),
        'tests', coalesce((
            SELECT jsonb_agg(jsonb_build_object('id',t.id,'title',t.title,'required',t.required,
                'requirement_id',q.id,'result',x.result,'evidence',x.evidence,'at',x.created_at) ORDER BY t.id)
            FROM studio.tests t
            LEFT JOIN studio.requirements q ON q.id=t.requirement_id AND q.run_id=t.run_id
            LEFT JOIN LATERAL (SELECT * FROM studio.test_results WHERE test_id=t.id ORDER BY id DESC LIMIT 1) x ON true
            WHERE t.run_id=r.id), '[]'::jsonb),
        'human_reviews', coalesce((
            SELECT jsonb_agg(jsonb_build_object('task',h.entity_id,'verdict',h.after->>'verdict',
                'evidence',h.after->>'evidence','at',h.created_at) ORDER BY h.entity_id)
            FROM (SELECT DISTINCT ON (entity_id) * FROM studio.audit_log
                  WHERE run_id=r.id AND entity='output_review' ORDER BY entity_id,id DESC) h), '[]'::jsonb),
        'ai_review', (
            SELECT jsonb_build_object('status',a.after->>'status','findings',a.after->'findings','at',a.created_at)
            FROM studio.audit_log a WHERE a.run_id=r.id AND a.entity='ai_assessment' ORDER BY a.id DESC LIMIT 1))
    FROM studio.projects p JOIN studio.runs r ON r.project_id=p.id
    JOIN public.workspaces w ON w.id=p.workspace_id
    JOIN public.projects e ON e.workspace_id=w.id AND e.key=p.engine_key
    WHERE w.id=public.current_workspace_id() AND w.kind='internal'
      AND p.kind='internal' AND p.share_evaluation AND NOT p.is_demo AND NOT r.is_demo
      AND e.key=project_key AND (selected_run IS NULL OR r.id=selected_run)
    ORDER BY r.id DESC LIMIT 1
$$;

-- 외주의 범위, 변경, 시간, 납품. 고객 대화와 산출물 원문, 가상 고객의 비공개 조건과 채점 결과는 제외한다.
CREATE FUNCTION public.business_engagements(selected_run bigint DEFAULT NULL)
RETURNS SETOF jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT jsonb_build_object(
        'run_id', r.id, 'project_id', p.id, 'title', p.title, 'kind', p.kind, 'label', r.label,
        'status', r.status, 'paused', r.paused, 'close_reason', r.close_reason,
        'started_at', r.started_at, 'due_at', r.due_at, 'delivered_at', r.delivered_at,
        'accepted_at', r.accepted_at, 'ended_at', r.ended_at,
        'virtual_day', r.virtual_day, 'due_virtual_day', r.due_vday,
        'target_hours', r.target_hours, 'cap_hours', r.cap_hours,
        'task_hours', (SELECT sum(t.est_hours) FROM studio.tasks t WHERE t.run_id=r.id),
        'direct_hours', (SELECT round((coalesce(sum(extract(epoch FROM coalesce(t.ended_at,now())-t.started_at)),0)/3600)::numeric,2)
                         FROM studio.time_entries t WHERE t.run_id=r.id),
        'returned', (SELECT count(*) FROM studio.reviews v WHERE v.run_id=r.id AND v.result='returned'),
        'requirements', coalesce((
            SELECT jsonb_agg(jsonb_build_object('id',q.id,'title',q.title,'scope',q.scope,
                'acceptance',q.acceptance,'required',q.required) ORDER BY q.id)
            FROM studio.requirements q WHERE q.run_id=r.id), '[]'::jsonb),
        'changes', coalesce((
            SELECT jsonb_agg(jsonb_build_object('id',c.id,'title',c.title,'status',c.status,
                'delta_hours',c.delta_hours,'delta_days',c.delta_days)
                || CASE WHEN p.share_business='money' THEN jsonb_build_object('delta_krw',c.delta_krw) ELSE '{}'::jsonb END
                ORDER BY c.id)
            FROM studio.changes c WHERE c.run_id=r.id), '[]'::jsonb),
        'deliverables', coalesce((
            SELECT jsonb_agg(jsonb_build_object('name',a.name,'version',a.version,'kind',a.kind,'at',a.created_at) ORDER BY a.id)
            FROM studio.artifacts a WHERE a.run_id=r.id), '[]'::jsonb),
        'money', CASE WHEN p.share_business='money' THEN jsonb_build_object(
            'contract_krw', r.contract_krw, 'budget_krw', r.budget_krw,
            'cost_actual_krw', (SELECT coalesce(sum(c.amount_krw),0) FROM studio.costs c WHERE c.run_id=r.id AND c.basis='actual'),
            'cost_estimate_krw', (SELECT coalesce(sum(c.amount_krw),0) FROM studio.costs c WHERE c.run_id=r.id AND c.basis='estimate'),
            'cost_unknown', (SELECT count(*) FROM studio.costs c WHERE c.run_id=r.id AND c.amount_krw IS NULL)) END)
    FROM studio.projects p JOIN studio.runs r ON r.project_id=p.id
    JOIN public.workspaces w ON w.id=p.workspace_id
    WHERE w.id=public.current_workspace_id() AND w.kind='internal'
      AND p.kind IN ('simulation','live') AND p.share_business<>'off' AND NOT p.is_demo AND NOT r.is_demo
      AND (selected_run IS NULL OR r.id=selected_run)
    ORDER BY r.id DESC LIMIT 200
$$;
REVOKE ALL ON FUNCTION public.project_evaluation(text,bigint), public.business_engagements(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.project_evaluation(text,bigint), public.business_engagements(bigint) TO thinklayer_agent;
