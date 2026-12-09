# Asthma prior-auth (Xolair / Tezspire): what changed, where it goes, how to run it

This uses the same approach as RA. It covers asthma only, and it needs the RA changes (Java EDITs 1–5) to be in place already.

## Files: where each one goes (paths from the EMR_synthetic folder)

| File | Folder | New / replace | What it does |
|---|---|---|---|
| `asthma.json` | `src/main/resources/modules/` | replace | Test mode: everyone gets asthma and it never goes away. Picks an early (Xolair, 2004+) or late (2022+) era, and calls the add-on once per patient, at age 12 or older. |
| `asthma_biologic_escalation.json` | `src/main/resources/modules/pulmonology/` (new folder) | new | The whole severe-asthma pathway, described below. |
| `asthma_biologic_dose.json` | same `pulmonology/` folder | new | Records one clinic dose in mg (MedicationAdministration). |
| `asthma_visit_allergist.json`, `asthma_visit_pulmonologist.json`, `asthma_visit_gp.json` | same `pulmonology/` folder | new | Each opens a visit with the right kind of doctor. |
| `ra_icd10_code_map.json` | `src/main/resources/export/` | replace | Keeps RA's M06.9 and adds asthma: J45.909, J45.40, J45.50. |
| `insurance_companies.csv`, `insurance_plans.csv` | `src/main/resources/payers/` | replace | Adds **Blue Shield of California Commercial**. Patients under 65 who don't qualify for Medicaid now split three ways: UHC, Cigna and BSC. |
| `FhirR4.java` | `src/main/java/org/mitre/synthea/export/` | replace | Includes all the RA edits, plus **ASTHMA-PA EDIT A**: allergist 207K00000X and pulmonologist 207RP1001X. |
| `CoverageRecord.java` | `src/main/java/org/mitre/synthea/world/concepts/healthinsurance/` | replace | **ASTHMA-PA EDIT B**: gives modules the payer name, so a module can tell pharmacy-benefit from medical-benefit payers. |
| `add_asthma_specialists.py` | EMR_synthetic folder | new (run once) | Adds allergist and pulmonologist doctors to the provider CSVs. |
| `summarize_asthma_output.py` | EMR_synthetic folder | new | Builds the answer key, `asthma_patient_summary.csv`. |
| `build_asthma.py`, `check_asthma_modules.py` | EMR_synthetic folder (optional) | new | The generator for the JSON files, and the offline checker. |

## Run

```
python add_asthma_specialists.py
.\gradlew.bat clean build -x test
.\run_synthea.bat -p 300 -s 2026 -a 18-75 -m asthma California *> run_log.txt
python summarize_asthma_output.py output/fhir
```
Rename the old `output` folder first.

## What the add-on generates

1. **Step-up visit with the specialist.** ACT < 20, spirometry, FEV1 < 80% predicted, FEV1/FVC < 80%. The old ICS is stopped with the reason "ineffective". **Advair 500/50**, 1 puff twice a day (fluticasone 1000 mcg/day = high dose), is started. Half the patients also get montelukast 10 mg.
2. **The next 6–12 months.** An urgent-care visit with a prednisone burst (40 mg × 5 days), then an ED visit with a burst. Half are also admitted to hospital for 3 days with a burst.
3. **Candidacy (prescribing) visit.** The allergist sees Xolair patients and the pulmonologist sees Tezspire patients. Recorded:
   - weight
   - ACT, including the rescue-inhaler item
   - FEV1 % predicted and FEV1/FVC
   - FEV1 before and after a bronchodilator: at least 15% and 300 mL better
   - blood eosinophils and total IgE
   - for allergic patients: a skin prick test, plus dust-mite and cat specific IgE

   The diagnosis is re-coded as **moderate or severe persistent (allergic) asthma**.
4. **Drug and dose.**
   - **Xolair:** dose from the FDA table using weight × IgE, 150–375 mg every 2 or 4 weeks.
   - **Tezspire:** 210 mg every 4 weeks.
5. **Product and route by payer** (from the rule records):

| Drug | Pharmacy benefit (self-injection) | Medical benefit (clinic, every dose recorded) |
|---|---|---|
| Xolair | UHC, Humana (2022+): prefilled syringe, first 3 doses in clinic | Cigna, Blue Shield (and anyone before 2022): vial |
| Tezspire | Humana, Cigna: pen from 2023 (first dose in clinic); prefilled syringe in clinic in 2022 | UHC, Blue Shield: vial |

