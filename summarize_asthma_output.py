"""Payer-aware answer key for asthma biologic patients (Xolair / Tezspire).

One row per patient. The expected outcome is checked against the rule record of the patient's
OWN payer (from step1_xolair_attributes.md / step1_tezspire_attributes.md), so a criterion that a
payer does not have can never fail that patient.

Run from the EMR_synthetic folder:   python summarize_asthma_output.py output_asthma/fhir
Writes asthma_patient_summary.csv next to this script.

Columns
  rule_record            which record applies (or "NO RULE RECORD")
  expected               initial-request outcome: pass / FAIL: <reasons> / NO RULE RECORD
  expected_continuation  renewal outcome at the last follow-up visit
  chart_flags            the scenario the generator planted (payer-blind, for reference)
  note                   things a matcher should know (approximations, short follow-up)
"""
import csv, glob, json, os, sys
from collections import Counter
from datetime import date

FOLDER = sys.argv[1] if len(sys.argv) > 1 else "output/fhir"
XOLAIR = {"1657212": "Xolair vial (clinic)", "2058946": "Xolair prefilled syringe"}
TEZSPIRE = {"2587800": "Tezspire vial (clinic)", "2587806": "Tezspire prefilled syringe", "2628923": "Tezspire pen"}
OTHER_BIOLOGICS = {"1720606": "Nucala"}
SPECIALIST_CODES = {"207K00000X", "207RP1001X"}
ADVAIR_500 = "896229"          # fluticasone 500 mcg / salmeterol 50: high-dose ICS + LABA
MONTELUKAST = "200224"
PREDNISONE = "312615"
ALLERGIC_DX = {"10676391000119108", "10675431000119106"}
MOD_SEV_ICD = ("J45.4", "J45.5")
d = lambda s: date.fromisoformat(s[:10])


def payer_key(name):
    n = name.lower()
    if "medi-cal" in n:
        return None                      # no asthma rule record for Medi-Cal
    for k in ("unitedhealthcare", "humana", "cigna", "blue shield"):
        if k in n:
            return {"unitedhealthcare": "UHC", "humana": "Humana", "cigna": "Cigna", "blue shield": "BSC"}[k]
    return None


def xolair_table_dose(ige, kg):
    """FDA asthma dosing table (age 12+). Returns (mg, weeks) or None when not dosed."""
    if ige is None or kg is None or ige < 30 or kg < 30 or kg > 150:
        return None
    w = 0 if kg <= 60 else 1 if kg <= 70 else 2 if kg <= 90 else 3          # 30-60, >60-70, >70-90, >90-150
    table = [  # IgE band upper bound: doses for weight bands [30-60, >60-70, >70-90, >90-150]
        (100, [(150, 4), (150, 4), (150, 4), (300, 4)]),
        (200, [(300, 4), (300, 4), (300, 4), (225, 2)]),
        (300, [(300, 4), (225, 2), (225, 2), (300, 2)]),
        (400, [(225, 2), (225, 2), (300, 2), None]),
        (500, [(300, 2), (300, 2), (375, 2), None]),
        (600, [(375, 2), (375, 2), None, None]),
        (700, [(375, 2), None, None, None]),
    ]
    for top, doses in table:
        if ige <= top:
            return doses[w]
    return None


# practitioner specialty lookup
spec_by_ref = {}
for f in glob.glob(os.path.join(FOLDER, "*practitionerInformation*.json")):
    for e in json.load(open(f, encoding="utf-8"))["entry"]:
        r = e["resource"]
        if r["resourceType"] == "PractitionerRole":
            codes = {c["code"] for s in r.get("specialty", []) for c in s.get("coding", [])}
            ident = r.get("practitioner", {}).get("identifier", {})
            spec_by_ref[r.get("practitioner", {}).get("reference", "")] = codes
            if ident:
                spec_by_ref[f"Practitioner?identifier={ident.get('system')}|{ident.get('value')}"] = codes

