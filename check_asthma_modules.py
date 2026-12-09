"""Offline checker for the Asthma-PA modules (no Java needed).

1) STRUCTURE  every transition target / referenced state / submodule exists, distributions sum to 1,
              no unreachable states, every MedicationOrder with a dosage has a duration that divides
              evenly by its period (the RA cost-code crash).
2) SIMULATION walks synthetic patients through asthma.json + submodules and flags open-visit problems.
3) RULES      checks each simulated biologic patient against the Xolair / Tezspire attribute lists.

Usage: python3 check_asthma_modules.py <modules_dir> [n_patients]
"""
import json, os, random, sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from fractions import Fraction

MODS = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 5000
names = ["asthma", "pulmonology/asthma_biologic_escalation", "pulmonology/asthma_biologic_dose",
         "pulmonology/asthma_visit_allergist", "pulmonology/asthma_visit_pulmonologist", "pulmonology/asthma_visit_gp"]
modules = {n: json.load(open(os.path.join(MODS, n + ".json"))) for n in names}
EXTERNAL = {"encounter/vitals", "medications/maintenance_inhaler", "medications/emergency_inhaler"}
problems = []
DAYS = {"days": 1, "weeks": 7, "months": 30, "years": 365}


def targets(s):
    if "direct_transition" in s:
        yield s["direct_transition"]
    for k in ("distributed_transition", "conditional_transition"):
        for t in s.get(k, []):
            yield t["transition"]


for mn, m in modules.items():
    S = m["states"]
    for n, s in S.items():
        if s["type"] != "Terminal" and not any(k in s for k in ("direct_transition", "distributed_transition",
                                                                 "conditional_transition", "complex_transition")):
            problems.append(f"{mn}.{n}: no transition")
        for t in targets(s):
            if t not in S:
                problems.append(f"{mn}.{n}: unknown target {t}")
        if "distributed_transition" in s and abs(sum(d["distribution"] for d in s["distributed_transition"]) - 1) > 1e-6:
            problems.append(f"{mn}.{n}: distributions do not sum to 1")
        if "conditional_transition" in s and "condition" in s["conditional_transition"][-1]:
            problems.append(f"{mn}.{n}: conditional without fallback")
        for ref in ("medication_order", "condition_onset", "careplan", "target_encounter"):
            if ref in s and s[ref] not in S:
                problems.append(f"{mn}.{n}: {ref} -> missing {s[ref]}")
        if s["type"] == "CallSubmodule" and s["submodule"] not in modules and s["submodule"] not in EXTERNAL:
            problems.append(f"{mn}.{n}: unknown submodule {s['submodule']}")
        if s["type"] == "MedicationOrder" and "dosage" in s.get("prescription", {}):
            d = s["prescription"]["dosage"]
            du = s["prescription"].get("duration")
            if not du:
                problems.append(f"{mn}.{n}: dosage without duration (Synthea cost crash)")
            else:
                q = Fraction(DAYS[du["unit"]] * du["quantity"], DAYS[d["unit"]] * d["period"])
                den = q.denominator
                for p in (2, 5):
                    while den % p == 0:
                        den //= p
                if den != 1:
                    problems.append(f"{mn}.{n}: duration/period not exact")
            if "dose_unit" not in d:
                problems.append(f"{mn}.{n}: dosage without dose_unit")
    seen, todo = set(), ["Initial"]
    while todo:
        x = todo.pop()
        if x in seen or x not in S:
            continue
        seen.add(x)
        todo.extend(targets(S[x]))
    for n in S:
        if n not in seen:
            problems.append(f"{mn}.{n}: unreachable")

# ---------------------------------------------------------------------------------- simulation
SPEC = {"pulmonology/asthma_visit_allergist": "ALLERGY", "pulmonology/asthma_visit_pulmonologist": "PULM",
        "pulmonology/asthma_visit_gp": "GP"}
NEEDS_VISIT = {"Observation", "MedicationOrder", "Procedure", "CarePlanStart"}


