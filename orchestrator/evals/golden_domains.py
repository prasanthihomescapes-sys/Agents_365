"""Known-answer synthetic transactions owned by evaluation layer."""
from evals.meeting import GOLDEN_TRANSCRIPT
CASES={
"life-management":("personal","life.reminders",{"as_of":"2026-11-28","tasks":[{"id":"bill-1","category":"bill","due":"2026-11-29","lead_days":2,"done":False},{"id":"exercise-1","category":"exercise","due":"2026-11-28","lead_days":0,"done":False},{"id":"trip-1","category":"travel","due":"2026-12-10","lead_days":14,"done":False},{"id":"done-1","category":"errand","due":"2026-11-28","lead_days":0,"done":True}]},{"reminders":[{"id":"exercise-1","category":"exercise","days_remaining":0},{"id":"bill-1","category":"bill","days_remaining":1},{"id":"trip-1","category":"travel","days_remaining":12}]}),
"personal-finance":("personal","finance.summary",{"currency":"INR","budget_minor":200000,"expenses":[{"id":"a","amount_minor":50000},{"id":"b","amount_minor":70000}]},{"currency":"INR","expense_total_minor":120000,"remaining_minor":80000}),
"learning-growth":("personal","learning.progress",{"modules":[{"id":str(i),"done":i<3} for i in range(5)]},{"completed":3,"total":5,"completion_bps":6000,"next_module":"3"}),
"executive-operations":("business","executive.meeting",{"transcript":GOLDEN_TRANSCRIPT,"demo":True,"as_of":"2026-11-28"},None),
"business-growth":("business","growth.pipeline",{"leads":[{"id":str(i),"stage":"won" if i<2 else "open","followup_due":i==2} for i in range(10)]},{"leads":10,"won":2,"conversion_bps":2000,"followup_ids":["2"]}),
"business-operations":("business","operations.variance",{"currency":"INR","projects":[{"id":"project-1","planned_days":10,"actual_days":12,"planned_cost_minor":100000,"actual_cost_minor":110000}]},{"currency":"INR","variances":[{"id":"project-1","schedule_days":2,"cost_minor":10000}]}),
}
