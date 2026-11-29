# RA prior-auth fixes (v3): what changed and how to run it

RA only. Copy every file below into the EMR-Generation repo at the same path, replacing the old one.

| File | New / changed | What it fixes |
|---|---|---|
| `src/main/resources/modules/rheumatoid_arthritis.json` | changed | Methotrexate now has a dose (7.5 mg weekly, raised to 20 mg weekly at 12 weeks). CDAI scores at diagnosis and at 12 weeks. Methotrexate is no longer stopped when the patient escalates. Picks the test scenario. |
| `src/main/resources/modules/rheumatology/ra_biologic_escalation.json` | rewritten (v3) | Infliximab step first, loading doses, a dose in mg on every order, Simponi Aria never above 2 mg/kg, CDAI/CRP/ESR tied to the response, visits closed properly, about a year of follow-up. |
| `src/main/resources/modules/rheumatology/ra_biologic_dose.json` | **new** | Records one clinic dose (MedicationAdministration). Called at every infusion/injection visit. |
| `src/main/resources/payers/insurance_companies.csv` | changed | Only the 4 test payers (plus the Medicare/Medicaid/Dual rows Synthea needs). |
| `src/main/resources/payers/insurance_plans.csv` | changed | Over 65 → Humana Medicare Advantage; Medicaid-eligible → Blue Shield of California Medi-Cal; everyone else → UnitedHealthcare Commercial or Cigna Commercial (50/50). |
| `src/main/java/org/mitre/synthea/engine/State.java` | EDIT 1/5 | `MedicationEnd` accepts an optional `"reason"`. |
| `src/main/java/org/mitre/synthea/export/FhirR4.java` | EDITS 2–5/5 | Writes the stop date (2), the stop reason (3), the dose unit (4) and the rheumatology specialty code NUCC 207RR0500X (5). |
| `check_ra_modules.py` | **new** (optional, repo root) | Offline checker: structure, a simulated walk of 20,000 patients, and the RA criteria. |

Search for `RA-PA EDIT` to find every Java change. Each one is a few lines, and without the new JSON fields Synthea behaves exactly as before.

## Run it (Windows, from the repo folder)

```
.\gradlew.bat clean build -x test
.\run_synthea.bat -p 100 -s 12345 -m rheumatoid_arthritis California
```

`-m rheumatoid_arthritis` runs only the RA module (plus the core). `California` keeps Medi-Cal realistic. Then check one bundle in `output\fhir\`:

```
Select-String -Path output\fhir\*.json -Pattern '207RR0500X','75847-4','182841002','"unit": "mg"' | Group-Object Pattern | Select Name,Count
```

You should see all four patterns. If the build fails, the error will point to a `RA-PA EDIT` line. These edits were checked against the Synthea source but **could not be compiled here**: Gradle downloads are blocked in my workspace.

## Where each RA criterion now lives in the FHIR bundle

| Criterion | Evidence in the bundle |
|---|---|
| Moderately to severely active RA | Condition 69896004 (ICD-10 M06.9 via the code map) + Observation CDAI 75847-4 > 22 at the request visit |
| Age ≥ 18 | Patient.birthDate (RA starts at 25–80) |
| ≥ 3-month DMARD trial at max dose | MedicationRequest methotrexate 20 mg weekly, started ≥ 40 months before the biologic (7.5 mg order before it) |
| Inadequate response to methotrexate | CDAI > 22 while on 20 mg weekly for months |
| Tried infliximab (BSCA, Humana) | Inflectra (2017+) or Remicade orders + 3 MedicationAdministrations; stopped at week 14 with statusReason 182841002 "Dr stopped drugs - ineffective" and a dispenseRequest.validityPeriod end date |
| No combination with another biologic | Infliximab order is `completed` with a stop date before the new drug starts |
| Prescriber is a rheumatologist | PractitionerRole.specialty 207RR0500X on every add-on visit |
| Dosing per FDA label | Standing MedicationRequest + one MedicationAdministration per dose, dose in mg: Cimzia 400 mg wk 0/2/4 then q4wk; Orencia 500/750/1000 mg by weight wk 0/2/4 then q4wk; Simponi Aria ≤ 2 mg/kg wk 0/4 then q8wk |
| Simponi Aria with methotrexate | Methotrexate order still active, or stopped with reason 182842009 + AllergyIntolerance (type intolerance) to methotrexate 6851 |
| Continuation: ≥ 6 months on drug | Dose visits continue to week 48 (Cimzia/Orencia) or week 52 (Simponi Aria) |
| Continuation: positive response | CDAI 10.1–18 at week 12 and 3–10 at about week 24, down from > 22; CRP and ESR fall too |

## Test scenarios (attribute `ra_pa_test_scenario`)

| Scenario | Share | What is deliberately wrong |
|---|---|---|
| pass | 85% | nothing |
| no_infliximab | 3% | no infliximab trial |
| combo_not_stopped | 3% | infliximab still active when the new drug starts |
| poor_response | 3% | follow-up CDAI stays > 22 |
| no_mtx_no_reason | 3% | Simponi Aria, methotrexate stopped, no intolerance recorded |
| mtx_not_max_dose | 3% | methotrexate stays at 7.5 mg |

The scenario label is **not written into the FHIR file**. To label a bundle, look at which of the patterns above is missing. Some scenarios only fail some payers. For example, `mtx_not_max_dose` still passes UHC through the "prior biologic" option.

## Known limits

- **BSCA pre-2017:** Inflectra was not sold in the US until late 2016, so pass-scenario Simponi Aria patients who escalated in 2014–2016 got Remicade. They will fail BSCA's "preferred infliximab biosimilar" rule. That is historically correct, not a bug.
- **Billing codes:** the J-codes (J0717/J0129/J1602) and medical-vs-pharmacy benefit are still not in the claims. The matcher should map RxNorm → HCPCS itself.
- **Not in any EMR:** prescriber attestations ("unable to self-administer") and PA history cannot be generated.
- **UHC ICD-10 list:** the UHC rule records list only M05.0x/M05.A codes. That is an extractor issue on the rule side; Synthea writes M06.9.
- **Extra MedicationRequests:** every clinic dose also produces a `completed` MedicationRequest. That is standard Synthea behaviour.
- **File size:** escalated patients have about 17 RA visits, so bundles will be bigger.
- **Placeholders:** drug split, methotrexate splits, lab ranges and scenario rates are placeholders, not real-world statistics.