class P:
    def __init__(s, rng, birth):
        s.rng, s.birth, s.t = rng, birth, birth
        s.attr = {"atopic": True} if rng.random() < 0.5 else {}
        s.weight = rng.uniform(32, 145)
        s.enc = None
        s.encs, s.meds, s.admins, s.obs, s.procs, s.conds, s.issues = [], [], [], [], [], [], []
        s.payer_by_year = {}

    def age(s):
        return (s.t - s.birth).days / 365.25

    def payer(s):
        y = s.t.year
        if y not in s.payer_by_year:
            a = s.age()
            if a >= 65:
                p = "Humana Medicare Advantage"
            elif s.rng.random() < 0.2:
                p = "Blue Shield of California Medi-Cal"
            else:
                p = s.rng.choice(["UnitedHealthcare Commercial", "Cigna Commercial", "Blue Shield of California Commercial"])
            s.payer_by_year[y] = p
        s.attr["payer_name"] = s.payer_by_year[y]
        return s.payer_by_year[y]


def cmp(v, op, r):
    return {"==": v == r, "!=": v != r, ">=": v >= r, "<=": v <= r, "<": v < r, ">": v > r}[op]


def cond(p, c):
    t = c["condition_type"]
    if t == "And":
        return all(cond(p, x) for x in c["conditions"])
    if t == "Or":
        return any(cond(p, x) for x in c["conditions"])
    if t == "Not":
        return not cond(p, c["condition"])
    if t == "Date":
        return cmp(p.t.year, c["operator"], c["year"])
    if t == "Age":
        return cmp(p.age(), c["operator"], c["quantity"])
    if t == "Vital Sign":
        return cmp(p.weight, c["operator"], c["value"])
    if t == "Attribute":
        p.payer()
        v = p.attr.get(c["attribute"])
        if c["operator"] == "is nil":
            return v is None
        if c["operator"] == "is not nil":
            return v is not None
        return v is not None and cmp(v, c["operator"], c["value"])
    raise ValueError(t)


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
        if "condition" not in t or cond(p, t["condition"]):
            return t["transition"]


END = date(2026, 12, 1)


