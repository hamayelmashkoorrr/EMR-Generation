"""Pick a small set of RA and asthma patients for the final check and copy them
into final_check/ (plus the practitioner files).

Run from the EMR_synthetic folder AFTER both summaries are regenerated:
    python pick_final_check.py
"""
import csv, os, shutil, glob

OUT = "final_check"
SETS = {
    "ra": ("ra_patient_summary.csv", "output_ra/fhir"),
    "asthma": ("asthma_patient_summary.csv", "output_asthma/fhir"),
}


def load(path):
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def pick_pass(rows, key, values, used_payers):
    """One passing patient per value, spreading across payers (no Medi-Cal)."""
    picks = []
    for v in values:
        cands = [r for r in rows if r[key] == v and r["expected"] == "pass"
                 and "Medi-Cal" not in r["payer_at_start"]]
        cands.sort(key=lambda r: r["payer_at_start"] in used_payers)
        if cands:
            picks.append((f"PASS {v}", cands[0]))
            used_payers.add(cands[0]["payer_at_start"])
        else:
            print(f"  !! no passing patient found for {v}")
    return picks


def pick_fails(rows, prefer, n=2):
    """Up to n failing patients with different fail reasons."""
    fails = [r for r in rows if r["expected"].startswith("FAIL")
             and "Medi-Cal" not in r["payer_at_start"]]
    fails.sort(key=lambda r: not any(p in r["expected"] for p in prefer))
    picks, seen = [], set()
    for r in fails:
        reason = r["expected"].split(";")[0]
        if reason not in seen:
            picks.append(("FAIL", r))
            seen.add(reason)
        if len(picks) == n:
            break
    return picks


os.makedirs(OUT, exist_ok=True)
lines = []
for name, (summary, fhir) in SETS.items():
    rows = load(summary)
    if name == "ra":
        picks = pick_pass(rows, "drug", ["Cimzia", "Orencia", "Simponi Aria"], set())
        picks += pick_fails(rows, prefer=["prescriber"])
    else:
        picks = pick_pass(rows, "product", ["Xolair prefilled syringe", "Xolair vial (clinic)",
                                            "Tezspire pen", "Tezspire vial (clinic)"], set())
        picks += pick_fails(rows, prefer=["not allergist", "prescriber", "allergen", "IgE"])

    dest = os.path.join(OUT, name)
    os.makedirs(dest, exist_ok=True)
    for label, r in picks:
        shutil.copy(os.path.join(fhir, r["file"]), dest)
        extra = r.get("product") or r["drug"]
        lines.append(f"{name.upper():7} {label:30} {extra:28} {r['payer_at_start']:40} "
                     f"{r['expected']:50} {r['file']}")
    for p in glob.glob(os.path.join(fhir, "practitionerInformation*.json")):
        shutil.copy(p, os.path.join(dest, os.path.basename(p)))

with open(os.path.join(OUT, "picks.txt"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines) + "\n")
print("\n".join(lines))
print(f"\nCopied to {OUT}\\ra and {OUT}\\asthma (practitioner files included).")
