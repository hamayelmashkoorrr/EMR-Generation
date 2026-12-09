# C2 facts files (patient chart → facts for the matcher)

The matcher never reads raw FHIR. It reads one small **facts file** per patient.

## Files
- `Brunilda665_...facts.json`: RA example (Cimzia, UHC, rheumatologist, passes)
- `Anna632_...facts.json`: asthma example (Xolair vial, Cigna, allergist, passes)
- `fhir_to_facts.py`: makes a facts file for any patient, or a whole folder

```
python fhir_to_facts.py output_ra/fhir --out facts_ra
python fhir_to_facts.py output_asthma/fhir --out facts_asthma
```
The `practitionerInformation*.json` in the same folder is picked up automatically. It's needed to get the prescriber's specialty.

## Shape
```
{
  "schema_version": "facts-0.1",
  "patient_id", "source_file", "disease": "rheumatoid_arthritis" | "asthma",
  "request":      { drug, product, rxnorm, request_date, dose, interval_weeks,
                    administration_setting, requester_npi, prescriber_specialty, payer },
  "facts":        { <fact_name>: FACT, ... },   // as of the request date (initial request)
  "continuation": { as_of, last_clinic_dose, months_on_drug, ... }   // for a renewal
}
FACT = { "value": ..., "status": "found" | "missing", "evidence": [ {resource, date, display} ], ...extra }
```
- `"found"` means the value came from the chart. Counts the chart always records, such as ED visits or steroid bursts, are `"found"` even when they're 0.
- `"missing"` means there's nothing in the chart. The matcher must return **Missing**, never Not Met.
- `evidence` points to the FHIR resources the value came from. The UI shows these as evidence.

## Fact names
**Both diseases:** `age_years`, `sex`, `diagnoses`, `diagnosis_icd10`, `weight_kg`, `concurrent_biologics`, `prior_biologics`

**RA:** `cdai_at_request`, `crp_at_request`, `esr_at_request`, `methotrexate` (each course has max dose, days before the request, days at max dose, active at request and stop reason), `methotrexate_intolerance`, `infliximab`, `nsaid`, `oral_steroid`, `other_csdmards`

**Asthma:** `total_ige`, `blood_eosinophils`, `specific_ige_tests`, `skin_prick_test`, `fev1_pct_predicted`, `fev1_fvc_ratio_pct` (as a percent: 75 means 0.75), `bronchodilator_response`, `act_score_at_request`, `inhaled_corticosteroid` (each course has `dose_level` low/medium/high and `type`), `leukotriene_antagonist`, `rescue_inhaler`, `oral_steroid_bursts_12m`, `ed_visits_12m`, `inpatient_admissions_12m`, `urgent_care_visits_12m`, `oral_steroid_maintenance`

**Always `missing`** (our Synthea charts never contain these):
- RA: attestation (unable to self-administer), RF, anti-CCP, TB screening
- Asthma: exercise or bronchial challenge, worsens on steroid taper, established under a UHC prior authorization, FEV1/FVC below the lower limit of normal, ACQ, add-on maintenance attestation

**Continuation:**
- RA: `cdai_latest`, `cdai_improved`, `methotrexate_still_active`
- Asthma: `act_latest`, `act_improved`, `fev1_pct_latest`, `fev1_improved`, `ics_still_active`
- Both: `clinic_administrations`, `months_on_drug`

Handlers map each rule criterion (its `chart_fact_key` and `criterion_type`) onto one or more of these facts.

## Checked
- On the 6 hand-verified asthma patients, every value matches `asthma_patient_summary.csv`: IgE, weight, ACT, FEV1, FEV1/FVC, bronchodilator response, bursts, ED, inpatient and urgent-care counts, ICS days, specialty and dose count.
- The 5 RA final-check patients run without errors.
