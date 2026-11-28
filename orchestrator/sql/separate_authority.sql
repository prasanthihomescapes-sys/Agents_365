-- Explicit owner migration, only on an unused disabled v2 ledger.
-- Create the dedicated agents365_budget_approver login via trusted SQL first.
-- No credentials here. The public runtime must not be a member of that role.
DO $authority$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='agents365_budget_approver'
        AND rolcanlogin AND NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb AND NOT rolbypassrls AND NOT rolreplication)
     OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='agents365_budget_runtime'
        AND rolcanlogin AND NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb AND NOT rolbypassrls AND NOT rolreplication)
     OR pg_has_role('agents365_budget_runtime','agents365_budget_approver','MEMBER')
     OR pg_has_role('agents365_budget_approver','agents365_budget_runtime','MEMBER')
     OR EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member
          WHERE r.rolname IN ('agents365_budget_runtime','agents365_budget_approver'))
  THEN RAISE EXCEPTION 'separate nonprivileged login roles required'; END IF;
END;
$authority$;
CREATE TABLE agents365_budget.authority_v1(slot integer PRIMARY KEY CHECK(slot=1));
INSERT INTO agents365_budget.authority_v1 VALUES(1);
REVOKE ALL ON agents365_budget.authority_v1 FROM PUBLIC;
GRANT SELECT ON agents365_budget.authority_v1 TO agents365_budget_runtime,agents365_budget_approver;
CREATE TRIGGER authority_immutable BEFORE UPDATE OR DELETE ON agents365_budget.authority_v1
  FOR EACH ROW EXECUTE FUNCTION agents365_budget.immutable_history();
CREATE TRIGGER authority_no_truncate BEFORE TRUNCATE ON agents365_budget.authority_v1
  FOR EACH STATEMENT EXECUTE FUNCTION agents365_budget.immutable_history();
-- SECURITY DEFINER's current_user is the function owner. session_user is the
-- authenticated connection identity, unchanged by SET ROLE or nested calls.
CREATE FUNCTION agents365_budget.authority_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $guard$
BEGIN
  IF NEW.action IN ('approved','rejected','revoked') THEN
    IF session_user <> 'agents365_budget_approver' THEN
      RAISE EXCEPTION 'separate approval credential required' USING ERRCODE='42501';
    END IF;
  ELSIF session_user <> 'agents365_budget_runtime' THEN
    RAISE EXCEPTION 'execution credential required' USING ERRCODE='42501';
  END IF;
  RETURN NEW;
END;
$guard$;
REVOKE ALL ON FUNCTION agents365_budget.authority_guard() FROM PUBLIC;
CREATE TRIGGER authority_split BEFORE INSERT ON agents365_budget.security_events
  FOR EACH ROW EXECUTE FUNCTION agents365_budget.authority_guard();
GRANT USAGE ON SCHEMA agents365_budget TO agents365_budget_approver;
GRANT SELECT ON agents365_budget.config,agents365_budget.policy_v2,agents365_budget.security_events TO agents365_budget_approver;
GRANT EXECUTE ON FUNCTION agents365_budget.append_security_event(text,text,text,text,text,text,text,text) TO agents365_budget_approver;
-- No reservation, outcome, enable/disable or direct history write permissions for approver.
