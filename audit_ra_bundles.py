"""Audit Synthea FHIR bundles for the RA-biologic fields the PA matcher needs.
Usage:  python audit_ra_bundles.py <fhir_dir> [--copy-to <dir>]
--copy-to copies only bundles that contain a biologic order (Cimzia/Orencia/Simponi Aria)."""
import json, sys, shutil
from pathlib import Path
BIO = {"795081":"Cimzia","616015":"Orencia","1431647":"Simponi Aria"}
def codes(cc): return [(c.get("system",""),c.get("code")) for c in (cc or {}).get("coding",[])]
def audit(path):
    b = json.loads(Path(path).read_text(encoding="utf-8"))
    res = [e["resource"] for e in b.get("entry",[])]
    bio = [r for r in res if r["resourceType"]=="MedicationRequest"
           and any(c in BIO for _,c in codes(r.get("medicationCodeableConcept")))]
    if not bio: return None
    r0 = min(bio, key=lambda r: r["authoredOn"]); day = r0["authoredOn"][:10]
    ra = [r for r in res if r["resourceType"]=="Condition" and any(c=="69896004" for _,c in codes(r.get("code")))]
    obs = [r for r in res if r["resourceType"]=="Observation"]
    wt = [o for o in obs if any(c=="29463-7" for _,c in codes(o.get("code"))) and o.get("effectiveDateTime","")[:10]==day]
    after = lambda code: [o for o in obs if any(c==code for _,c in codes(o.get("code"))) and o.get("effectiveDateTime","")[:10]>=day]
    mtx = [r for r in res if r["resourceType"]=="MedicationRequest" and any(c=="105585" for _,c in codes(r.get("medicationCodeableConcept")))]
    mtx_start = min((m["authoredOn"][:10] for m in mtx), default=None)
    di = r0.get("dosageInstruction") or [{}]
    t = di[0].get("timing",{}).get("repeat",{}); dose = (di[0].get("doseAndRate") or [{}])[0].get("doseQuantity",{}).get("value")
    return {
      "drug": next(BIO[c] for _,c in codes(r0["medicationCodeableConcept"]) if c in BIO),
      "biologic_start": day,
      "RA_icd10": any("icd-10" in s for r in ra for s,_ in codes(r.get("code"))),
      "dosage": f"{dose} every {t.get('period')} {t.get('periodUnit')}" if dose is not None else None,
      "weight_same_day": wt[0]["valueQuantity"]["value"] if wt else None,
      "crp_after": bool(after("1988-5")), "esr_after": bool(after("4537-7")),
      "mtx_first_order": mtx_start,
      "concurrent_mtx": any(m["authoredOn"][:10]>=day for m in mtx),
    }
if __name__=="__main__":
    d = Path(sys.argv[1]); dest = Path(sys.argv[sys.argv.index("--copy-to")+1]) if "--copy-to" in sys.argv else None
    files = sorted(d.glob("*.json")); n=0
    for f in files:
        if f.name.startswith(("hospitalInformation","practitionerInformation")): continue
        a = audit(f)
        if a is None: continue
        n+=1; print(f.name[:40], a)
        if dest: dest.mkdir(parents=True, exist_ok=True); shutil.copy(f, dest/f.name)
    print(f"\n{n} of {len(files)} bundles contain a biologic order")