def run(p, mn):
    S, cur, steps = modules[mn]["states"], "Initial", 0
    while True:
        steps += 1
        if steps > 20000 or p.t > END:
            return "stop"
        s, ty = S[cur], S[cur]["type"]
        where = f"{mn}.{cur}"
        if ty in NEEDS_VISIT and p.enc is None:
            p.issues.append(f"{where}: {ty} with no open visit")
        if ty == "Terminal":
            return "ok"
        if ty == "Delay":
            if p.enc is not None and p.enc["class"] != "inpatient":
                p.issues.append(f"{where}: Delay while {p.enc['class']} visit open")
            q, u = (s["exact"]["quantity"], s["exact"]["unit"]) if "exact" in s else \
                (p.rng.uniform(s["range"]["low"], s["range"]["high"]), s["range"]["unit"])
            p.t += timedelta(days=7 * max(1, -(-q * DAYS[u] // 7)))   # Synthea moves in 7-day steps
        elif ty == "Encounter":
            if s.get("wellness"):
                pass
            else:
                if p.enc is not None:
                    p.issues.append(f"{where}: visit opened while another is open")
                p.enc = {"class": s.get("encounter_class"), "code": s["codes"][0]["code"], "date": p.t,
                         "spec": SPEC.get(mn, "GP"), "payer": p.payer()}
                p.encs.append(p.enc)
        elif ty == "EncounterEnd":
            if p.enc is None and not cur.startswith("End_Wellness"):
                p.issues.append(f"{where}: EncounterEnd with no open visit")
            p.enc = None
        elif ty == "MedicationOrder":
            d = s.get("prescription", {}).get("dosage", {})
            rec = {"code": s["codes"][0]["code"], "start": p.t, "stop": None, "mg": d.get("amount"),
                   "every": d.get("period"), "per": d.get("unit"), "state": cur, "reason": None,
                   "spec": p.enc and p.enc["spec"]}
            if s.get("administration"):
                rec["stop"] = p.t
                p.admins.append(rec)
            else:
                p.meds.append(rec)
                if "assign_to_attribute" in s:
                    p.attr[s["assign_to_attribute"]] = rec
        elif ty == "MedicationEnd":
            for m in p.meds:
                if m["stop"] is None and (m["state"] == s.get("medication_order")
                                          or m is p.attr.get(s.get("referenced_by_attribute"))):
                    m["stop"], m["reason"] = p.t, s.get("reason", {}).get("code", "182840001")
        elif ty == "Observation":
            p.obs.append((p.t, s["codes"][0]["code"], round(p.rng.uniform(s["range"]["low"], s["range"]["high"]), 2)
                          if "range" in s else None))
        elif ty == "Procedure":
            p.procs.append((p.t, s["codes"][0]["code"]))
        elif ty == "ConditionOnset":
            p.conds.append({"code": s["codes"][0]["code"], "start": p.t, "stop": None})
            p.attr[s.get("assign_to_attribute", cur)] = p.conds[-1]
        elif ty == "ConditionEnd":
            c = p.attr.get(s.get("referenced_by_attribute"))
            if c:
                c["stop"] = p.t
        elif ty == "SetAttribute":
            p.attr[s["attribute"]] = s.get("value")
        elif ty == "Counter":
            k = s["attribute"]
            p.attr[k] = p.attr.get(k, 0) + (s.get("amount", 1) if s["action"] == "increment" else -s.get("amount", 1))
        elif ty == "CallSubmodule":
            sub = s["submodule"]
            if sub == "encounter/vitals":
                p.obs.append((p.t, "29463-7", round(p.weight, 1)))
            elif sub == "medications/maintenance_inhaler":
                if p.attr.get("maintenance_inhaler") is None:
                    rec = {"code": "stock_ics", "start": p.t, "stop": None, "mg": None, "every": None, "per": None,
                           "state": "stock", "reason": None, "spec": None}
                    p.meds.append(rec)
                    p.attr["maintenance_inhaler"] = rec
            elif sub == "medications/emergency_inhaler":
                p.attr.setdefault("emergency_inhaler", True)
            else:
                if run(p, sub) == "stop":
                    return "stop"
        cur = nxt(p, s)


# ---------------------------------------------------------------------------------- rules
XOL = {"1657212", "2058946"}
TEZ = {"2587800", "2587806", "2628923"}
TABLE = [[(150, 4), (150, 4), (150, 4), (300, 4)], [(300, 4), (300, 4), (300, 4), (225, 2)],
         [(300, 4), (225, 2), (225, 2), (300, 2)], [(225, 2), (225, 2), (300, 2), None],
         [(300, 2), (300, 2), (375, 2), None], [(300, 2), (375, 2), None, None], [(375, 2), None, None, None]]


def evaluate(p):
    bio = [m for m in p.meds if m["code"] in XOL | TEZ]
    if not bio:
        return None
    b = bio[0]
    t0, drug = b["start"], ("xolair" if b["code"] in XOL else "tezspire")
    r = {}
    yr = lambda t: (t0 - t).days <= 366 and t <= t0
    age = (t0 - p.birth).days / 365.25
    r["age (>=6 Xolair / >=12 Tezspire)"] = age >= (6 if drug == "xolair" else 12)
    dx = [c for c in p.conds if c["start"] <= t0 and (c["stop"] is None or c["stop"] > t0)]
    codes = {c["code"] for c in dx}
    r["dx moderate/severe persistent coded"] = bool(codes & {"10676391000119108", "10675431000119106", "426656000"})
    if drug == "tezspire":
        r["dx SEVERE (Tezspire UHC/Humana)"] = bool(codes & {"10675431000119106", "426656000"})
    ige = [v for t, c, v in p.obs if c == "19113-0" and t <= t0]
    if drug == "xolair":
        r["IgE 30-1300 (Xolair)"] = bool(ige) and 30 <= ige[-1] <= 1300
        r["allergen test positive (Xolair)"] = any(c == "37968009" for t, c in p.procs if t <= t0) or \
            any(c in ("6095-4", "6833-8") and v >= 0.35 for t, c, v in p.obs if t <= t0)
        w = [v for t, c, v in p.obs if c == "29463-7" and t <= t0][-1]
        col = 0 if w <= 60 else 1 if w <= 70 else 2 if w <= 90 else 3
        if ige and ige[-1] >= 30:
            row = min(6, max(0, int((ige[-1] - 1) // 100)))
            cell = TABLE[row][col]
            r["dose matches IgE x weight table"] = cell is not None and (b["mg"], b["every"]) == cell
    else:
        r["dose 210 mg every 4 weeks"] = (b["mg"], b["every"]) == (210, 4)
    ics = [m for m in p.meds if m["code"] == "896229" and m["start"] <= t0]
    r["high-dose ICS/LABA >= 3 months before"] = any((t0 - m["start"]).days >= 90 for m in ics)
    bursts = [m for m in p.meds if m["code"] == "312615" and yr(m["start"])]
    r[">= 2 steroid bursts in 12 months"] = len(bursts) >= 2
    acute = [e for e in p.encs if e["class"] in ("emergency", "inpatient", "urgentcare") and yr(e["date"])]
    r[">= 1 ED / inpatient / urgent care in 12 months"] = bool(acute)
    act = [v for t, c, v in p.obs if c == "82668-5" and t <= t0]
    r["ACT < 20 at request"] = bool(act) and act[-1] < 20
    pct = [v for t, c, v in p.obs if c == "20152-5" and t <= t0]
    rat = [v for t, c, v in p.obs if c == "19926-5" and t <= t0]
    r["FEV1 < 80% and FEV1/FVC < 80%"] = bool(pct) and pct[-1] < 80 and bool(rat) and rat[-1] < 80
    pre = [v for t, c, v in p.obs if c == "20157-4" and t <= t0]
    post = [v for t, c, v in p.obs if c == "20155-8" and t <= t0]
    r["bronchodilator reversibility >=12% & >=200 mL"] = bool(pre) and post[-1] - pre[-1] >= 0.2 and post[-1] / pre[-1] >= 1.12
    others = [m for m in p.meds if m["code"] == "1720606" and m["start"] <= t0 and m["stop"] is None]
    r["no concurrent asthma biologic"] = not others
    r["prescriber allergist/immunologist/pulmonologist"] = b["spec"] in ("ALLERGY", "PULM")
    later = [(t, c, v) for t, c, v in p.obs if t > t0]
    act_after = [v for t, c, v in later if c == "82668-5"]
    pct_after = [v for t, c, v in later if c == "20152-5"]
    r["renewal: ACT >= 20 on therapy"] = bool(act_after) and act_after[-1] >= 20
    r["renewal: FEV1 % predicted increased"] = bool(pct_after) and bool(pct) and pct_after[-1] > pct[-1]
    r["renewal: ICS still active"] = any(m["stop"] is None for m in ics)
    r["renewal: no steroid bursts on therapy"] = not [m for m in p.meds if m["code"] == "312615" and m["start"] > t0]
    route_doses = [x for x in p.admins if x["code"] == b["code"]]
    r["renewal: >= 6 months on drug (has wk-52 visit)"] = any((e["date"] - t0).days >= 182 for e in p.encs)
    return r, drug, p.payer_by_year.get(t0.year), len(route_doses), b["code"]


def main():
    rng = random.Random(7)
    per = defaultdict(Counter)
    sc_count, issues, mix, dose_counts = Counter(), Counter(), Counter(), defaultdict(list)
    for i in range(N):
        birth = date(1940, 1, 1) + timedelta(days=rng.uniform(0, 365.25 * 70))
        p = P(rng, birth)
        run(p, "asthma")
        for x in p.issues:
            issues[x[:110]] += 1
        ev = evaluate(p)
        if not ev:
            continue
        r, drug, payer, ndoses, code = ev
        sc = p.attr.get("asthma_pa_test_scenario")
        sc_count[sc] += 1
        mix[(drug, payer)] += 1
        dose_counts[(drug, code)].append(ndoses)
        for k, v in r.items():
            per[sc][(k, v)] += 1
    print("STRUCTURE PROBLEMS:", len(problems))
    for x in problems:
        print("  -", x)
    print("SIMULATION ISSUES:", sum(issues.values()))
    for k, v in issues.most_common(12):
        print(f"  {v:5d} {k}")
    print(f"\nbiologic patients: {sum(sc_count.values())} of {N}")
    print("scenarios:", dict(sc_count))
    print("drug x payer at start:")
    for k, v in sorted(mix.items(), key=lambda x: (x[0][0], str(x[0][1]))):
        print(f"   {k[0]:9} {str(k[1]):38} {v}")
    print("clinic doses recorded per product (min/mean/max):")
    for (d, c), xs in sorted(dose_counts.items()):
        print(f"   {d:9} {c:8} n={len(xs):4}  {min(xs)}/{sum(xs)/len(xs):.1f}/{max(xs)}")
    keys = sorted({k for c in per.values() for (k, _) in c})
    scs = sorted(sc_count)
    print("\nFAIL counts per scenario (fails/total):")
    print("criterion".ljust(50) + "".join(s[:12].rjust(13) for s in scs))
    for k in keys:
        row = k.ljust(50)
        for s in scs:
            tot = per[s][(k, True)] + per[s][(k, False)]
            row += (f"{per[s][(k, False)]}/{tot}" if tot else "-").rjust(13)
        print(row)


main()
