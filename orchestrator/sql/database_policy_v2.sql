-- Explicit owner-only migration. Run in the existing ledger transaction, disabled.
-- History preserved; old application cannot use schema version 2.
CREATE TABLE agents365_budget.policy_v2(
  slot integer PRIMARY KEY CHECK(slot=1),
  admin_hash text NOT NULL CHECK(admin_hash ~ '^[0-9a-f]{64}$'));
REVOKE ALL ON agents365_budget.policy_v2 FROM PUBLIC;
GRANT SELECT ON agents365_budget.policy_v2 TO agents365_budget_runtime;
CREATE TRIGGER pin_immutable BEFORE UPDATE OR DELETE ON agents365_budget.policy_v2
  FOR EACH ROW EXECUTE FUNCTION agents365_budget.immutable_history();
CREATE TRIGGER pin_no_truncate BEFORE TRUNCATE ON agents365_budget.policy_v2
  FOR EACH STATEMENT EXECUTE FUNCTION agents365_budget.immutable_history();
CREATE TRIGGER reservation_no_truncate BEFORE TRUNCATE ON agents365_budget.reservations
  FOR EACH STATEMENT EXECUTE FUNCTION agents365_budget.immutable_history();
CREATE TRIGGER outcome_no_truncate BEFORE TRUNCATE ON agents365_budget.outcomes
  FOR EACH STATEMENT EXECUTE FUNCTION agents365_budget.immutable_history();
CREATE TRIGGER event_no_truncate BEFORE TRUNCATE ON agents365_budget.events
  FOR EACH STATEMENT EXECUTE FUNCTION agents365_budget.immutable_history();
CREATE TRIGGER security_no_truncate BEFORE TRUNCATE ON agents365_budget.security_events
  FOR EACH STATEMENT EXECUTE FUNCTION agents365_budget.immutable_history();
CREATE TRIGGER config_no_truncate BEFORE TRUNCATE ON agents365_budget.config
  FOR EACH STATEMENT EXECUTE FUNCTION agents365_budget.immutable_history();

-- Privileged functions check the same serialized accounting boundary even if
-- invoked directly. The runtime host remains trusted to assert OIDC identity.
CREATE FUNCTION agents365_budget.policy_lock() RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  IF current_setting('transaction_isolation') <> 'read committed' THEN
    RAISE EXCEPTION 'read committed required';
  END IF;
  PERFORM set_config('synchronous_commit','on',true);
  PERFORM pg_advisory_xact_lock(365001002);
END; $$;
CREATE FUNCTION agents365_budget.append_security_event(
  p_identity text,p_grant text,p_action text,p_subject text,p_session text,
  p_actor text,p_approver text,p_expiry text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
  prior agents365_budget.security_events%ROWTYPE;
  cfg agents365_budget.config%ROWTYPE;
  pin text; stamp text; expiry timestamptz; seq integer;
BEGIN
  PERFORM agents365_budget.policy_lock();
  SELECT * INTO cfg FROM agents365_budget.config WHERE slot=1;
  SELECT admin_hash INTO pin FROM agents365_budget.policy_v2 WHERE slot=1;
  IF cfg.identity IS DISTINCT FROM p_identity OR cfg.schema_version IS DISTINCT FROM 2 OR pin IS NULL
    OR p_grant IS NULL OR length(p_grant) NOT BETWEEN 1 AND 255
    OR p_subject IS NULL OR p_subject !~ '^[0-9a-f]{64}$'
    OR p_session IS NULL OR p_session !~ '^[0-9a-f]{64}$'
    OR p_actor IS NULL OR p_actor !~ '^([0-9a-f]{64})?$'
    OR p_approver IS NULL OR p_approver !~ '^([0-9a-f]{64})?$'
    OR p_expiry IS NULL OR p_expiry !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}\+00:00$'
    OR p_action IS NULL THEN RAISE EXCEPTION 'invalid authorization evidence'; END IF;
  expiry := p_expiry::timestamptz;
  stamp := to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US') || '+00:00';
  SELECT * INTO prior FROM agents365_budget.security_events WHERE grant_id=p_grant ORDER BY sequence DESC LIMIT 1;
  IF NOT FOUND THEN
    IF p_action <> 'requested' OR p_actor <> p_subject OR p_approver <> ''
      OR expiry > clock_timestamp()+interval '15 minutes' THEN
      RAISE EXCEPTION 'invalid initial event'; END IF;
    seq := 1;
  ELSE
    IF prior.version <> 1 OR prior.subject <> p_subject OR prior.session <> p_session
      OR (prior.approver <> '' AND prior.approver <> p_approver)
      OR expiry > prior.expires::timestamptz THEN RAISE EXCEPTION 'authorization identity changed'; END IF;
    IF NOT ((prior.action='requested' AND p_action IN ('approved','rejected','revoked','logout_revoked','expired'))
         OR (prior.action='approved' AND p_action IN ('run_started','revoked','logout_revoked','expired'))
         OR (prior.action='run_started' AND p_action IN ('broker_claimed','used','revoked','logout_revoked','expired'))
         OR (prior.action='broker_claimed' AND p_action IN ('used','revoked','logout_revoked','expired'))) THEN
      RAISE EXCEPTION 'invalid authorization transition'; END IF;
    IF p_action IN ('approved','rejected') THEN
      IF p_actor <> pin OR p_approver <> pin OR expiry > clock_timestamp()+interval '5 minutes'
        THEN RAISE EXCEPTION 'invalid deciding actor'; END IF;
    ELSIF p_approver <> prior.approver THEN RAISE EXCEPTION 'approver changed'; END IF;
    IF p_action='revoked' AND p_actor <> pin THEN RAISE EXCEPTION 'invalid revoking actor'; END IF;
    IF p_action IN ('run_started','logout_revoked') AND p_actor <> p_subject THEN RAISE EXCEPTION 'invalid subject actor'; END IF;
    IF p_action IN ('broker_claimed','used','expired') AND p_actor <> '' THEN RAISE EXCEPTION 'invalid system actor'; END IF;
    IF p_action='expired' AND expiry > clock_timestamp() THEN RAISE EXCEPTION 'not expired'; END IF;
    seq := prior.sequence+1;
  END IF;
  IF p_action IN ('requested','approved','run_started','broker_claimed') AND
      (cfg.enabled <> 1 OR expiry <= clock_timestamp()) THEN RAISE EXCEPTION 'authorization unavailable'; END IF;
  INSERT INTO agents365_budget.security_events(grant_id,sequence,at,action,subject,session,actor,approver,expires,version)
    VALUES(p_grant,seq,stamp,p_action,p_subject,p_session,p_actor,p_approver,p_expiry,1);
