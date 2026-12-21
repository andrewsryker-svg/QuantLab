-- Run as the archive owner after pilot init. Create the dedicated LOGIN role
-- quantlab_background separately, with a unique password and no inherited roles.
-- This role is for direct database ingestion/processing, never an API identity.
BEGIN;
GRANT USAGE ON SCHEMA public TO quantlab_background;
GRANT SELECT ON sources, bodies, retrievals, source_documents, source_revisions,
    identity_review_candidates, source_identity_resolutions, identity_observations,
    identity_decisions, policy_relationships, ai_jobs, ai_attempts, ai_analyses,
    quantlab_schema, quantlab_pilot_state TO quantlab_background;
GRANT INSERT ON sources, bodies, retrievals, source_documents, source_revisions,
    identity_observations, policy_relationships, ai_attempts,
    quantlab_pilot_state TO quantlab_background;
GRANT INSERT (job_id, output, created_at) ON ai_analyses TO quantlab_background;
GRANT UPDATE (metadata) ON sources TO quantlab_background;
GRANT UPDATE (publication_date, source_metadata) ON source_documents TO quantlab_background;
GRANT UPDATE (last_seen) ON identity_observations TO quantlab_background;
GRANT UPDATE (status, attempts, error, completed_at) ON ai_jobs TO quantlab_background;
GRANT UPDATE (finished_at, status, error, usage) ON ai_attempts TO quantlab_background;
GRANT UPDATE (checkpoint, status, updated_at) ON quantlab_pilot_state TO quantlab_background;
GRANT USAGE ON SEQUENCE retrievals_id_seq, source_documents_id_seq,
    identity_observations_id_seq, policy_relationships_id_seq, ai_analyses_id_seq TO quantlab_background;
COMMIT;
