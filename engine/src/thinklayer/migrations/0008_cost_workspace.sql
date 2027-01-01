-- 월 고정비와 공통 비용이 어느 작업 공간의 것인지 남긴다. 프로젝트 비용은 프로젝트에서 알 수 있어 비워 둔다.
ALTER TABLE studio.fixed_costs ADD COLUMN workspace_id bigint REFERENCES public.workspaces;
ALTER TABLE studio.costs ADD COLUMN workspace_id bigint REFERENCES public.workspaces;

-- 지금까지는 비용에 작업 공간이 없었다. Studio를 쓴 작업 공간이 하나일 때만 그곳의 것으로 보고, 여럿이면 추측하지 않는다.
DO $$ BEGIN
    IF (SELECT count(DISTINCT workspace_id) FROM studio.projects) > 1
       AND (EXISTS (SELECT 1 FROM studio.fixed_costs) OR EXISTS (SELECT 1 FROM studio.costs WHERE run_id IS NULL)) THEN
        RAISE EXCEPTION '여러 작업 공간이 Studio를 써서 공통 비용과 월 고정비의 주인을 알 수 없습니다. 백업한 뒤 공통 비용과 월 고정비를 지우고 다시 적용하세요.';
    END IF;
END $$;
CREATE TEMP TABLE studio_home ON COMMIT DROP AS
SELECT coalesce((SELECT workspace_id FROM studio.projects ORDER BY id LIMIT 1),
                (SELECT id FROM public.workspaces WHERE kind = 'internal' ORDER BY id LIMIT 1)) AS id;
UPDATE studio.fixed_costs SET workspace_id = (SELECT id FROM studio_home);
UPDATE studio.costs SET workspace_id = (SELECT id FROM studio_home) WHERE run_id IS NULL;

ALTER TABLE studio.fixed_costs ALTER COLUMN workspace_id SET NOT NULL;
ALTER TABLE studio.costs ADD CHECK ((run_id IS NULL) = (workspace_id IS NOT NULL));
