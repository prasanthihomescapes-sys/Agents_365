"""Trusted operator only: separate approval login, never supplied to Render."""
import argparse
from datetime import datetime,timezone,timedelta
import json
import os
from financial_policy import BudgetDenied
from postgres_budget import PostgresLedger
from security_audit import latest

ACTIVE={"requested","approved","run_started","broker_claimed"}

class ApprovalOperator:
    def __init__(self,ledger):self.ledger=ledger
    def check(self,db,c):
        if c["schema_version"]!=2 or not self.ledger.split_mode(db):
            raise BudgetDenied("Separate approval policy required")
        role=db.execute("SELECT session_user").fetchone()[0]
        if role!="agents365_budget_approver":raise BudgetDenied("Separate approver login required")
        pin=db.execute("SELECT admin_hash FROM policy_v2 WHERE slot=1").fetchone()
        if not pin:raise BudgetDenied("Missing administrator pin")
        return pin["admin_hash"]
    def pending(self):
        with self.ledger.tx() as (db,c):
            self.check(db,c)
            rows=db.conn.execute("""SELECT grant_id,subject,action,expires FROM
              (SELECT DISTINCT ON (grant_id) grant_id,subject,action,expires
                FROM agents365_budget.security_events ORDER BY grant_id,sequence DESC) recent
              WHERE action IN ('requested','approved','run_started','broker_claimed')
              AND expires::timestamptz>clock_timestamp()
              ORDER BY expires LIMIT 100""").fetchall()
            return rows
    def decide(self,grant,subject,action):
        if action not in ("approved","rejected","revoked"):raise BudgetDenied("Invalid decision")
        with self.ledger.tx() as (db,c):
            pin=self.check(db,c)
            row=latest(db,grant)
            if not row or row["subject"]!=subject or row["action"] not in ACTIVE:
                raise BudgetDenied("Request missing or subject mismatch")
            if action!="revoked" and row["action"]!="requested":raise BudgetDenied("Not pending")
            stamp=datetime.fromisoformat(self.ledger.stamp(db))
            expiry=datetime.fromisoformat(row["expires"])
            if action!="revoked":
                if expiry<=stamp:raise BudgetDenied("Request expired")
                expiry=min(expiry,stamp+timedelta(minutes=5))
            approver=pin if action in ("approved","rejected") else row["approver"]
            db.execute("SELECT agents365_budget.append_security_event(?,?,?,?,?,?,?,?)",
              (self.ledger.identity,grant,action,subject,row["session"],pin,approver,expiry.isoformat(timespec="microseconds")))
def main():
    p=argparse.ArgumentParser(description="Independent approval operator; never deploy this credential to the web service")
    p.add_argument("--identity",required=True)
    sub=p.add_subparsers(dest="action",required=True)
    sub.add_parser("list")
    for action in ("approve","reject","revoke"):
        s=sub.add_parser(action);s.add_argument("--grant",required=True);s.add_argument("--subject-hash",required=True)
    a=p.parse_args()
    ledger=PostgresLedger(os.getenv("AGENTS365_APPROVER_DSN",""),a.identity)
    operator=ApprovalOperator(ledger)
    if a.action=="list":print(json.dumps(operator.pending()))
    else:
        operator.decide(a.grant,a.subject_hash,{"approve":"approved","reject":"rejected","revoke":"revoked"}[a.action])
        print("Decision recorded")
if __name__=="__main__":main()