6. **52 weeks of follow-up.** Clinic dose visits for the medical route. Response checks at weeks 16 and 52: ACT ≥ 20, rare rescue-inhaler use, FEV1 % predicted up, no steroid bursts. The ICS/LABA stays active.

## Test scenarios (attribute `asthma_pa_test_scenario`, not exported)

| Scenario | Share | What is deliberately missing |
|---|---|---|
| pass | 86% | nothing |
| ige_out_of_range | 2% | Xolair: total IgE 10–28 (< 30) |
| no_allergen_test | 2% | Xolair: no prick test, no specific IgE |
| ics_not_high_dose | 2% | Advair 250/50 (500 mcg/day) instead of 500/50 |
| no_exacerbations | 2% | no bursts, ED, urgent-care or hospital visits in the prior year |
| concurrent_biologic | 2% | Nucala still active when the new drug starts (2016+) |
| poor_response | 2% | ACT stays < 20 on therapy, plus 2 steroid bursts on therapy |
| non_specialist_prescriber | 2% | biologic ordered at a GP visit |

## Where each attribute from the step-1 lists lives in the FHIR file

| Attribute ids | FHIR evidence |
|---|---|
| ctx.payer | ExplanationOfBenefit → contained Coverage.type.text (payer name) |
| ctx.benefit_type / product_form | RxNorm product of the biologic MedicationRequest (vial / prefilled syringe / pen), and whether doses are MedicationAdministrations |
| pt.age_years, pt.weight_kg | Patient.birthDate; Observation 29463-7 |
| dx.asthma_code | Condition 427295004 / 426656000 / 10676391000119108 / 10675431000119106, plus ICD-10 J45.40 / J45.50 coding |
| ige.total_baseline | Observation 19113-0 (IU/mL) before the start date |
| ige.test_skin / test_blood / test_invitro | Procedure 37968009; Observations 6095-4 and 6833-8 (kU/L, ≥ 0.35 = positive) |
| ctl.act | Observation 82668-5 (two values < 20: step-up and candidacy) |
| exa.systemic_cs_bursts | MedicationRequest prednisone 312615, 40 mg daily, with start and stop dates |
| exa.ed_visit / hospitalization / urgent_care_visit | Encounter class EMER (183478001) / IMP (32485007) / urgent care type 702927004, reason = asthma |
| lf.fev1_pct_pred, lf.fev1_fvc | Observations 20152-5 (%), 19926-5 (% — Synthea style: 75 = 0.75) |
| lf.fev1_response_bd | Observations 20157-4 (pre) and 20155-8 (post), in L |
| med.ics / ics_laba_combo / additional_controller / duration | Advair 896229 (or 896209) and montelukast 200224 MedicationRequests with dosage and start date (≥ 3 months before the biologic) |
| med.ics_maintenance_ongoing | the Advair MedicationRequest is still `active` |
| med.rescue_medication_use, resp.rescue_med | ACT item 82672-7 (1 = 3+ times/day … 5 = never), before vs after |
| bio.concurrent | Nucala 1720606 MedicationRequest active at the start date (fail scenario only) |
| xol/tez start date, months on therapy, dose | biologic MedicationRequest (authoredOn, dose in mg, period in weeks); MedicationAdministrations |
| resp.* | week-16 and week-52 ACT, FEV1 % predicted, no new prednisone bursts |
| rx.specialty | PractitionerRole.specialty of the requester: 207K00000X / 207RP1001X |

## Not generated (for the matcher to handle)

- **ACQ:** there's no LOINC code for it. UHC accepts ACT as the alternative.
- **Exercise / methacholine challenge:** Cigna accepts reversibility instead.
- **FEV1/FVC below the lower limit of normal, bronchodilator withhold:** not computed. FEV1/FVC is always < 80%.
- **Other not-EMR items:**
  - UHC Path 1 "established under an active UHC medical PA"
  - HCPCS J2357 / J2356
  - Omlyclo
  - site-of-care reasons
  - J82.83 eosinophilic asthma code
  - "responded as determined by prescriber" (use the ACT and FEV1 change)
- **Follow-up after the run date:** patients who started less than a year before the run date have no week-52 data. The summary marks them "follow-up < 1 year".
