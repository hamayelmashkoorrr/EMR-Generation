"""One line per RA biologic patient: drug, payer on the start date, and what the chart shows.

Run from the EMR_synthetic folder:   python summarize_ra_output.py output/fhir
Writes ra_patient_summary.csv next to this script and prints the table plus drug x payer counts.
"""
import csv, glob, json, os, sys
from collections import Counter
from datetime import date

FOLDER = sys.argv[1] if len(sys.argv) > 1 else "output/fhir"
DRUGS = {"795081": "Cimzia", "616015": "Orencia", "1431647": "Simponi Aria"}
INFLIX = {"1790546": "Inflectra", "213361": "Remicade"}
MTX = "105585"


def d(s):
    return date.fromisoformat(s[:10])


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
    req = [r for r in mrs if code(r) in DRUGS and r["status"] == "active"]
    if not req:
        continue
    req = req[0]
    t0, drug = d(req["authoredOn"]), DRUGS[code(req)]
    pat = [r for r in R if r["resourceType"] == "Patient"][0]
    age = (t0 - d(pat["birthDate"])).days // 365

    # payer on the biologic start date (from the EOBs)
    payer, best = "", None
    for r in R:
        if r["resourceType"] == "ExplanationOfBenefit":
            t = d(r["billablePeriod"]["start"])
            if t <= t0 and (best is None or t >= best):
                for c in r.get("contained", []):
                    if c["resourceType"] == "Coverage":
                        payer, best = c.get("type", {}).get("text", payer), t

    inf = [r for r in mrs if code(r) in INFLIX and r.get("dispenseRequest", {}).get("validityPeriod")]
    inf_active_at_start = any(code(r) in INFLIX and r["status"] == "active" for r in mrs)
    mtx = [r for r in mrs if code(r) == MTX]
    mtx_doses = sorted({r["dosageInstruction"][0]["doseAndRate"][0]["doseQuantity"]["value"]
                        for r in mtx if r.get("dosageInstruction")})
    mtx_active = any(r["status"] == "active" for r in mtx)
    mtx_intol = any(r["resourceType"] == "AllergyIntolerance" and "6851" in json.dumps(r["code"]) for r in R)
    cdai = sorted((d(r["effectiveDateTime"]), r["valueQuantity"]["value"]) for r in R
                  if r["resourceType"] == "Observation" and r["code"]["coding"][0]["code"] == "75847-4")
    before = [v for t, v in cdai if t <= t0]
    after = [v for t, v in cdai if t > t0]
    doses = sum(1 for r in R if r["resourceType"] == "MedicationAdministration" and code(r) == code(req))

    flags = []
    if not inf and not inf_active_at_start:
        flags.append("NO infliximab")
    if inf_active_at_start:
        flags.append("infliximab NOT stopped")
    if max(mtx_doses or [0]) < 20:
        flags.append("MTX never 20mg")
    if drug == "Simponi Aria" and not mtx_active and not mtx_intol:
        flags.append("Simponi w/o MTX, no reason")
    if after and after[-1] > 22:
        flags.append("poor response")
    if not flags and drug in ("Simponi Aria",) and payer.startswith("Blue Shield") and inf and \
            all(code(r) == "213361" for r in inf):
        flags.append("(BSCA: Remicade not a preferred infliximab)")

    rows.append({
        "file": os.path.basename(f), "drug": drug, "start": t0.isoformat(), "age_at_start": age,
        "payer_at_start": payer,
        "infliximab": ",".join(sorted({INFLIX[code(r)] for r in inf})) or "-",
        "mtx_doses_mg": "/".join(str(x) for x in mtx_doses), "mtx_active": mtx_active,
        "mtx_intolerance": mtx_intol,
        "cdai_baseline": before[-1] if before else "", "cdai_last": after[-1] if after else "",
        "doses_given": doses, "expected": "FAIL: " + "; ".join(flags) if flags else "pass",
    })

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ra_patient_summary.csv")
with open(out, "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["file"])
    w.writeheader()
    w.writerows(rows)

for r in rows:
    print(f"{r['drug']:<13} {r['payer_at_start']:<36} age {r['age_at_start']:<3} {r['expected']:<40} {r['file'][:45]}")
print(f"\n{len(rows)} biologic patients. Saved: {out}\n")
c = Counter((r["drug"], r["payer_at_start"]) for r in rows)
payers = sorted({p for _, p in c})
print("drug x payer".ljust(15) + "".join(p[:22].rjust(24) for p in payers))
for dname in ("Cimzia", "Orencia", "Simponi Aria"):
    print(dname.ljust(15) + "".join(str(c[(dname, p)]).rjust(24) for p in payers))
print("\nexpected outcome:", dict(Counter(r["expected"].split(":")[0] for r in rows)))