rows = []
for f in sorted(glob.glob(os.path.join(FOLDER, "*.json"))):
    if "Information" in os.path.basename(f):
        continue
    R = [e["resource"] for e in json.load(open(f, encoding="utf-8"))["entry"]]
    meds = {"urn:uuid:" + r["id"]: r for r in R if r["resourceType"] == "Medication"}

    def code(r):
        c = r.get("medicationCodeableConcept") or meds[r["medicationReference"]["reference"]]["code"]
        return c["coding"][0]["code"]

    mrs = [r for r in R if r["resourceType"] == "MedicationRequest"]
    req = [r for r in mrs if code(r) in XOLAIR or code(r) in TEZSPIRE]
    if not req:
        continue
    req = sorted([r for r in req if r["status"] == "active"] or req, key=lambda r: r["authoredOn"])[0]
    c0, t0 = code(req), d(req["authoredOn"])
    drug = "Xolair" if c0 in XOLAIR else "Tezspire"
    product = XOLAIR.get(c0) or TEZSPIRE.get(c0)
    dq = req["dosageInstruction"][0]["doseAndRate"][0]["doseQuantity"]
    rep = req["dosageInstruction"][0]["timing"]["repeat"]
    dose_mg, period = dq.get("value"), rep.get("period")
    period_wk = period * (1 if rep.get("periodUnit") == "wk" else 1 / 7 if rep.get("periodUnit") == "d" else 4.345)
    pat = [r for r in R if r["resourceType"] == "Patient"][0]
    age = (t0 - d(pat["birthDate"])).days // 365

    payer, best = "", None
    for r in R:
        if r["resourceType"] == "ExplanationOfBenefit":
            t = d(r["billablePeriod"]["start"])
            if t <= t0 and (best is None or t >= best):
                for c in r.get("contained", []):
                    if c["resourceType"] == "Coverage":
                        payer, best = c.get("type", {}).get("text", payer), t

    def obs(loinc, before=True):
        out = sorted((d(r["effectiveDateTime"]), r["valueQuantity"]["value"]) for r in R
                     if r["resourceType"] == "Observation" and r["code"]["coding"][0]["code"] == loinc
                     and "valueQuantity" in r)
        return [v for t, v in out if (t <= t0) == before]

    last = lambda xs: xs[-1] if xs else None
    ige = last(obs("19113-0"))
    kg = last(obs("29463-7"))
    act_b, act_a = last(obs("82668-5")), last(obs("82668-5", False))
    fev1_b, fev1_a = last(obs("20152-5")), last(obs("20152-5", False))
    ratio_b = last(obs("19926-5"))                       # stored as a percent (e.g. 66 = 0.66)
    pre, post = last(obs("20157-4")), last(obs("20155-8"))
    bd_response = pre is not None and post is not None and post - pre >= 0.2 and (post - pre) / pre >= 0.12
    sige = [v for v in obs("6095-4") + obs("6833-8") if v >= 0.35]
    prick = any(r["resourceType"] == "Procedure" and r["code"]["coding"][0]["code"] == "37968009"
                and d(r["performedPeriod"]["start"] if "performedPeriod" in r else r["performedDateTime"]) <= t0
                for r in R)
    allergen_test = prick or bool(sige)

    in_year = lambda t: 0 <= (t0 - t).days <= 366
    bursts = [r for r in mrs if code(r) == PREDNISONE and in_year(d(r["authoredOn"]))]
    encs = [r for r in R if r["resourceType"] == "Encounter" and in_year(d(r["period"]["start"]))]
    ed = [r for r in encs if r["class"]["code"] == "EMER"]
    inp = [r for r in encs if r["class"]["code"] == "IMP"]
    uc = [r for r in encs if any(c.get("code") == "702927004" for t in r.get("type", []) for c in t.get("coding", []))]

    ics_laba_days = max([(t0 - d(r["authoredOn"])).days for r in mrs if code(r) == ADVAIR_500] or [-1])
    high_ics_3m = ics_laba_days >= 90                    # high-dose ICS + LABA for >= 3 months
    ADVAIR_250 = "896209"   # fluticasone 250/salmeterol 50 = medium-dose ICS + LABA
    any_ics_3m = max([(t0 - d(r["authoredOn"])).days for r in mrs if code(r) in (ADVAIR_250, ADVAIR_500)] or [-1]) >= 90   # Cigna: medium or high dose
    ltra = any(code(r) == MONTELUKAST for r in mrs)
    other_bio = sorted({OTHER_BIOLOGICS[code(r)] for r in mrs if code(r) in OTHER_BIOLOGICS and r["status"] == "active"})

    dx_icd = sorted({c["code"] for r in R if r["resourceType"] == "Condition"
                     for c in r["code"]["coding"] if c["code"].startswith("J45")})
    dx_snomed = {r["code"]["coding"][0]["code"] for r in R if r["resourceType"] == "Condition"
                 and not r.get("abatementDateTime")}
    mod_sev = any(c.startswith(MOD_SEV_ICD) for c in dx_icd)
    severe = any(c.startswith("J45.5") for c in dx_icd)
    allergic_dx = bool(dx_snomed & ALLERGIC_DX)

    presc_spec = spec_by_ref.get(req.get("requester", {}).get("reference", ""))
    specialist = bool(presc_spec and presc_spec & SPECIALIST_CODES)
    admin_dates = sorted(d(r.get("effectiveDateTime") or r["effectivePeriod"]["start"]) for r in R
                         if r["resourceType"] == "MedicationAdministration" and code(r) == c0)
    last_visit = max((d(r["effectiveDateTime"]) for r in R if r["resourceType"] == "Observation"), default=t0)
    months_on = (last_visit - t0).days / 30.4

    # building blocks used by several payers
    exa_2burst_or_acute = len(bursts) >= 2 or bool(ed or inp or uc)          # Cigna wording
    exa_bsc = len(bursts) >= 2 or bool(ed or inp)                            # BSC: ED / inpatient / >= 2 oral steroid
    airflow = fev1_b is not None and ratio_b is not None and fev1_b < 80 and ratio_b < 80
    uhc_uncontrolled = (act_b is not None and act_b < 20) or len(bursts) >= 2 or bool(ed or inp or uc) or airflow

    pk = payer_key(payer)
    record, fails, manual, notes = "", [], [], []

    def need(ok, reason):
        if not ok:
            fails.append(reason)

    if pk is None:
        record = "NO RULE RECORD (" + (payer or "no payer") + ")"
    elif drug == "Xolair":
        record = f"xolair__{pk.lower()}"
        if pk == "UHC":
            if c0 != "2058946":
                record = "NO RULE RECORD (UHC Xolair record covers prefilled syringe/autoinjector only)"
            else:
                need(mod_sev, "dx not moderate-severe persistent")
                need(uhc_uncontrolled, "not uncontrolled (ACT/bursts/ED/airflow)")
                need(ige is not None and 30 <= ige <= 1300, "IgE not 30-1300")
                need(allergen_test, "no perennial allergen test")
                need(ics_laba_days >= 0, "not on max-dose ICS/LABA")
                need(not other_bio, "concurrent " + "/".join(other_bio))
                need(specialist, "prescriber not allergist/immunologist/pulmonologist")
                notes.append("UHC Path 1 (continuation of care) not modeled")
        elif pk == "Humana":
            need(age >= 6, "age < 6")
            need(mod_sev, "dx not moderate-severe persistent")
            need(allergen_test, "no perennial allergen test")
            need(ige is not None and ige >= 30, "IgE < 30")
            need(ics_laba_days >= 0 and ((act_b or 99) < 20 or exa_2burst_or_acute or (fev1_b or 100) < 80),
                 "not inadequately controlled on ICS")
        elif pk == "Cigna":
            need(age >= 6, "age < 6")
            need(airflow or bd_response, "no FEV1<80% + FEV1/FVC<0.80 and no bronchodilator response")
            need(ige is not None and ige >= 30, "IgE < 30")
            need(allergen_test, "no allergen test")
            need(any_ics_3m, "medium/high-dose ICS + controller < 3 consecutive months")
            need(exa_2burst_or_acute, "no exacerbations in 12 months")
            need(specialist, "prescriber not allergist/immunologist/pulmonologist")
            need(not other_bio, "concurrent " + "/".join(other_bio))
            need(dose_mg <= 375 and period_wk >= 2, "dose > 375 mg or more often than every 2 weeks")
        elif pk == "BSC":
            need(allergic_dx and mod_sev, "dx not moderate-severe persistent ALLERGIC asthma")
            need(age >= 6, "age < 6")
            need(ige is not None and ige >= 30, "IgE < 30")
            tbl = xolair_table_dose(ige, kg)
            need(tbl is not None, "IgE/weight outside the dosing table")
            need(high_ics_3m, "high-dose ICS + LABA/LTRA < 3 months")
            need(exa_bsc, "no ED/inpatient visit or >= 2 oral steroid bursts in past year")
            need(not other_bio, "concurrent " + "/".join(other_bio))
            if tbl:
                need((dose_mg, round(period_wk)) == tbl, f"dose {dose_mg:g} mg q{period_wk:g}wk != table {tbl[0]} mg q{tbl[1]}wk")
    else:  # Tezspire
        record = f"tezspire__{pk.lower()}"
        if pk == "UHC":
            need(severe, "dx not severe asthma (J45.5x)")
            need(uhc_uncontrolled, "not uncontrolled (ACT/bursts/ED/airflow)")
            need(ics_laba_days >= 0, "not on max-dose ICS/LABA")
            need(not other_bio, "concurrent " + "/".join(other_bio))
            need(specialist, "prescriber not pulmonologist/allergist")
        elif pk == "Humana":
            need(severe, "dx not severe asthma")
            need(len(bursts) + len(inp) >= 2, "< 2 exacerbations (steroids/hospitalization) in 12 months")
            need(ics_laba_days >= 0, "not on max ICS + LABA")
            need(not other_bio, "concurrent " + "/".join(other_bio))
        elif pk == "Cigna":
            need(age >= 12, "age < 12")
            need(any_ics_3m, "medium/high-dose ICS + controller < 3 consecutive months")
            need(exa_2burst_or_acute or (fev1_b or 100) < 80 or (ratio_b or 100) < 80, "not uncontrolled")
            need(specialist, "prescriber not allergist/immunologist/pulmonologist")
            need(not other_bio, "concurrent " + "/".join(other_bio))
        elif pk == "BSC":
            need(age >= 12, "age < 12")
            need(high_ics_3m, "high-dose ICS + LABA/LTRA < 3 months")
            need(exa_bsc, "no ED/inpatient visit or >= 2 oral steroid bursts in past year")
            need(not other_bio, "concurrent " + "/".join(other_bio))
            need(dose_mg <= 210 and period_wk >= 4, "dose > 210 mg every 4 weeks")
            need(mod_sev, "ICD-10 not J45.4x/J45.5x")

    # continuation (renewal) at the last follow-up visit
    responded = act_a is not None and act_a >= 20
    if record.startswith("NO RULE"):
        cont = "NO RULE RECORD"
    else:
        cf = []
        if not responded:
            cf.append("no positive response (last ACT < 20)")
        if other_bio:
            cf.append("concurrent " + "/".join(other_bio))
        if pk == "Cigna" and months_on < (4 if drug == "Xolair" else 6):
            cf.append(f"< {4 if drug == 'Xolair' else 6} months on therapy")
        if pk == "Humana":
            cf = (["(Humana renewal = initial criteria)"] + fails) if fails else cf
        cont = "FAIL: " + "; ".join(cf) if cf else "pass"

    if ratio_b is not None:
        notes.append("FEV1/FVC stored as percent")
    if months_on < 10:
        notes.append("follow-up < 1 year (run ended)")
    if "self" not in product and drug == "Tezspire" and pk in ("Humana", "Cigna") and len(admin_dates) <= 1:
        notes.append("home doses not recorded (pharmacy route)")
    if drug == "Xolair" and c0 == "2058946" and len(admin_dates) <= 3:
        notes.append("home doses not recorded (pharmacy route)")

    chart_flags = []
    if drug == "Xolair" and (ige is None or ige < 30):
        chart_flags.append("IgE < 30")
    if drug == "Xolair" and not allergen_test:
        chart_flags.append("no allergen test")
    if not high_ics_3m:
        chart_flags.append("ICS not high-dose >= 3 months")
    if len(bursts) < 2 and not (ed or inp or uc):
        chart_flags.append("no exacerbations")
    if other_bio:
        chart_flags.append("concurrent biologic")
    if not responded:
        chart_flags.append("poor response")
    if presc_spec is not None and not specialist:
        chart_flags.append("non-specialist prescriber")

    rows.append({
        "file": os.path.basename(f), "drug": drug, "product": product,
        "dose": f"{dose_mg:g} mg every {period:g} {rep.get('periodUnit', '')}",
        "start": t0.isoformat(), "age_at_start": age, "payer_at_start": payer, "rule_record": record,
        "icd10": " ".join(dx_icd), "allergic_dx": allergic_dx, "total_ige": ige if ige is not None else "",
        "weight_kg": kg if kg is not None else "", "allergen_test": allergen_test,
        "act_before": act_b if act_b is not None else "", "act_last": act_a if act_a is not None else "",
        "fev1_pct_before": fev1_b if fev1_b is not None else "", "fev1_fvc_pct_before": ratio_b if ratio_b is not None else "",
        "bd_response": bd_response, "steroid_bursts_12m": len(bursts), "ed_12m": len(ed), "inpatient_12m": len(inp),
        "urgent_care_12m": len(uc), "ics_laba_days_before": ics_laba_days, "ltra": ltra,
        "clinic_doses": len(admin_dates),
        "prescriber_specialty": "/".join(sorted(presc_spec)) if presc_spec else "unknown",
        "expected": record if record.startswith("NO RULE") else ("FAIL: " + "; ".join(fails) if fails else "pass"),
        "expected_continuation": cont,
        "chart_flags": "; ".join(chart_flags) or "-", "note": "; ".join(notes),
    })

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "asthma_patient_summary.csv")
if rows:
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
for r in rows:
    print(f"{r['product']:26} {r['payer_at_start'][:30]:30} {r['expected'][:60]:60} | renewal: {r['expected_continuation'][:35]:35} {r['file'][:30]}")
print(f"\n{len(rows)} biologic patients. Saved: {out}\n")
c = Counter((r["drug"], r["payer_at_start"]) for r in rows)
payers = sorted({p for _, p in c})
print("drug x payer".ljust(12) + "".join(p[:24].rjust(26) for p in payers))
for dn in ("Xolair", "Tezspire"):
    print(dn.ljust(12) + "".join(str(c[(dn, p)]).rjust(26) for p in payers))
print("\ninitial:     ", dict(Counter(r["expected"].split(":")[0].split(" (")[0] for r in rows)))
print("continuation:", dict(Counter(r["expected_continuation"].split(":")[0] for r in rows)))
print("by record:   ", dict(Counter((r["rule_record"].split(" (")[0], r["expected"].split(":")[0].split(" (")[0]) for r in rows)))
if not spec_by_ref:
    print("NOTE: no practitionerInformation*.json found, so the prescriber-specialty check was skipped.")