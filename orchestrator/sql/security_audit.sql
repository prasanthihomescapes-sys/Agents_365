-- Explicit owner-only migration; never automatically reset or recreate.
CREATE TABLE agents365_budget.security_events(
    grant_id text NOT NULL, sequence integer NOT NULL CHECK(sequence>0), at text NOT NULL,
    action text NOT NULL CHECK(action IN ('requested','approved','rejected','run_started','broker_claimed','used','revoked','logout_revoked','expired')),
    subject text NOT NULL, session text NOT NULL, actor text NOT NULL, approver text NOT NULL,
    expires text NOT NULL, version integer NOT NULL, PRIMARY KEY(grant_id,sequence));
CREATE TRIGGER security_immutable BEFORE UPDATE OR DELETE ON agents365_budget.security_events
    FOR EACH ROW EXECUTE FUNCTION agents365_budget.immutable_history();
REVOKE ALL ON agents365_budget.security_events FROM PUBLIC;
GRANT SELECT,INSERT ON agents365_budget.security_events TO agents365_budget_runtime;
