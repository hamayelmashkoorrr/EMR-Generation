"""Offline checker for the RA-PA v3 modules (no Java needed).

1) STRUCTURE: every transition target exists, distributions sum to 1, referenced states exist,
   submodule paths exist.
2) SIMULATION: a small re-implementation of the GMF states these modules use. It walks many
   synthetic patients, tracking the open encounter, medications and observations, and flags:
   - a Delay reached while a visit is still open (the v2 'open visit' bug)
   - clinical entries written with no open visit
   - an Encounter started while another is open
3) RULES: on each simulated chart, checks the RA criteria from the combined rule records and
   prints pass/fail counts per test scenario.

Usage: python3 check_ra_modules.py <modules_dir> [n_patients]
"""
import json, os, random, sys
from collections import Counter, defaultdict
from datetime import date, timedelta

MODS = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 3000
FILES = {"base": "rheumatoid_arthritis.json",
         "rheumatology/ra_biologic_escalation": "rheumatology/ra_biologic_escalation.json",
         "rheumatology/ra_biologic_dose": "rheumatology/ra_biologic_dose.json"}
modules = {k: json.load(open(os.path.join(MODS, f))) for k, f in FILES.items()}
KNOWN_EXTERNAL = {"encounter/vitals"}
problems = []

# ------------------------------------------------------------------ 1. structure
def targets(s):
    if "direct_transition" in s:
        yield s["direct_transition"]
    for key in ("distributed_transition", "conditional_transition"):
        for t in s.get(key, []):
            yield t["transition"]
    for t in s.get("complex_transition", []):
        if "transition" in t:
            yield t["transition"]
        for d in t.get("distributions", []):
            yield d["transition"]

for mname, m in modules.items():
    S = m["states"]
    if "Initial" not in S:
        problems.append(f"{mname}: no Initial")
    for n, s in S.items():
        if s["type"] != "Terminal" and not any(k in s for k in (
                "direct_transition", "distributed_transition", "conditional_transition", "complex_transition")):
            problems.append(f"{mname}.{n}: no transition")
        for t in targets(s):
            if t not in S:
                problems.append(f"{mname}.{n}: unknown target {t}")
        if "distributed_transition" in s:
            tot = sum(d["distribution"] for d in s["distributed_transition"])
            if abs(tot - 1) > 1e-9:
                problems.append(f"{mname}.{n}: distributions sum {tot}")
        if "conditional_transition" in s and "condition" in s["conditional_transition"][-1]:
            problems.append(f"{mname}.{n}: conditional_transition has no fallback (may stall)")
        for ref in ("medication_order", "condition_onset", "careplan", "target_encounter"):
            if ref in s and s[ref] not in S:
                problems.append(f"{mname}.{n}: {ref} -> missing state {s[ref]}")
        if s["type"] == "CallSubmodule" and s["submodule"] not in modules and s["submodule"] not in KNOWN_EXTERNAL:
            problems.append(f"{mname}.{n}: unknown submodule {s['submodule']}")
        if s["type"] == "MedicationEnd" and "reason" in s and set(s["reason"]) != {"system", "code", "display"}:
            problems.append(f"{mname}.{n}: reason must have system/code/display")
    # reachability
    seen, todo = set(), ["Initial"]
    while todo:
        x = todo.pop()
        if x in seen or x not in S:
            continue
        seen.add(x)
        todo.extend(targets(S[x]))
    for n in S:
        if n not in seen:
            problems.append(f"{mname}.{n}: unreachable")

# ------------------------------------------------------------------ 2. simulation
NEEDS_VISIT = {"Observation", "MedicationOrder", "AllergyOnset", "CarePlanStart"}


class Patient:
    def __init__(self, rng, start):
        self.rng, self.t = rng, start
        self.attr, self.weight = {}, rng.uniform(45, 150)
        self.open_enc = None
        self.encs, self.meds, self.admins, self.obs, self.allergies = [], [], [], [], []
        self.issues = []


def cond_ok(p, c):
    ct = c["condition_type"]
    if ct == "Date":
        y = p.t.year
        return {"<": y < c["year"], ">=": y >= c["year"], ">": y > c["year"], "<=": y <= c["year"]}[c["operator"]]
    if ct == "Attribute":
        v, r, op = p.attr.get(c["attribute"]), c["value"], c["operator"]
        if v is None:
            return False
        return {"==": v == r, "!=": v != r, ">=": v >= r, "<=": v <= r, "<": v < r, ">": v > r}[op]
    if ct == "Vital Sign":
        v = p.weight
        return {"<": v < c["value"], "<=": v <= c["value"], ">": v > c["value"], ">=": v >= c["value"]}[c["operator"]]
    if ct == "And":
        return all(cond_ok(p, x) for x in c["conditions"])
    if ct == "Or":
        return any(cond_ok(p, x) for x in c["conditions"])
    raise ValueError(ct)


