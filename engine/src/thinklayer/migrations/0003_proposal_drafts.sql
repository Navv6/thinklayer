-- Separate from run terms, requirements, and contract baselines. Included in Studio backups.
ALTER TABLE studio.projects ADD COLUMN proposal_drafts jsonb NOT NULL DEFAULT '{}'
    CHECK (jsonb_typeof(proposal_drafts) = 'object');
