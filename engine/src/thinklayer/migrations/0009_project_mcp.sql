-- 사람이 공유한 내부 프로젝트의 계획만 제공한다. 비용, 대화, 산출물 원문은 제외한다.
ALTER TABLE studio.projects ADD COLUMN share_plan boolean NOT NULL DEFAULT false;
ALTER TABLE studio.tasks ADD COLUMN priority text NOT NULL DEFAULT 'normal'
    CHECK (priority IN ('high','normal','low'));

CREATE FUNCTION public.project_roadmap(project_key text, selected_run bigint DEFAULT NULL)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT jsonb_build_object(
        'project_id', p.id, 'title', p.title, 'goal', p.goal,
        'run_id', r.id, 'label', r.label, 'status', r.status, 'paused', r.paused, 'due_at', r.due_at,
        'tasks', coalesce((
            SELECT jsonb_agg(jsonb_build_object(
                'id',t.id,'title',t.title,'status',t.status,'priority',t.priority,
                'due_date',t.due_date,'depends_on',d.id,'blocked_reason',t.blocked_reason,
                'requirement_id',q.id,'est_hours',t.est_hours)
                ORDER BY CASE t.priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END,
                         t.due_date NULLS LAST,t.id)
            FROM studio.tasks t
            LEFT JOIN studio.tasks d ON d.id=t.depends_on AND d.run_id=t.run_id
            LEFT JOIN studio.requirements q ON q.id=t.requirement_id AND q.run_id=t.run_id
            WHERE t.run_id=r.id
        ),'[]'::jsonb),
        'requirements', coalesce((
            SELECT jsonb_agg(jsonb_build_object('id',q.id,'title',q.title,'scope',q.scope,
                'acceptance',q.acceptance,'required',q.required,'revision',q.revision) ORDER BY q.id)
            FROM studio.requirements q WHERE q.run_id=r.id
        ),'[]'::jsonb))
    FROM studio.projects p JOIN studio.runs r ON r.project_id=p.id
    JOIN public.workspaces w ON w.id=p.workspace_id
    JOIN public.projects e ON e.workspace_id=w.id AND e.key=p.engine_key
    WHERE w.id=public.current_workspace_id() AND w.kind='internal'
      AND p.kind='internal' AND p.share_plan AND NOT p.is_demo AND NOT r.is_demo
      AND e.key=project_key AND (selected_run IS NULL OR r.id=selected_run)
    ORDER BY r.id DESC LIMIT 1
$$;
REVOKE ALL ON FUNCTION public.project_roadmap(text,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.project_roadmap(text,bigint) TO thinklayer_agent;
