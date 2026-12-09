"""Payer-aware answer key for RA biologic patients (Cimzia / Orencia / Simponi Aria).

The expected outcome is checked against the rule record for the patient's own drug + payer
(the records in the FYP repo's rule_records/ folder). Drug + payer pairs with no record are
marked "NO RULE RECORD" so they are left out of matching for now.

Run from the EMR_synthetic folder:   python summarize_ra_output.py output_ra/fhir
Writes ra_patient_summary.csv next to this script.

Columns
  rule_record            record used (medically-necessary tier where a record has tiers)
  expected               initial-request outcome: pass / FAIL: <reasons> / NO RULE RECORD
  expected_continuation  renewal outcome at the last follow-up visit
  manual_items           criteria that need a human attestation (cannot be in an EMR)
  chart_flags            the scenario the generator planted (payer-blind, for reference)
  note                   things a matcher should know
"""
import csv, glob, json, os, sys
from collections import Counter
from datetime import date

FOLDER = sys.argv[1] if len(sys.argv) > 1 else "output/fhir"
DRUGS = {"795081": "Cimzia", "616015": "Orencia", "1431647": "Simponi Aria"}
INFLIX = {"1790546": "Inflectra", "213361": "Remicade"}
PREFERRED_INFLIX = {"Inflectra"}               # BSC: Avsola, Inflectra or Renflexis
MTX = "105585"
RHEUM = "207RR0500X"
RECORDS = {   # (drug, payer) -> record file name in rule_records/
    ("Cimzia", "UHC"): "cimzia__uhc__commercial",
    ("Orencia", "UHC"): "orencia__uhc__commercial", ("Orencia", "Cigna"): "orencia__cigna__commercial",
    ("Orencia", "Humana"): "orencia__humana__medicare",
    ("Simponi Aria", "UHC"): "simponi_aria__uhc__commercial", ("Simponi Aria", "Cigna"): "simponi_aria__cigna__commercial",
    ("Simponi Aria", "Humana"): "simponi_aria__humana__medicare", ("Simponi Aria", "Medi-Cal"): "simponi_aria__bsca__medicaid",
}
d = lambda s: date.fromisoformat(s[:10])


