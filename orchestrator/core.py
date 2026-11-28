"""Standalone per-client orchestration runtime; trusted handlers only."""
import hashlib
import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from jsonschema import validate

from evals.gates import ExecutionGate, grade
from gateway import ProcessAdapter, AdapterStopped
from build_identity import build_identity

POLICY_VERSION = "5"
LEASE_SECONDS = 300
TRAIN_COUNT = 5
HOLDOUT_COUNT = 3

def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)

def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()

@dataclass(frozen=True)
class Contract:
    name: str
    version: str
    kinds: tuple
    input_schema: dict
    output_schema: dict
    rubric_version: str
    success_metric: str
    effects: tuple = ("draft",)
    max_seconds: int = 180
    max_attempts: int = 2
    steps: tuple = ("execute",)

    @property
    def identity(self):
        return f"{self.name}@{self.version}"

    def manifest(self):
        return dict(name=self.name, version=self.version, kinds=self.kinds,
                    input_schema=self.input_schema, output_schema=self.output_schema,
                    rubric_version=self.rubric_version, success_metric=self.success_metric,
                    effects=self.effects, max_seconds=self.max_seconds, max_attempts=self.max_attempts, steps=self.steps)

class Registry:
    def __init__(self,*,revision=None):
        self.entries = {}
        self.revision=revision or build_identity()

    def register(self, contract, handler, evaluator):
        if contract.steps != ("execute",):
            raise ValueError("Only the host-mediated execute step is supported in this release")
        if contract.identity in self.entries:
            raise ValueError("Duplicate contract")
        if not set(contract.effects) <= {"draft", "read_local"}:
            raise ValueError("External or irreversible effects are forbidden")
        if not 0 < contract.max_seconds < LEASE_SECONDS or not 1 <= contract.max_attempts <= 2:
            raise ValueError("Invalid execution budget")
        self.entries[contract.identity] = (contract, handler, evaluator)

    def eligible(self, kind, payload):
        candidates = []
        for identity, (c, _, _) in sorted(self.entries.items()):
            if kind in c.kinds:
                try:
                    validate(payload, c.input_schema)
                    candidates.append(identity)
                except Exception:
                    continue
        return candidates