END; $$;
CREATE FUNCTION agents365_budget.reserve_authorized(
  p_identity text,p_request text,p_grant text,p_subject text,p_approver text,p_route text,p_model text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
  cfg agents365_budget.config%ROWTYPE; claim agents365_budget.security_events%ROWTYPE;
  pin text; stamp text; utc_day text; d_count bigint; d_cost numeric; t_count bigint; t_cost numeric;
  subject_count bigint; grant_count bigint;
BEGIN
  PERFORM agents365_budget.policy_lock();
  SELECT * INTO cfg FROM agents365_budget.config WHERE slot=1;
  SELECT admin_hash INTO pin FROM agents365_budget.policy_v2 WHERE slot=1;
  IF cfg.identity IS DISTINCT FROM p_identity OR cfg.schema_version IS DISTINCT FROM 2
    OR cfg.enabled IS DISTINCT FROM 1 OR cfg.route IS DISTINCT FROM p_route
    OR pin IS NULL OR p_approver IS DISTINCT FROM pin
    OR p_request IS NULL OR length(p_request) NOT BETWEEN 1 AND 255
    OR p_grant IS NULL OR length(p_grant) NOT BETWEEN 1 AND 255
    OR p_request NOT IN (p_grant||':1',p_grant||':2')
    OR p_subject IS NULL OR p_subject !~ '^[0-9a-f]{64}$'
    OR p_model IS NULL OR length(p_model) NOT BETWEEN 1 AND 255
    OR (p_route='openrouter-free' AND p_model <> 'openrouter/openrouter/free')
    OR (p_route='scoped-proxy' AND p_model !~ '^openai/[A-Za-z0-9_.-]{1,100}$')
    THEN RAISE EXCEPTION 'reservation denied'; END IF;
  SELECT * INTO claim FROM agents365_budget.security_events WHERE grant_id=p_grant ORDER BY sequence DESC LIMIT 1;
  IF NOT FOUND OR claim.action <> 'broker_claimed' OR claim.subject <> p_subject
    OR claim.approver <> p_approver OR claim.version <> 1 OR claim.expires::timestamptz <= clock_timestamp()
    THEN RAISE EXCEPTION 'no current authorization'; END IF;
  stamp := to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US') || '+00:00';
  utc_day := substring(stamp,1,10);
  SELECT count(*),coalesce(sum(reserved_microusd),0) INTO d_count,d_cost FROM agents365_budget.reservations WHERE day=utc_day;
  SELECT count(*),coalesce(sum(reserved_microusd),0) INTO t_count,t_cost FROM agents365_budget.reservations;
  SELECT count(*) INTO subject_count FROM agents365_budget.reservations WHERE day=utc_day AND subject=p_subject;
  SELECT count(*) INTO grant_count FROM agents365_budget.reservations WHERE grant_id=p_grant;
  IF d_count>=cfg.daily_calls OR t_count>=cfg.lifetime_calls OR subject_count>=2 OR grant_count>=2
    OR d_cost+cfg.per_call_microusd>cfg.daily_microusd OR t_cost+cfg.per_call_microusd>cfg.lifetime_microusd
    THEN RAISE EXCEPTION 'financial quota exhausted'; END IF;
  INSERT INTO agents365_budget.reservations(id,at,day,grant_id,subject,approver,route,model,reserved_microusd)
    VALUES(p_request,stamp,utc_day,p_grant,p_subject,p_approver,p_route,p_model,cfg.per_call_microusd);
  RETURN p_request;
END; $$;
REVOKE ALL ON FUNCTION agents365_budget.policy_lock() FROM PUBLIC;
REVOKE ALL ON FUNCTION agents365_budget.append_security_event(text,text,text,text,text,text,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION agents365_budget.reserve_authorized(text,text,text,text,text,text,text) FROM PUBLIC;
REVOKE INSERT ON agents365_budget.reservations,agents365_budget.security_events FROM agents365_budget_runtime;
GRANT EXECUTE ON FUNCTION agents365_budget.append_security_event(text,text,text,text,text,text,text,text) TO agents365_budget_runtime;
GRANT EXECUTE ON FUNCTION agents365_budget.reserve_authorized(text,text,text,text,text,text,text) TO agents365_budget_runtime;
-- Upgrade immutable config under owner transaction, then restore protection.
DROP TRIGGER config_immutable ON agents365_budget.config;
UPDATE agents365_budget.config SET schema_version=2 WHERE slot=1 AND enabled=0 AND schema_version=1;
CREATE TRIGGER config_immutable BEFORE UPDATE OR DELETE ON agents365_budget.config
  FOR EACH ROW EXECUTE FUNCTION agents365_budget.config_guard();