def nxt(p, s):
    if "direct_transition" in s:
        return s["direct_transition"]
    if "distributed_transition" in s:
        r, acc = p.rng.random(), 0
        for d in s["distributed_transition"]:
            acc += d["distribution"]
            if r < acc:
                return d["transition"]
        return s["distributed_transition"][-1]["transition"]
    for t in s["conditional_transition"]:
        if "condition" not in t or cond_ok(p, t["condition"]):
            return t["transition"]
    return None


def run(p, mname, until_terminal=True):
    S, cur, steps = modules[mname]["states"], "Initial", 0
    while True:
        steps += 1
        if steps > 5000:
            p.issues.append(f"{mname}: infinite loop near {cur}")
            return
        s = S[cur]
        ty = s["type"]
        where = f"{mname}.{cur}"
        if ty in NEEDS_VISIT and p.open_enc is None:
            p.issues.append(f"{where}: {ty} with no open visit")
        if ty == "Terminal":
            return
        if ty == "Delay":
            if p.open_enc is not None:
                p.issues.append(f"{where}: Delay while visit '{p.open_enc['name']}' is open")
            if "exact" in s:
                q, u = s["exact"]["quantity"], s["exact"]["unit"]
            else:
                q, u = p.rng.uniform(s["range"]["low"], s["range"]["high"]), s["range"]["unit"]
            p.t += timedelta(days=q * {"weeks": 7, "months": 30.44, "years": 365.25, "days": 1}[u])
        elif ty == "Encounter":
            if p.open_enc is not None:
                p.issues.append(f"{where}: Encounter while '{p.open_enc['name']}' still open")
            p.open_enc = {"name": cur, "date": p.t,
                          "specialty": modules[mname].get("specialty", "GENERAL PRACTICE")}
            p.encs.append(p.open_enc)
        elif ty == "EncounterEnd":
            if p.open_enc is None:
                p.issues.append(f"{where}: EncounterEnd with no open visit")
            p.open_enc = None
        elif ty == "MedicationOrder":
            code = s["codes"][0]["code"]
            dose = s.get("prescription", {}).get("dosage", {})
            rec = {"code": code, "display": s["codes"][0]["display"], "start": p.t, "stop": None,
                   "dose": dose.get("amount"), "unit": dose.get("dose_unit"), "every_weeks": dose.get("period"),
                   "state": cur, "stop_reason": None, "specialty": p.open_enc and p.open_enc["specialty"]}
            if s.get("administration"):
                rec["stop"] = p.t
                p.admins.append(rec)
            else:
                if any(m["code"] == code and m["stop"] is None for m in p.meds):
                    p.issues.append(f"{where}: order for {code} while one is active (Synthea would reuse it)")
                p.meds.append(rec)
        elif ty == "MedicationEnd":
            codes = [c["code"] for c in s.get("codes", [])]
            for m in p.meds:
                if m["stop"] is None and (m["state"] == s.get("medication_order") or m["code"] in codes):
                    m["stop"] = p.t
                    m["stop_reason"] = s.get("reason", {"code": "182840001"})["code"]
        elif ty == "Observation":
            lo, hi = s["range"]["low"], s["range"]["high"]
            p.obs.append({"code": s["codes"][0]["code"], "value": round(p.rng.uniform(lo, hi), 1), "date": p.t})
        elif ty == "AllergyOnset":
            p.allergies.append({"code": s["codes"][0]["code"], "type": s.get("allergy_type"), "date": p.t})
        elif ty == "SetAttribute":
            p.attr[s["attribute"]] = s["value"]
        elif ty == "Counter":
            p.attr[s["attribute"]] = p.attr.get(s["attribute"], 0) + (s.get("amount", 1) if s["action"] == "increment" else -s.get("amount", 1))
        elif ty == "CallSubmodule":
            if s["submodule"] == "encounter/vitals":
                if p.open_enc is None:
                    p.issues.append(f"{where}: vitals with no open visit")
                p.obs.append({"code": "29463-7", "value": p.weight, "date": p.t})
            else:
                run(p, s["submodule"])
        elif ty == "ConditionOnset":
            p.attr[s.get("assign_to_attribute", cur)] = "RA"
        cur = nxt(p, s)


# ------------------------------------------------------------------ 3. rule checks (RA only)
RXN = {"105585": "methotrexate", "1790546": "inflectra", "213361": "remicade",
       "795081": "cimzia", "616015": "orencia", "1431647": "simponi_aria"}
TNF_ETC = {"inflectra", "remicade", "cimzia", "orencia", "simponi_aria"}
LABEL = {  # requested drug -> (allowed mg function of weight, interval weeks, loading weeks)
    "cimzia": (lambda w: {400}, 4, [0, 2, 4]),
    "orencia": (lambda w: {500} if w < 60 else ({750} if w <= 100 else {1000}), 4, [0, 2, 4]),
    "simponi_aria": (lambda w: None, 8, [0, 4]),
}


