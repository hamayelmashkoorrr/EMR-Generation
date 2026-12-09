"""Adds ALLERGY/IMMUNOLOGY and PULMONARY DISEASE clinicians to the Synthea provider CSVs.

Why: Synthea picks a clinician whose specialty matches the "specialty" of the module that opens the
visit. The asthma visit submodules ask for ALLERGY/IMMUNOLOGY or PULMONARY DISEASE; without these
columns Synthea silently falls back to a general practitioner.

Run ONCE from the EMR_synthetic folder (after add_rheumatology_clinicians.py was run):
    python add_asthma_specialists.py
Each file is backed up to <name>.asthma.bak first. Safe to re-run (skips files already done).
Assumption imposed: every provider gets 1 allergist/immunologist and 1 pulmonologist (data-generation
convenience, not real-world data).
"""
import csv, shutil
from pathlib import Path

FILES = ["src/main/resources/providers/primary_care_facilities.csv",
         "src/main/resources/providers/hospitals.csv"]
NEW = ["ALLERGY/IMMUNOLOGY", "PULMONARY DISEASE"]

for f in FILES:
    p = Path(f)
    if not p.exists():
        print("skip (not found):", f)
        continue
    with open(p, newline="", encoding="utf-8") as fh:
        rd = csv.DictReader(fh)
        fields, rows = list(rd.fieldnames), list(rd)
    if all(c in fields for c in NEW):
        print("already done:", f)
        continue
    shutil.copy(p, str(p) + ".asthma.bak")
    if "hasSpecialties" not in fields:
        fields += ["hasSpecialties", "GENERAL PRACTICE"]
    fields += [c for c in NEW if c not in fields]
    with open(p, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=fields)
        wr.writeheader()
        for r in rows:
            r["hasSpecialties"] = "true"
            r.setdefault("GENERAL PRACTICE", "1")
            if not r.get("GENERAL PRACTICE"):
                r["GENERAL PRACTICE"] = "1"
            for c in NEW:
                r[c] = "1"
            wr.writerow(r)
    print("updated:", f, len(rows), "rows ->", ", ".join(NEW))
