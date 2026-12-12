"""Independent, deterministic execution gates. No model or agent self-grading."""
from jsonschema import validate

def grade(contract, plan, actual, payload, output, rubric, output_validator=None):
    expected=plan["steps"]
    completed=[e["step"] for e in actual if e["phase"]=="completed"]
    started=[e["step"] for e in actual if e["phase"]=="started"]
    checks={"plan_conformance":started==expected and completed==expected,
            "output_schema":False,"rubric":False}
    details={}
    try:
        if output_validator is not None:
            output_validator.validate(output)
        else:
            validate(output,contract.output_schema)
        checks["output_schema"]=True
        result=rubric(payload,output)
        if isinstance(result,dict) and type(result.get("passed")) is bool:
            checks["rubric"]=result["passed"]
            details=result
    except Exception:
        pass
    return {"passed":all(checks.values()),"score":round(100*sum(checks.values())/len(checks)),
            "checks":checks,"rubric_result":details,
            "rubric_version":contract.rubric_version,"expected_steps":expected,
            "actual_steps":completed}

class PlanViolation(RuntimeError):
    pass

class ExecutionGate:
    """Trusted host supplies callables; downstream code cannot declare new steps."""
    def __init__(self,plan,record,operations):
        self.plan=plan
        self.record=record
        self.operations=operations
        self.actual=[]
        self.index=0
        self.violated=False

    def emit(self,step,phase,**fields):
        event={"step":step,"phase":phase,**fields}
        self.record(event)
        self.actual.append(event)

    def execute(self,step,*args,**kwargs):
        if (self.index>=len(self.plan["steps"]) or
            self.plan["steps"][self.index]!=step or step not in self.operations):
            self.violated=True
            self.emit(step,"denied")
            raise PlanViolation("Unplanned operation")
        self.emit(step,"started")
        try:
            result=self.operations[step](*args,**kwargs)
        except Exception:
            self.emit(step,"failed")
            raise
        self.emit(step,"completed")
        self.index+=1
        return result

    def complete(self):
        return not self.violated and self.index==len(self.plan["steps"])
