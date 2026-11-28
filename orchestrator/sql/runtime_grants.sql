-- Run as schema owner, after creating a dedicated login role agents365_budget_runtime
-- with a unique secret via secure database administration. Never grant role ownership,
-- superuser, inherited administrator privileges, schema CREATE, or SET ROLE to owner.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM agents365_budget.config WHERE slot=1 AND schema_version=1)
    THEN RAISE EXCEPTION 'legacy grants cannot be applied after policy migration'; END IF;
END $$;
GRANT USAGE ON SCHEMA agents365_budget TO agents365_budget_runtime;
GRANT SELECT ON agents365_budget.config, agents365_budget.reservations, agents365_budget.outcomes TO agents365_budget_runtime;
GRANT INSERT ON agents365_budget.reservations, agents365_budget.outcomes TO agents365_budget_runtime;
GRANT EXECUTE ON FUNCTION agents365_budget.stop_overrun() TO agents365_budget_runtime;
