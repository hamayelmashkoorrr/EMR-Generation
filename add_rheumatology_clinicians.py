"""OPTIONAL. Gives every provider in the chosen Synthea provider CSVs one RHEUMATOLOGY clinician
so that module-level "specialty": "RHEUMATOLOGY" actually takes effect.
Why: stock CSVs have no hasSpecialties column, so Synthea creates only GENERAL PRACTICE clinicians
and silently falls back to them (Provider.chooseClinicianList).
Assumption this script imposes: EVERY provider in these files has exactly 1 rheumatologist + 1 GP.
That is not real-world data - it is a data-generation convenience.
Usage (from the synthea folder):  python add_rheumatology_clinicians.py
Backs up each file to <name>.csv.bak first. Safe to re-run."""
import csv, shutil
from pathlib import Path
FILES = ["src/main/resources/providers/primary_care_facilities.csv",
         "src/main/resources/providers/hospitals.csv"]
for f in FILES:
    p = Path(f)
    if not p.exists(): print("skip (not found):", f); continue
    with open(p, newline="", encoding="utf-8") as fh:
        rd = csv.DictReader(fh); fields = list(rd.fieldnames); rows = list(rd)
    if "RHEUMATOLOGY" in fields: print("already done:", f); continue
    shutil.copy(p, str(p) + ".bak")
    fields += ["hasSpecialties", "GENERAL PRACTICE", "RHEUMATOLOGY"]
    with open(p, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=fields); wr.writeheader()
        for r in rows:
            r.update({"hasSpecialties": "true", "GENERAL PRACTICE": "1", "RHEUMATOLOGY": "1"}); wr.writerow(r)
    print("updated:", f, len(rows), "rows")