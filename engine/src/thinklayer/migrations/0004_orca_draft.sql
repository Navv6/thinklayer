-- One human-opened slot, no Studio table grants or readback.
CREATE FUNCTION public.submit_studio_draft(pid bigint, rid bigint, phase text, ver bigint,
    original text, origin text, result jsonb, body text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    slot text := rid::text || ':' || phase;
    doc jsonb;
    field text;
BEGIN
    IF phase IS NULL OR phase NOT IN ('bid','delivery') THEN RETURN 'INVALID'; END IF;
    PERFORM 1
    FROM studio.runs r JOIN studio.projects p ON r.project_id=p.id
    JOIN public.workspaces w ON w.id=p.workspace_id
    WHERE p.id=pid AND r.id=rid AND w.id=public.current_workspace_id()
      AND w.kind='internal' AND p.kind='internal' AND NOT p.is_demo AND NOT r.is_demo
      AND NOT r.paused AND r.status IN ('plan','develop','verify')
    FOR UPDATE OF r;
    IF NOT FOUND THEN RETURN 'FORBIDDEN'; END IF;
    -- Read after acquiring the same run lock as Studio, with a fresh snapshot.
    SELECT proposal_drafts -> slot INTO doc FROM studio.projects WHERE id=pid FOR UPDATE;
    IF doc IS NULL OR doc->'version' IS DISTINCT FROM to_jsonb(ver)
       OR doc ?| ARRAY['analysis','edited','draft'] THEN RETURN 'CONFLICT'; END IF;
    IF doc->'allow_import' IS DISTINCT FROM 'true'::jsonb
       OR doc->>'source' IS DISTINCT FROM original OR doc->>'origin' IS DISTINCT FROM origin
       THEN RETURN 'FORBIDDEN'; END IF;
    IF original IS NULL OR origin IS NULL OR body IS NULL OR length(btrim(body)) NOT BETWEEN 1 AND 45000
       OR jsonb_typeof(result) IS DISTINCT FROM 'object' OR octet_length(result::text)>512000
       OR jsonb_typeof(result->'evidence') IS DISTINCT FROM 'array' THEN RETURN 'INVALID'; END IF;
    IF jsonb_array_length(result->'evidence') NOT BETWEEN 1 AND 15 OR EXISTS (
        SELECT FROM jsonb_array_elements(result->'evidence') q
        WHERE jsonb_typeof(q)<>'string' OR btrim(q #>> '{}')='' OR strpos(original,q #>> '{}')=0
    ) THEN RETURN 'INVALID'; END IF;
    FOREACH field IN ARRAY ARRAY['requirements','approach','scope','deliverables','questions','assumptions','estimate','plan']
    LOOP
        IF jsonb_typeof(result->field) IS DISTINCT FROM 'string' OR length(btrim(result->>field)) NOT BETWEEN 1 AND 4000
        THEN RETURN 'INVALID'; END IF;
    END LOOP;
    UPDATE studio.projects SET proposal_drafts = proposal_drafts || jsonb_build_object(slot,
        doc || jsonb_build_object('version',ver+1,'analysis',result,'draft',body,'edited',false,
                                  'allow_import',false,'provider','orca')) WHERE id=pid;
    INSERT INTO studio.audit_log(run_id,entity,entity_id,action,title)
        VALUES (rid,'proposal_draft',rid,'create','Orca 초안 등록 · ' || phase);
    RETURN 'OK';
END $$;
REVOKE ALL ON FUNCTION public.submit_studio_draft(bigint,bigint,text,bigint,text,text,jsonb,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.submit_studio_draft(bigint,bigint,text,bigint,text,text,jsonb,text) TO thinklayer_agent;
