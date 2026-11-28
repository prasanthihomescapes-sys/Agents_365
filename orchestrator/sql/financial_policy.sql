-- Owner-only bootstrap; dedicated database/schema. No IF NOT EXISTS or reset.
CREATE SCHEMA agents365_budget;
REVOKE ALL ON SCHEMA agents365_budget FROM PUBLIC;
SET LOCAL search_path TO agents365_budget, pg_catalog;
CREATE TABLE config(slot integer PRIMARY KEY CHECK(slot=1),identity text NOT NULL,
  route text NOT NULL CHECK(route IN ('openrouter-free','scoped-proxy')),
  daily_calls bigint NOT NULL CHECK(daily_calls BETWEEN 1 AND 8),
  lifetime_calls bigint NOT NULL CHECK(lifetime_calls>=daily_calls),
  per_call_microusd bigint NOT NULL CHECK(per_call_microusd>=0),
  daily_microusd bigint NOT NULL CHECK(daily_microusd>=per_call_microusd),
  lifetime_microusd bigint NOT NULL CHECK(lifetime_microusd>=daily_microusd),
  enabled integer NOT NULL CHECK(enabled IN (0,1)),schema_version integer NOT NULL);
CREATE TABLE reservations(id text PRIMARY KEY,at text NOT NULL,day text NOT NULL,
  grant_id text NOT NULL,subject text NOT NULL,approver text NOT NULL,
  route text NOT NULL,model text NOT NULL,reserved_microusd bigint NOT NULL CHECK(reserved_microusd>=0));
CREATE INDEX reservations_day ON reservations(day,subject);
CREATE INDEX reservations_grant ON reservations(grant_id);
CREATE TABLE outcomes(reservation_id text PRIMARY KEY REFERENCES reservations(id),at text NOT NULL,
  status text NOT NULL CHECK(status IN ('returned','uncertain','discarded')),
  prompt_tokens bigint CHECK(prompt_tokens>=0),completion_tokens bigint CHECK(completion_tokens>=0),
  reported_microusd bigint CHECK(reported_microusd>=0));
CREATE TABLE events(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,at text NOT NULL,action text NOT NULL,actor text NOT NULL);
CREATE FUNCTION immutable_history() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'immutable accounting history'; END; $$;
CREATE TRIGGER reservation_immutable BEFORE UPDATE OR DELETE ON reservations FOR EACH ROW EXECUTE FUNCTION immutable_history();
CREATE TRIGGER outcome_immutable BEFORE UPDATE OR DELETE ON outcomes FOR EACH ROW EXECUTE FUNCTION immutable_history();
CREATE TRIGGER event_immutable BEFORE UPDATE OR DELETE ON events FOR EACH ROW EXECUTE FUNCTION immutable_history();
CREATE FUNCTION config_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
  IF TG_OP='DELETE' THEN RAISE EXCEPTION 'immutable configuration'; END IF;
  IF (to_jsonb(NEW)-'enabled') IS DISTINCT FROM (to_jsonb(OLD)-'enabled') THEN
    RAISE EXCEPTION 'immutable limits';
  END IF;
  RETURN NEW;
END; $$;
CREATE TRIGGER config_immutable BEFORE UPDATE OR DELETE ON config FOR EACH ROW EXECUTE FUNCTION config_guard();
-- Runtime role may turn OFF, never turn ON, or alter limits. No dynamic SQL.
CREATE FUNCTION stop_overrun() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(365001002);
  UPDATE agents365_budget.config SET enabled=0 WHERE slot=1;
  INSERT INTO agents365_budget.events(at,action,actor)
    VALUES(to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US') || '+00:00','reported_bound_exceeded','system');
END; $$;
REVOKE ALL ON ALL TABLES IN SCHEMA agents365_budget FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA agents365_budget FROM PUBLIC;