def payer_key(name):
    n = name.lower()
    if "medi-cal" in n:
        return "Medi-Cal"
    for k, v in (("unitedhealthcare", "UHC"), ("humana", "Humana"), ("cigna", "Cigna"), ("blue shield", "BSC Commercial")):
        if k in n:
            return v
    return name or "none"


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
    req = sorted([r for r in mrs if code(r) in DRUGS and r["status"] == "active"], key=lambda r: r["authoredOn"])
    if not req:
        continue
    req = req[0]
    c0, t0 = code(req), d(req["authoredOn"])
    drug = DRUGS[c0]
    pat = [r for r in R if r["resourceType"] == "Patient"][0]
    age = (t0 - d(pat["birthDate"])).days // 365
    dq = req["dosageInstruction"][0]["doseAndRate"][0]["doseQuantity"]["value"]
    rep = req["dosageInstruction"][0]["timing"]["repeat"]

    payer, best = "", None
    for r in R:
        if r["resourceType"] == "ExplanationOfBenefit":
            t = d(r["billablePeriod"]["start"])
            if t <= t0 and (best is None or t >= best):
                for c in r.get("contained", []):
                    if c["resourceType"] == "Coverage":
                        payer, best = c.get("type", {}).get("text", payer), t

    # infliximab history
    inf = [r for r in mrs if code(r) in INFLIX]
    inf_names = sorted({INFLIX[code(r)] for r in inf})
    inf_first = min((d(r["authoredOn"]) for r in inf), default=None)
    inf_trial_days = (t0 - inf_first).days if inf_first else 0
    inf_active = any(r["status"] == "active" for r in inf)
    # methotrexate history
    mtx = sorted([r for r in mrs if code(r) == MTX], key=lambda r: r["authoredOn"])
    mtx_dose = lambda r: r["dosageInstruction"][0]["doseAndRate"][0]["doseQuantity"]["value"] if r.get("dosageInstruction") else 0
    mtx_first = d(mtx[0]["authoredOn"]) if mtx else None
    mtx_max = max([mtx_dose(r) for r in mtx] or [0])
    mtx_20_first = min((d(r["authoredOn"]) for r in mtx if mtx_dose(r) >= 20), default=None)
    mtx_days = (t0 - mtx_first).days if mtx_first else 0
    mtx_maxdose_days = (t0 - mtx_20_first).days if mtx_20_first else 0
    mtx_active = any(r["status"] == "active" for r in mtx)
    mtx_intol = any(r["resourceType"] == "AllergyIntolerance" and "6851" in json.dumps(r["code"]) for r in R)

    def obs(loinc):
        return sorted((d(r["effectiveDateTime"]), r["valueQuantity"]["value"]) for r in R
                      if r["resourceType"] == "Observation" and r["code"]["coding"][0]["code"] == loinc and "valueQuantity" in r)

    cdai = obs("75847-4")
    cdai_b = [v for t, v in cdai if t <= t0][-1:] or [None]
    cdai_a = [v for t, v in cdai if t > t0][-1:] or [None]
    cdai_b, cdai_a = cdai_b[0], cdai_a[0]
    kg = ([v for t, v in obs("29463-7") if t <= t0][-1:] or [None])[0]
    admins = sorted(d(r.get("effectiveDateTime") or r["effectivePeriod"]["start"]) for r in R
                    if r["resourceType"] == "MedicationAdministration" and code(r) == c0)
    months_on = ((admins[-1] - t0).days / 30.4) if admins else 0
    presc = spec_by_ref.get(req.get("requester", {}).get("reference", ""))
    rheum = bool(presc and RHEUM in presc)
    icd = sorted({c["code"] for r in R if r["resourceType"] == "Condition" for c in r["code"]["coding"]
                  if c["code"].startswith(("M05", "M06"))})
    active_ra = cdai_b is not None and cdai_b > 10           # CDAI > 10 = moderate/high activity

    # dosing per FDA label
    gaps = [(b - a).days for a, b in zip(admins, admins[1:])]
    if drug == "Orencia":
        want = 500 if kg and kg < 60 else 1000 if kg and kg > 100 else 750
        dose_ok = dq == want and gaps[:2] == [14, 14] and all(g >= 28 for g in gaps[2:])
        dose_txt = f"{dq:g} mg (label {want} mg for {kg} kg)"
    elif drug == "Simponi Aria":
        dose_ok = kg is not None and dq <= 2 * kg and (gaps[:1] == [28]) and all(g >= 56 for g in gaps[1:])
        dose_txt = f"{dq:g} mg (<= 2 mg/kg = {2 * kg:.0f} mg)" if kg else f"{dq:g} mg"
    else:
        dose_ok = admins[:3] and gaps[:2] == [14, 14] and dq in (400, 200)
        dose_txt = f"{dq:g} mg, loading 0/2/4 wk {'yes' if gaps[:2] == [14, 14] else 'no'}"

    pk = payer_key(payer)
    rec = RECORDS.get((drug, pk))
    fails, manual, notes = [], [], []
    need = lambda ok, why: None if ok else fails.append(why)
    dmard_any_3m = mtx_days >= 90 or mtx_intol
    dmard_max_3m = mtx_maxdose_days >= 90 or mtx_intol
    prior_bio_3m = inf_trial_days >= 90

    if rec is None:
        expected = f"NO RULE RECORD ({drug} x {pk})"
    else:
        if pk in ("UHC",):
            need(active_ra, "RA not moderately-severely active")
            need(dmard_max_3m or bool(inf), "no 3-month max-dose DMARD trial and no prior biologic")
            need(not inf_active, "concurrent immunomodulator (infliximab still active)")
            need(dose_ok, "dosing not per FDA label: " + dose_txt)
            if drug != "Orencia":           # supporting-only for Orencia
                need(rheum, "prescriber not rheumatologist")
            if drug == "Cimzia":
                manual.append("prescriber attestation: patient unable to self-administer")
            if icd and not any(c.startswith("M05") for c in icd):
                notes.append(f"chart ICD {'/'.join(icd)} not in record's ICD list (record list was cut at 20 M05 codes: run fix_uhc_ra_icd10.py)")
        elif pk == "Cigna":
            need(age > 18, "age <= 18")
            need(dmard_any_3m or prior_bio_3m, "no 3-month DMARD trial and no 3-month prior biologic")
            need(rheum, "prescriber not rheumatologist")
            need(dose_ok, "dosing not per label: " + dose_txt)
            need(not inf_active, "concurrent biologic (infliximab still active)")
        elif pk == "Humana":
            need(active_ra, "RA not moderately-severely active")
            need(age >= 18, "age < 18")
            need(not inf_active, "concurrent biologic (Remicade still active)")
            if drug == "Orencia":
                need(bool(inf), "no prior Remicade/Inflectra/infliximab/Simponi Aria")
            else:
                need(bool(mtx) or mtx_intol, "no prior DMARD")
                need(mtx_active or mtx_intol, "not on concomitant methotrexate")
        elif pk == "Medi-Cal":
            need(rheum, "prescriber not rheumatologist")
            need(bool(mtx) or mtx_intol, "no methotrexate trial")
            need(bool(set(inf_names) & PREFERRED_INFLIX), "no preferred infliximab (Avsola/Inflectra/Renflexis)")
            need(not inf_active, "concurrent immunomodulator (infliximab still active)")
            need(dose_ok, "dosing not per label: " + dose_txt)
        expected = "FAIL: " + "; ".join(fails) if fails else "pass"

    responded = cdai_a is not None and cdai_b is not None and cdai_a < cdai_b and cdai_a <= 22
    if rec is None:
        cont = "NO RULE RECORD"
    else:
        cf = []
        if not responded:
            cf.append("no positive response (CDAI)")
        if inf_active:
            cf.append("concurrent infliximab")
        if pk == "Cigna" and months_on < 6:
            cf.append("< 6 months on therapy")
        if pk == "Humana" and drug == "Simponi Aria" and not (mtx_active or mtx_intol):
            cf.append("not on concomitant methotrexate")
        cont = "FAIL: " + "; ".join(cf) if cf else "pass"

    chart_flags = []
    if not inf:
        chart_flags.append("no infliximab")
    if inf_active:
        chart_flags.append("infliximab not stopped")
    if mtx_max < 20:
        chart_flags.append("MTX never 20 mg")
    if drug == "Simponi Aria" and not mtx_active and not mtx_intol:
        chart_flags.append("Simponi w/o MTX")
    if cdai_a is not None and cdai_a > 22:
        chart_flags.append("poor response")
    if presc is not None and not rheum:
        chart_flags.append("non-rheumatologist prescriber")
    if "M06.9" in icd:
        notes.append("no severity on the Condition; activity comes from CDAI")

    rows.append({
        "file": os.path.basename(f), "drug": drug, "start": t0.isoformat(), "age_at_start": age,
        "payer_at_start": payer, "rule_record": rec or "NO RULE RECORD", "icd10": " ".join(icd),
        "infliximab": ",".join(inf_names) or "-", "infliximab_trial_days": inf_trial_days, "infliximab_still_active": inf_active,
        "mtx_doses_mg": "/".join(f"{x:g}" for x in sorted({mtx_dose(r) for r in mtx})), "mtx_days_before": mtx_days,
        "mtx_20mg_days_before": mtx_maxdose_days, "mtx_active": mtx_active, "mtx_intolerance": mtx_intol,
        "weight_kg": kg, "dose": dose_txt, "dose_per_label": bool(dose_ok),
        "cdai_baseline": cdai_b, "cdai_last": cdai_a, "doses_given": len(admins),
        "prescriber_specialty": "/".join(sorted(presc)) if presc else "unknown",
        "expected": expected, "expected_continuation": cont,
        "manual_items": "; ".join(manual), "chart_flags": "; ".join(chart_flags) or "-", "note": "; ".join(notes),
    })

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ra_patient_summary.csv")
with open(out, "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["file"])
    w.writeheader()
    w.writerows(rows)
for r in rows:
    print(f"{r['drug']:<13} {r['payer_at_start'][:30]:<30} {r['expected'][:62]:<62} | renewal: {r['expected_continuation'][:30]:<30} {r['file'][:30]}")
print(f"\n{len(rows)} biologic patients. Saved: {out}\n")
c = Counter((r["drug"], r["payer_at_start"]) for r in rows)
payers = sorted({p for _, p in c})
print("drug x payer".ljust(15) + "".join(p[:22].rjust(24) for p in payers))
for dname in ("Cimzia", "Orencia", "Simponi Aria"):
    print(dname.ljust(15) + "".join(str(c[(dname, p)]).rjust(24) for p in payers))
print("\ninitial:     ", dict(Counter(r["expected"].split(":")[0].split(" (")[0] for r in rows)))
print("continuation:", dict(Counter(r["expected_continuation"].split(":")[0] for r in rows)))
print("by record:   ", dict(Counter((r["rule_record"], r["expected"].split(":")[0].split(" (")[0]) for r in rows)))
if not spec_by_ref:
    print("NOTE: no practitionerInformation*.json found, so the prescriber check was skipped.")