class Orchestrator:
    def __init__(self, db, client, registry, planner=None):
        if not client or not client.replace("-", "").replace("_", "").isalnum():
            raise ValueError("Client ID must be alphanumeric with optional - or _")
        self.client, self.registry, self.planner = client, registry, planner
        path = Path(db)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        self.db = sqlite3.connect(path, timeout=10, isolation_level=None)
        os.chmod(path, 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS identity (slot INTEGER PRIMARY KEY CHECK(slot=1), client TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tasks (
          id INTEGER PRIMARY KEY, idem TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
          input_hash TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER DEFAULT 0,
          lease TEXT, expires REAL, created REAL NOT NULL, finished REAL,
          route_key TEXT, agent TEXT, mode TEXT, output TEXT, evaluation TEXT, elapsed_ms INTEGER,
          error TEXT, rule_id INTEGER
        );
        CREATE TABLE IF NOT EXISTS adapter_controls (
          agent TEXT PRIMARY KEY, enabled INTEGER NOT NULL, generation INTEGER NOT NULL,
          reason TEXT NOT NULL, changed REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS submissions (
          idem TEXT PRIMARY KEY, input_hash TEXT NOT NULL, task_id INTEGER NOT NULL REFERENCES tasks(id)
        );
        CREATE INDEX IF NOT EXISTS tasks_input_hash ON tasks(input_hash);
        CREATE TABLE IF NOT EXISTS attempt_plans (
          task_id INTEGER NOT NULL REFERENCES tasks(id), attempt INTEGER NOT NULL,
          agent_identity TEXT NOT NULL, plan_hash TEXT NOT NULL, plan TEXT NOT NULL, created REAL NOT NULL,
          PRIMARY KEY(task_id,attempt)
        );
        CREATE TABLE IF NOT EXISTS attempt_grades (
          task_id INTEGER NOT NULL REFERENCES tasks(id), attempt INTEGER NOT NULL,
          agent_identity TEXT NOT NULL, score INTEGER NOT NULL, result TEXT NOT NULL, created REAL NOT NULL,
          PRIMARY KEY(task_id,attempt)
        );
        CREATE TRIGGER IF NOT EXISTS plan_no_update BEFORE UPDATE ON attempt_plans BEGIN SELECT RAISE(ABORT,'immutable plan'); END;
        CREATE TRIGGER IF NOT EXISTS plan_no_delete BEFORE DELETE ON attempt_plans BEGIN SELECT RAISE(ABORT,'immutable plan'); END;
        CREATE TRIGGER IF NOT EXISTS grade_no_update BEFORE UPDATE ON attempt_grades BEGIN SELECT RAISE(ABORT,'immutable grade'); END;
        CREATE TRIGGER IF NOT EXISTS grade_no_delete BEFORE DELETE ON attempt_grades BEGIN SELECT RAISE(ABORT,'immutable grade'); END;
        CREATE TABLE IF NOT EXISTS attempt_lineage (
          task_id INTEGER NOT NULL REFERENCES tasks(id), attempt INTEGER NOT NULL,
          plan_hash TEXT NOT NULL, output_hash TEXT NOT NULL, grade_hash TEXT NOT NULL,
          PRIMARY KEY(task_id,attempt)
        );
        CREATE TRIGGER IF NOT EXISTS lineage_no_update BEFORE UPDATE ON attempt_lineage BEGIN SELECT RAISE(ABORT,'immutable lineage'); END;
        CREATE TRIGGER IF NOT EXISTS lineage_no_delete BEFORE DELETE ON attempt_lineage BEGIN SELECT RAISE(ABORT,'immutable lineage'); END;
        CREATE TABLE IF NOT EXISTS task_dependencies (
          task_id INTEGER NOT NULL REFERENCES tasks(id), parent_id INTEGER NOT NULL REFERENCES tasks(id),
          parent_evidence TEXT NOT NULL, PRIMARY KEY(task_id,parent_id), CHECK(parent_id<task_id)
        );
        CREATE TRIGGER IF NOT EXISTS dependency_no_update BEFORE UPDATE ON task_dependencies BEGIN SELECT RAISE(ABORT,'immutable dependency'); END;
        CREATE TRIGGER IF NOT EXISTS dependency_no_delete BEFORE DELETE ON task_dependencies BEGIN SELECT RAISE(ABORT,'immutable dependency'); END;
        CREATE TABLE IF NOT EXISTS reviews (
          task_id INTEGER PRIMARY KEY REFERENCES tasks(id), accepted INTEGER NOT NULL,
          reviewer TEXT NOT NULL, created REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS rules (
          id INTEGER PRIMARY KEY, route_key TEXT NOT NULL, agent TEXT NOT NULL,
          status TEXT NOT NULL, cutoff INTEGER NOT NULL, created REAL NOT NULL, approved_by TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS active_rule ON rules(route_key) WHERE status='active';
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY, at REAL NOT NULL, event TEXT NOT NULL, details TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memory (
          namespace TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
          owner TEXT NOT NULL, expires REAL NOT NULL, PRIMARY KEY(namespace,key)
        );
        """)
        with self.tx():
            self.db.execute("INSERT OR IGNORE INTO identity VALUES (1,?)", (client,))
            if self.db.execute("SELECT client FROM identity WHERE slot=1").fetchone()[0] != client:
                raise ValueError("Database belongs to a different client")

    @contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def event(self, name, **details):
        self.db.execute("INSERT INTO events(at,event,details) VALUES (?,?,?)",
                        (time.time(), name, encode(details)))

    def submit(self, kind, payload, idem, occurrence=None, *, parents=()):
        if not idem or not self.registry.eligible(kind, payload):
            raise ValueError("Missing idempotency key or no eligible contract")
        if len(encode(payload).encode()) > 100_000:
            raise ValueError("Payload too large")
        if not isinstance(parents,(tuple,list)) or len(parents)>16 or any(type(x) is not int or x<=0 for x in parents) or len(set(parents))!=len(parents):
            raise ValueError("Invalid workflow dependencies")
        with self.tx():
            links=[]
            for parent_id in sorted(parents):
                parent=self.get(parent_id)
                if not self.accepted_current(parent):raise ValueError("Upstream evidence is stale or unaccepted")
                links.append([parent_id,self.evidence_id(parent)])
            if links:
                digest=fingerprint(["workflow-lineage-v1",kind,payload,occurrence,links])
            else:
                digest=fingerprint([kind,payload] if occurrence is None else [kind,payload,occurrence])
            old = self.db.execute("SELECT task_id AS id,input_hash FROM submissions WHERE idem=?", (idem,)).fetchone()
            if not old:
                old = self.db.execute("SELECT id,input_hash FROM tasks WHERE idem=?", (idem,)).fetchone()
            if old:
                if old["input_hash"] != digest:
                    raise ValueError("Idempotency key reused with different input")
                return old["id"]
            duplicate = self.db.execute("SELECT id FROM tasks WHERE input_hash=? ORDER BY id LIMIT 1",(digest,)).fetchone()
            if duplicate:
                self.db.execute("INSERT INTO submissions VALUES (?,?,?)",(idem,digest,duplicate["id"]))
                self.event("deduplicated", task=duplicate["id"])
                return duplicate["id"]
            cur = self.db.execute("INSERT INTO tasks(idem,kind,payload,input_hash,status,created) VALUES (?,?,?,?,?,?)",
                                  (idem,kind,encode(payload),digest,"queued",time.time()))
            self.db.execute("INSERT INTO submissions VALUES (?,?,?)",(idem,digest,cur.lastrowid))
            for parent_id,evidence in links:
                self.db.execute("INSERT INTO task_dependencies VALUES (?,?,?)",(cur.lastrowid,parent_id,evidence))
            self.event("submitted", task=cur.lastrowid, kind=kind,parents=links)
            return cur.lastrowid

    def claim(self):
        now = time.time()
        with self.tx():
            expired = self.db.execute("SELECT id,attempts FROM tasks WHERE status='running' AND expires<=?", (now,)).fetchall()
            for row in expired:
                status = "queued" if row["attempts"] < 2 else "failed"
                self.db.execute("UPDATE tasks SET status=?,lease=NULL,expires=NULL,error='lease_expired' WHERE id=?", (status,row["id"]))
                self.event("lease_expired", task=row["id"], status=status)
            row = self.db.execute("SELECT * FROM tasks WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
            if not row:
                return None
            lease = uuid.uuid4().hex
            self.db.execute("UPDATE tasks SET status='running',attempts=attempts+1,lease=?,expires=? WHERE id=?", (lease, now+LEASE_SECONDS,row["id"]))
            self.event("claimed", task=row["id"])
            return dict(self.db.execute("SELECT * FROM tasks WHERE id=?", (row["id"],)).fetchone())

    def adapter_generation(self,agent):
        row=self.db.execute("SELECT enabled,generation FROM adapter_controls WHERE agent=?",(agent,)).fetchone()
        return (bool(row["enabled"]),row["generation"]) if row else (True,0)

    def set_adapter(self,agent,enabled,owner,reason):
        if agent not in self.registry.entries or type(enabled) is not bool or not owner or not reason:
            raise ValueError("Known agent, owner and reason required")
        with self.tx():
            _,generation=self.adapter_generation(agent)
            self.db.execute("INSERT OR REPLACE INTO adapter_controls VALUES (?,?,?,?,?)",
                            (agent,int(enabled),generation+1,reason,time.time()))
            self.event("adapter_control",agent_identity=f"{self.client}/{agent}",enabled=enabled,generation=generation+1,owner=owner,reason=reason)
            if not enabled:
                for row in self.db.execute("SELECT id FROM rules WHERE agent=? AND status='active'",(agent,)).fetchall():
                    self._revoke(row["id"],"adapter_disabled")

    def adapter_status(self):
        return [{"agent":a,"enabled":self.adapter_generation(a)[0],"generation":self.adapter_generation(a)[1]} for a in sorted(self.registry.entries)]

    def route(self, task):
        payload = json.loads(task["payload"])
        candidates = [a for a in self.registry.eligible(task["kind"],payload) if self.adapter_generation(a)[0]]
        if not candidates:
            raise AdapterStopped("No enabled eligible agent")
        key = fingerprint([POLICY_VERSION,self.registry.revision,task["kind"],
                           [[self.registry.entries[i][0].manifest(),self.adapter_generation(i)[1]] for i in candidates]])
        rule = self.db.execute("SELECT id,agent FROM rules WHERE route_key=? AND status='active'", (key,)).fetchone()
        if rule and rule["agent"] in candidates:
            return key,rule["agent"],"rule",rule["id"]
        if len(candidates)==1:
            return key,candidates[0],"static",None
        if self.planner is None:
            raise ValueError("Multiple eligible agents: configure constrained planner")
        # Planner sees metadata only, not the task payload. It cannot add capabilities.
        chosen = self.planner(task["kind"], [self.registry.entries[i][0].manifest() for i in candidates])
        if chosen not in candidates:
            raise ValueError("Planner chose an ineligible agent")
        return key,chosen,"inference",None

    def run_one(self):
        task = self.claim()
        if not task:
            return None
        started = time.monotonic()
        route_key=agent=mode=rule_id=None
        output=evaluation=None
        status,error="failed","execution_error"
        max_attempts=2
        plan=None
        generation=None
        try:
            route_key,agent,mode,rule_id = self.route(task)
            contract,handler,evaluator = self.registry.entries[agent]
            max_attempts=contract.max_attempts
            # All managed invocations pass through this boundary.
            payload=json.loads(task["payload"])
            validate(payload,contract.input_schema)
            if not self.dependencies_current(task["id"]):raise AdapterStopped("stale upstream evidence")
            identity=f"{self.client}/{agent}"
            enabled,generation=self.adapter_generation(agent)
            if not enabled: raise AdapterStopped("disabled")
            plan={"task":task["id"],"attempt":task["attempts"],"agent_identity":identity,
                  "input_hash":task["input_hash"],"payload_hash":fingerprint(payload),"contract_hash":fingerprint(contract.manifest()),
                  "build_revision":self.registry.revision,"dependencies":self.dependency_links(task["id"]),
                  "policy_version":POLICY_VERSION,"rubric_version":contract.rubric_version,
                  "steps":list(contract.steps),"effects":list(contract.effects),"adapter_generation":generation,
                  "max_seconds":contract.max_seconds,"max_attempts":contract.max_attempts,
                  "output_schema":contract.output_schema,"success_metric":contract.success_metric}
            with self.tx():
                owned=self.db.execute("SELECT 1 FROM tasks WHERE id=? AND lease=? AND status='running' AND expires>?",
                                      (task["id"],task["lease"],time.time())).fetchone()
                if not owned: raise RuntimeError("Lost lease before execution")
                self.db.execute("INSERT INTO attempt_plans VALUES (?,?,?,?,?,?)",
                                (task["id"],task["attempts"],identity,fingerprint(plan),encode(plan),time.time()))
                self.event("plan_frozen",task=task["id"],attempt=task["attempts"],agent_identity=identity,plan_hash=fingerprint(plan))
            def record(event):
                with self.tx():
                    self.event("operation",task=task["id"],attempt=task["attempts"],agent_identity=identity,**event)
            def permitted():
                return self.adapter_generation(agent)==(True,generation) and self.db.execute("SELECT 1 FROM tasks WHERE id=? AND lease=? AND status='running' AND expires>?",(task["id"],task["lease"],time.time())).fetchone() is not None
            def invoke(payload):
                if not permitted(): raise AdapterStopped("disabled or stale lease")
                if isinstance(handler,ProcessAdapter): return handler.invoke(payload,permitted)
                return handler(payload)  # trusted in-process test fixtures only
            gate=ExecutionGate(plan,record,{"execute":invoke})
            output=gate.execute("execute",payload)
            evaluation=grade(contract,plan,gate.actual,payload,output,evaluator)
            if not gate.complete():
                evaluation["passed"]=False
                evaluation["score"]=0
            if time.monotonic()-started > contract.max_seconds:
                raise TimeoutError("Execution budget exceeded")
            status="review" if evaluation["passed"] else ("queued" if task["attempts"] < max_attempts else "failed")
            error=None if evaluation["passed"] else "rubric_failed"
            if not evaluation["passed"]: output=None
        except Exception as exc:
            # Do not expose raw exception strings or payloads to telemetry.
            error=type(exc).__name__
            output=None
            evaluation={"passed":False,"score":0,"error":error} if plan else None
            if isinstance(exc,AdapterStopped):
                status="blocked"
            elif task["attempts"] < max_attempts:
                status="queued"
        elapsed=int((time.monotonic()-started)*1000)
        with self.tx():
            if agent and generation is not None and (self.adapter_generation(agent)!=(True,generation) or not self.dependencies_current(task["id"])):
                status,error,output="blocked","AdapterStopped",None
                evaluation={"passed":False,"score":0,"error":error}
            if plan and evaluation is not None:
                self.db.execute("INSERT INTO attempt_grades VALUES (?,?,?,?,?,?)", (task["id"],task["attempts"],plan["agent_identity"],evaluation["score"],encode(evaluation),time.time()))
            if status=="review" and plan and evaluation and evaluation.get("passed") and output is not None:
                self.db.execute("INSERT INTO attempt_lineage VALUES (?,?,?,?,?)",(task["id"],task["attempts"],fingerprint(plan),fingerprint(output),fingerprint(evaluation)))
            cur=self.db.execute("""UPDATE tasks SET status=?,route_key=?,agent=?,mode=?,rule_id=?,output=?,
                evaluation=?,elapsed_ms=?,error=?,finished=?,lease=NULL,expires=NULL
                WHERE id=? AND lease=? AND status='running' AND expires>?""",
                (status,route_key,agent,mode,rule_id,encode(output) if output is not None else None,
                 encode(evaluation) if evaluation is not None else None,elapsed,error,time.time(),
                 task["id"],task["lease"],time.time()))
            if cur.rowcount != 1:
                raise RuntimeError("Lost lease; stale result discarded")
            self.event("execution",task=task["id"],agent=agent,mode=mode,status=status,elapsed_ms=elapsed,error=error)
            if rule_id and status in ("failed","queued","blocked"):
                self._revoke(rule_id,"execution_failure")
        return task["id"]

    def dependency_links(self,task_id):
        return [[r["parent_id"],r["parent_evidence"]] for r in self.db.execute(
            "SELECT parent_id,parent_evidence FROM task_dependencies WHERE task_id=? ORDER BY parent_id",(task_id,))]

    def evidence_id(self,task):
        row=self.db.execute("SELECT * FROM attempt_lineage WHERE task_id=? AND attempt=?",(task["id"],task["attempts"])).fetchone()
        if not row:raise ValueError("Missing immutable attempt lineage")
        return fingerprint([self.client,task["id"],task["attempts"],row["plan_hash"],row["output_hash"],row["grade_hash"]])

    def accepted_current(self,task,depth=0):
        if not task or task["status"]!="succeeded":return False
        review=self.db.execute("SELECT accepted FROM reviews WHERE task_id=?",(task["id"],)).fetchone()
        return bool(review and review["accepted"]==1 and self.output_current(task,depth))

    def dependencies_current(self,task_id,depth=0):
        if depth>=32:return False
        for parent_id,evidence in self.dependency_links(task_id):
            parent=self.get(parent_id)
            if not self.accepted_current(parent,depth+1) or self.evidence_id(parent)!=evidence:return False
        return True

    def output_current(self,task,depth=0):
        if not task or depth>=32 or task["agent"] not in self.registry.entries or task["status"] not in ("review","succeeded"):
            return False
        try:
            args=(task["id"],task["attempts"])
            plan_row=self.db.execute("SELECT * FROM attempt_plans WHERE task_id=? AND attempt=?",args).fetchone()
            grade_row=self.db.execute("SELECT * FROM attempt_grades WHERE task_id=? AND attempt=?",args).fetchone()
            line=self.db.execute("SELECT * FROM attempt_lineage WHERE task_id=? AND attempt=?",args).fetchone()
            if not plan_row or not grade_row or not line:return False
            plan=json.loads(plan_row["plan"]); grade_result=json.loads(grade_row["result"])
            contract=self.registry.entries[task["agent"]][0]
            identity=f"{self.client}/{task['agent']}"
            return bool(
                plan["task"]==task["id"] and plan["attempt"]==task["attempts"] and
                plan["agent_identity"]==plan_row["agent_identity"]==grade_row["agent_identity"]==identity and
                plan["policy_version"]==POLICY_VERSION and plan["build_revision"]==self.registry.revision and
                plan["contract_hash"]==fingerprint(contract.manifest()) and plan["rubric_version"]==contract.rubric_version and
                plan["input_hash"]==task["input_hash"] and plan["payload_hash"]==fingerprint(json.loads(task["payload"])) and
                self.adapter_generation(task["agent"])==(True,plan["adapter_generation"]) and
                fingerprint(plan)==plan_row["plan_hash"]==line["plan_hash"] and
                fingerprint(json.loads(task["output"]))==line["output_hash"] and
                fingerprint(json.loads(task["evaluation"]))==fingerprint(grade_result)==line["grade_hash"] and
                grade_result["passed"] is True and grade_result["score"]==grade_row["score"]==100 and
                plan["dependencies"]==self.dependency_links(task["id"]) and self.dependencies_current(task["id"],depth))
        except (ValueError,TypeError,KeyError,IndexError,sqlite3.Error):
            return False

    def review(self, task_id, accepted, reviewer):
        if not reviewer or type(accepted) is not bool:
            raise ValueError("Owner review required")
        with self.tx():
            t=self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not t or t["status"]!="review":
                raise ValueError("Task is not awaiting review")
            if accepted and not self.output_current(t):
                raise ValueError("Agent quarantined or stale/missing evidence; output cannot be accepted")
            self.db.execute("INSERT INTO reviews VALUES (?,?,?,?)",(task_id,int(accepted),reviewer,time.time()))
            self.db.execute("UPDATE tasks SET status=? WHERE id=?",("succeeded" if accepted else "rejected",task_id))
            self.event("reviewed",task=task_id,accepted=accepted,reviewer=reviewer)
            if t["rule_id"] and not accepted:
                self._revoke(t["rule_id"],"owner_rejected")

    def _observations(self,key,cutoff=0,upper=None):
        sql="""SELECT t.id,t.agent,t.input_hash,t.status,t.mode,r.accepted FROM tasks t
               LEFT JOIN reviews r ON r.task_id=t.id
               WHERE t.route_key=? AND t.id>?"""
        args=[key,cutoff]
        if upper is not None:
            sql+=" AND t.id<=?"; args.append(upper)
        return self.db.execute(sql+" ORDER BY t.id",args).fetchall()

    @staticmethod
    def _evidence(rows,agent,minimum):
        # Conservative: every observation must be independently reviewed, accepted,
        # inference-routed to this same agent, and distinct in input.
        return (len({r["input_hash"] for r in rows})>=minimum and
                all(r["status"]=="succeeded" and r["accepted"]==1 and
                    r["mode"]=="inference" and r["agent"]==agent for r in rows))

    def propose(self, task_id):
        with self.tx():
            t=self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not t or t["mode"]!="inference" or t["status"]!="succeeded":
                raise ValueError("Select a reviewed inference task")
            rows=self._observations(t["route_key"],upper=task_id)
            if not self._evidence(rows,t["agent"],TRAIN_COUNT):
                raise ValueError("Insufficient clean, distinct, owner-reviewed training evidence")
            cur=self.db.execute("INSERT INTO rules(route_key,agent,status,cutoff,created) VALUES (?,?,?,?,?)",
                                (t["route_key"],t["agent"],"candidate",task_id,time.time()))
            self.event("rule_proposed",rule=cur.lastrowid,agent=t["agent"])
            return cur.lastrowid

    def promote(self, rule_id, approver):
        if not approver:
            raise ValueError("Owner approval required")
        with self.tx():
            rule=self.db.execute("SELECT * FROM rules WHERE id=? AND status='candidate'",(rule_id,)).fetchone()
            if not rule:
                raise ValueError("Candidate not found")
            training=self._observations(rule["route_key"],upper=rule["cutoff"])
            holdout=self._observations(rule["route_key"],cutoff=rule["cutoff"])
            if (not self._evidence(training,rule["agent"],TRAIN_COUNT) or
                not self._evidence(holdout,rule["agent"],HOLDOUT_COUNT) or
                {r["input_hash"] for r in training} & {r["input_hash"] for r in holdout}):
                raise ValueError("Independent holdout gate not satisfied")
            self.db.execute("UPDATE rules SET status='active',approved_by=? WHERE id=?",(approver,rule_id))
            self.event("rule_promoted",rule=rule_id,approver=approver)

    def _revoke(self,rule_id,reason):
        self.db.execute("UPDATE rules SET status='revoked' WHERE id=? AND status='active'",(rule_id,))
        self.event("rule_revoked",rule=rule_id,reason=reason)

    def revoke(self,rule_id,owner):
        if not owner:
            raise ValueError("Owner required")
        with self.tx():
            self._revoke(rule_id,"owner:"+owner)

    def remember(self,namespace,key,value,owner,ttl_seconds=86400):
        if not namespace or not key or not owner or not 0 < ttl_seconds <= 30*86400:
            raise ValueError("Explicit owner, namespace and bounded TTL required")
        if len(encode(value)) > 4096:
            raise ValueError("Memory record too large")
        with self.tx():
            self.db.execute("INSERT OR REPLACE INTO memory VALUES (?,?,?,?,?)",
                            (namespace,key,encode(value),owner,time.time()+ttl_seconds))
            self.event("memory_written",namespace=namespace,key=key,owner=owner)

    def recall(self,namespace,key):
        row=self.db.execute("SELECT value FROM memory WHERE namespace=? AND key=? AND expires>?",
                            (namespace,key,time.time())).fetchone()
        return json.loads(row[0]) if row else None

    def attempt_metrics(self):
        return [dict(row) for row in self.db.execute("SELECT agent_identity,count(*) AS attempts,round(avg(score),1) AS avg_score,sum(CASE WHEN score=100 THEN 1 ELSE 0 END) AS full_passes FROM attempt_grades GROUP BY agent_identity")]

    def metrics(self):
        return [dict(row) for row in self.db.execute("""SELECT agent,mode,status,count(*) AS tasks,
                round(avg(elapsed_ms),1) AS avg_ms FROM tasks GROUP BY agent,mode,status ORDER BY agent,mode,status""")]

    def get(self,task_id):
        row=self.db.execute("SELECT * FROM tasks WHERE id=?",(task_id,)).fetchone()
        return dict(row) if row else None