def evaluate(p):
    req = p.attr.get("ra_bio_drug")
    if not req:
        return None
    rq = [m for m in p.meds if RXN.get(m["code"]) == req][0]
    t0 = rq["start"]
    res = {}
    cdais = [o for o in p.obs if o["code"] == "75847-4"]
    before = [o for o in cdais if o["date"] <= t0]
    after = [o for o in cdais if o["date"] > t0]
    res["diagnosis_ra_active (CDAI>22 at request)"] = bool(before) and before[-1]["value"] > 22
    mtx = [m for m in p.meds if m["code"] == "105585"]
    mtx_days = (min(t0, max((m["stop"] or t0) for m in mtx)) - min(m["start"] for m in mtx)).days if mtx else 0
    mtx_max = any(m["dose"] and m["dose"] >= 20 and m["start"] < t0 for m in mtx)
    res["dmard_trial >=90d"] = mtx_days >= 90
    res["dmard_trial at max dose (20 mg/wk)"] = mtx_days >= 90 and mtx_max
    inflix = [m for m in p.meds if RXN.get(m["code"]) in ("inflectra", "remicade") and m["start"] < t0]
    res["tried infliximab (any)"] = bool(inflix)
    res["tried preferred infliximab biosimilar (BSCA)"] = any(RXN[m["code"]] == "inflectra" for m in inflix)
    res["infliximab stop reason = ineffective"] = any(m["stop_reason"] == "182841002" for m in inflix)
    active_other = [m for m in p.meds if RXN.get(m["code"]) in TNF_ETC and RXN[m["code"]] != req
                    and m["start"] <= t0 and (m["stop"] is None or m["stop"] > t0)]
    res["no concurrent biologic at start"] = not active_other
    res["prescriber rheumatology"] = rq["specialty"] == "RHEUMATOLOGY"
    # dosing
    w = [o for o in p.obs if o["code"] == "29463-7" and o["date"] <= t0][-1]["value"]
    gives = sorted([a for a in p.admins if RXN.get(a["code"]) == req], key=lambda a: a["start"])
    weeks = [round((a["start"] - t0).days / 7) for a in gives]
    allowed, every, loading = LABEL[req]
    if req == "simponi_aria":
        dose_ok = all(a["dose"] <= 2 * w + 1e-9 for a in gives)
    else:
        dose_ok = all(a["dose"] in allowed(w) for a in gives)
    sched_ok = weeks[:len(loading)] == loading and all(
        b - a == every for a, b in zip(weeks[len(loading) - 1:], weeks[len(loading):]))
    res["dosing per label (dose, units, schedule)"] = dose_ok and sched_ok and all(a["unit"] == "mg" for a in gives)
    mtx_on = any(m["start"] <= t0 and m["stop"] is None for m in mtx)
    intol = any(a["code"] == "6851" for a in p.allergies)
    res["simponi: MTX concurrent or intolerance documented"] = (req != "simponi_aria") or mtx_on or intol
    res["continuation: >=6 months on drug"] = bool(weeks) and weeks[-1] >= 26
    res["continuation: CDAI improved from baseline"] = (bool(after) and bool(before)
        and after[-1]["value"] <= 22 < before[-1]["value"])  # dropped out of high activity
    return res


def main():
    rng = random.Random(42)
    per_scen = defaultdict(Counter)
    totals, drug_c, scen_c, issues = Counter(), Counter(), Counter(), Counter()
    visits = []
    for i in range(N):
        start = date(1920, 1, 1) + timedelta(days=rng.uniform(0, 365.25 * 70))
        p = Patient(rng, start)
        run(p, "base")
        for x in p.issues:
            issues[x.split(":")[0] + ":" + x.split(":")[1][:70]] += 1
        r = evaluate(p)
        if r is None:
            continue
        sc = p.attr.get("ra_pa_test_scenario")
        scen_c[sc] += 1
        drug_c[p.attr["ra_bio_drug"]] += 1
        visits.append(len(p.encs))
        for k, v in r.items():
            per_scen[sc][(k, v)] += 1
    print("STRUCTURE PROBLEMS:", len(problems))
    for x in problems:
        print("  -", x)
    print("SIMULATION ISSUES:", sum(issues.values()))
    for k, v in issues.most_common(15):
        print(f"  {v:5d}  {k}")
    print(f"\npatients reaching a biologic: {sum(scen_c.values())} of {N}")
    print("drugs:", dict(drug_c))
    print("scenarios:", dict(scen_c))
    print(f"RA visits per escalated patient: min {min(visits)}, max {max(visits)}, mean {sum(visits)/len(visits):.1f}")
    keys = sorted({k for c in per_scen.values() for (k, _) in c})
    print("\nCriterion results (count FAILING) per scenario:")
    hdr = ["criterion".ljust(52)] + [s[:14].rjust(15) for s in sorted(scen_c)]
    print("".join(hdr))
    for k in keys:
        row = [k.ljust(52)]
        for s in sorted(scen_c):
            row.append(f"{per_scen[s][(k, False)]:>6}/{scen_c[s]:<8}".rjust(15))
        print("".join(row))


main()
