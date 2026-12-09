"""Builds the Asthma prior-auth (Xolair / Tezspire) Synthea files.

Usage: python3 build_asthma.py <original asthma.json> <output modules dir>
Writes:
  asthma.json                                   (edited base module)
  pulmonology/asthma_biologic_escalation.json   (new add-on)
  pulmonology/asthma_biologic_dose.json         (new: one clinic dose)
  pulmonology/asthma_visit_allergist.json       (new: opens a visit with an allergist/immunologist)
  pulmonology/asthma_visit_pulmonologist.json   (new: opens a visit with a pulmonologist)
  pulmonology/asthma_visit_gp.json              (new: opens a visit with a general practitioner)
"""
import json, os, sys
from collections import OrderedDict as OD

ORIG, OUT = sys.argv[1], sys.argv[2]
os.makedirs(os.path.join(OUT, "pulmonology"), exist_ok=True)
SCT, LOINC, RX = "SNOMED-CT", "LOINC", "RxNorm"
REASON = "asthma_condition"   # attribute set by the base module's asthma ConditionOnset states

# ---------------------------------------------------------------- codes (all verified, see remarks)
ENC_PROBLEM = [{"system": SCT, "code": "185347001", "display": "Encounter for problem (procedure)"}]
ENC_URGENT = [{"system": SCT, "code": "702927004", "display": "Urgent care clinic (environment)"}]
ENC_ED = [{"system": SCT, "code": "183478001", "display": "Emergency hospital admission for asthma (procedure)"}]
ENC_INPT = [{"system": SCT, "code": "32485007", "display": "Hospital admission (procedure)"}]
SPIROMETRY = [{"system": SCT, "code": "127783003", "display": "Spirometry (procedure)"}]
PRICK_TEST = [{"system": SCT, "code": "37968009", "display": "Prick test (procedure)"}]
COND = {
    "mod_allergic": {"system": SCT, "code": "10676391000119108", "display": "Moderate persistent allergic asthma (disorder)"},
    "sev_allergic": {"system": SCT, "code": "10675431000119106", "display": "Severe persistent allergic asthma (disorder)"},
    "sev": {"system": SCT, "code": "426656000", "display": "Severe persistent asthma (disorder)"},
}
L = lambda code, disp: [{"system": LOINC, "code": code, "display": disp}]
ACT_TOTAL = L("82668-5", "Total score [ACT]")
ACT_RESCUE = L("82672-7", "How often have you used your rescue inhaler or nebulizer medication (such as albuterol) during the past 4 weeks [ACT]")
FEV1_PCT = L("20152-5", "FEV1 measured/predicted")
FEV1_FVC = L("19926-5", "FEV1/FVC")
FEV1_PRE = L("20157-4", "FEV1 --pre bronchodilation")
FEV1_POST = L("20155-8", "FEV1 --post bronchodilation")
EOS = L("711-2", "Eosinophils [#/volume] in Blood by Automated count")
IGE_TOTAL = L("19113-0", "IgE [Units/volume] in Serum or Plasma")
IGE_MITE = L("6095-4", "American house dust mite IgE Ab [Units/volume] in Serum")
IGE_CAT = L("6833-8", "Cat dander IgE Ab [Units/volume] in Serum")
R = lambda code, disp: {"system": RX, "code": code, "display": disp}
ADVAIR_500 = R("896229", "60 ACTUAT fluticasone propionate 0.5 MG/ACTUAT / salmeterol 0.05 MG/ACTUAT Dry Powder Inhaler [Advair]")
ADVAIR_250 = R("896209", "60 ACTUAT Fluticasone propionate 0.25 MG/ACTUAT / salmeterol 0.05 MG/ACTUAT Dry Powder Inhaler")
MONTELUKAST = R("200224", "montelukast 10 MG Oral Tablet")
PREDNISONE = R("312615", "predniSONE 20 MG Oral Tablet")
NUCALA = R("1720606", "mepolizumab 100 MG Injection [Nucala]")
PRODUCTS = {
    "xolair_vial": R("1657212", "omalizumab 150 MG Injection [Xolair]"),
    "xolair_pfs": R("2058946", "1 ML omalizumab 150 MG/ML Prefilled Syringe [Xolair]"),
    "tezspire_vial": R("2587800", "1.91 ML tezepelumab-ekko 110 MG/ML Injection [Tezspire]"),
    "tezspire_pfs": R("2587806", "1.91 ML tezepelumab-ekko 110 MG/ML Prefilled Syringe [Tezspire]"),
    "tezspire_pen": R("2628923", "1.91 ML tezepelumab-ekko 110 MG/ML Auto-Injector [Tezspire]"),
}
STOP_INEFFECTIVE = {"system": SCT, "code": "182841002", "display": "Dr stopped drugs - ineffective"}

# Xolair asthma dose table, patients >= 12 y (FDA label Table 1). Rows = pretreatment IgE band,
# columns = weight 30-60 / >60-70 / >70-90 / >90-150 kg. (mg, every N weeks); None = no dose.
IGE_BANDS = [(30, 100), (101, 200), (201, 300), (301, 400), (401, 500), (501, 600), (601, 700)]
XOLAIR_TABLE = [
    [(150, 4), (150, 4), (150, 4), (300, 4)],
    [(300, 4), (300, 4), (300, 4), (225, 2)],
    [(300, 4), (225, 2), (225, 2), (300, 2)],
    [(225, 2), (225, 2), (300, 2), None],
    [(300, 2), (300, 2), (375, 2), None],
    [(300, 2), (375, 2), None, None],
    [(375, 2), None, None, None],
]
WEIGHT_COLS = [("w1", 60.0001), ("w2", 70.0001), ("w3", 90.0001), ("w4", None)]   # upper bounds (exclusive)
BAND_WEIGHTS = [0.30, 0.25, 0.20, 0.10, 0.08, 0.05, 0.02]   # PLACEHOLDER spread of IgE values


# ---------------------------------------------------------------- helpers
def obs(codes, unit, low, high, nxt, cat="laboratory", dec=0, remark=None):
    s = OD(type="Observation", category=cat, unit=unit, codes=codes,
           range=OD(low=low, high=high, decimals=dec), direct_transition=nxt)
    if remark:
        s["remarks"] = [remark]
    return s


def proc(codes, nxt):
    return OD(type="Procedure", reason=REASON, codes=codes, direct_transition=nxt)


def setattr_(name, value, nxt):
    return OD(type="SetAttribute", attribute=name, value=value, direct_transition=nxt)


def delay(lo, hi, unit, nxt):
    if lo == hi:
        return OD(type="Delay", exact=OD(quantity=lo, unit=unit), direct_transition=nxt)
    return OD(type="Delay", range=OD(low=lo, high=hi, unit=unit), direct_transition=nxt)


def a(name, value, op="=="):
    return OD(condition_type="Attribute", attribute=name, operator=op, value=value)


def is_nil(name):
    return OD(condition_type="Attribute", attribute=name, operator="is nil")


def AND(*c):
    return OD(condition_type="And", conditions=list(c))


def OR(*c):
    return OD(condition_type="Or", conditions=list(c))


def NOT(c):
    return OD(condition_type="Not", condition=c)


def date_ge(y):
    return OD(condition_type="Date", operator=">=", year=y)


def wlt(v):
    return OD(condition_type="Vital Sign", vital_sign="Weight", operator="<", value=v)


def ct(*pairs):
    """conditional_transition list from (condition or None, target) pairs"""
    out = []
    for c, t in pairs:
        out.append(OD(condition=c, transition=t) if c is not None else OD(transition=t))
    return out


def dt(*pairs):
    return [OD(distribution=p, transition=t) for p, t in pairs]


def rx(amount, freq, period, unit, dose_unit, supply_qty, supply_unit):
    # "duration" is REQUIRED with a period: Synthea's cost code divides duration by period and crashes
    # on a non-terminating decimal otherwise (the RA bug). Keep duration a whole multiple of period.
    return OD(dosage=OD(amount=amount, frequency=freq, period=period, unit=unit, dose_unit=dose_unit),
              duration=OD(quantity=supply_qty, unit=supply_unit))


def order(code, presc, nxt, attr=None, chronic=True, remark=None, admin=False):
    s = OD(type="MedicationOrder", reason=REASON, codes=[code])
    if admin:
        s["administration"] = True
    else:
        s["chronic"] = chronic
    s["prescription"] = presc
    if attr:
        s["assign_to_attribute"] = attr
    if remark:
        s["remarks"] = remark if isinstance(remark, list) else [remark]
    s["direct_transition"] = nxt
    return s


def biologic_rx(mg, every_weeks):
    return rx(mg, 1, every_weeks, "weeks", "mg", every_weeks, "weeks")


def call(sub, nxt, remark=None):
    s = OD(type="CallSubmodule", submodule=sub, direct_transition=nxt)
    if remark:
        s["remarks"] = [remark]
    return s


S = OD()   # escalation states


def specialist_visit(name, nxt, allow_gp=False):
    """Opens a visit with the patient's specialist (attribute asthma_specialist) via a tiny submodule,
    because Synthea picks the clinician's specialty from the module that holds the Encounter state."""
    opts = []
    if allow_gp:
        opts.append((a("asthma_pa_test_scenario", "non_specialist_prescriber"), name + "_GP"))
        S[name + "_GP"] = call("pulmonology/asthma_visit_gp", nxt,
                               "Test scenario non_specialist_prescriber: biologic ordered by a general practitioner.")
    opts += [(a("asthma_specialist", "allergist"), name + "_Allergist"), (None, name + "_Pulmonologist")]
    S[name] = OD(type="Simple", conditional_transition=ct(*opts))
    S[name + "_Allergist"] = call("pulmonology/asthma_visit_allergist", nxt)
    S[name + "_Pulmonologist"] = call("pulmonology/asthma_visit_pulmonologist", nxt)


def burst(prefix, enc_class, enc_codes, nxt, inpatient_days=None):
    """An asthma exacerbation treated with a 5-day oral steroid burst (prednisone 40 mg daily)."""
    S[prefix + "_Visit"] = OD(type="Encounter", encounter_class=enc_class, reason=REASON, codes=enc_codes,
                              direct_transition=prefix + "_Prednisone")
    after = prefix + "_Stay" if inpatient_days else prefix + "_End_Visit"
    S[prefix + "_Prednisone"] = order(PREDNISONE, rx(40, 1, 1, "days", "mg", 5, "days"), after, chronic=False,
                                      remark="Systemic corticosteroid burst: prednisone 40 mg once daily for 5 days "
                                             "(each burst >= 3 days, as UHC asks).")
    if inpatient_days:
        S[prefix + "_Stay"] = delay(inpatient_days, inpatient_days, "days", prefix + "_End_Visit")
        S[prefix + "_End_Visit"] = OD(type="EncounterEnd", direct_transition=prefix + "_Course")
        S[prefix + "_Course"] = delay(5 - inpatient_days, 5 - inpatient_days, "days", prefix + "_Stop_Prednisone")
    else:
        S[prefix + "_End_Visit"] = OD(type="EncounterEnd", direct_transition=prefix + "_Course")
        S[prefix + "_Course"] = delay(5, 5, "days", prefix + "_Stop_Prednisone")
    S[prefix + "_Stop_Prednisone"] = OD(type="MedicationEnd", medication_order=prefix + "_Prednisone",
                                        direct_transition=nxt)


def control_panel(prefix, good, nxt):
    """ACT total + ACT rescue-inhaler item + spirometry. good=True -> controlled values."""
    if good:
        vals = dict(act=(20, 25), rescue=(4, 5), pct=(80, 95), ratio=(76, 85))
        r = "Response: ACT >= 20 (well controlled), rescue inhaler rarely used, FEV1 % predicted up from baseline."
    else:
        vals = dict(act=(10, 17), rescue=(1, 2), pct=(50, 75), ratio=(55, 75))
        r = "Uncontrolled: ACT < 20, rescue inhaler daily, FEV1 < 80% predicted, FEV1/FVC < 80%."
    S[prefix + "_ACT"] = obs(ACT_TOTAL, "{score}", *vals["act"], prefix + "_ACT_Rescue", cat="survey", remark=r)
    S[prefix + "_ACT_Rescue"] = obs(ACT_RESCUE, "{score}", *vals["rescue"], prefix + "_Spirometry", cat="survey",
                                    remark="ACT item 4 (1 = 3+ times a day ... 5 = not at all): rescue-medication use.")
    S[prefix + "_Spirometry"] = proc(SPIROMETRY, prefix + "_FEV1_Pct")
    S[prefix + "_FEV1_Pct"] = obs(FEV1_PCT, "%", *vals["pct"], prefix + "_FEV1_FVC", cat="exam")
    S[prefix + "_FEV1_FVC"] = obs(FEV1_FVC, "%", *vals["ratio"], nxt, cat="exam",
                                  remark="Synthea records FEV1/FVC as a percent (as in its COPD module): 75 = 0.75.")


# ====================================================================== ESCALATION MODULE
S["Initial"] = OD(type="Initial", direct_transition="Mark_Lifelong")
S["Mark_Lifelong"] = setattr_("asthma_type", "lifelong", "Mark_Escalated")
S["Mark_Escalated"] = setattr_("asthma_escalated", True, "Scenario_Dice")
SCEN = [("pass", 0.86), ("ige_out_of_range", 0.02), ("no_allergen_test", 0.02), ("ics_not_high_dose", 0.02),
        ("no_exacerbations", 0.02), ("concurrent_biologic", 0.02), ("poor_response", 0.02),
        ("non_specialist_prescriber", 0.02)]
S["Scenario_Dice"] = OD(type="Simple", remarks=[
    "TEST SCENARIO for the prior-auth matcher (data-generation setting, not epidemiology). One defect each:",
    " pass                      86%",
    " ige_out_of_range           2%  Xolair: baseline total IgE < 30 IU/mL",
    " no_allergen_test           2%  Xolair: no skin prick test and no allergen-specific IgE",
    " ics_not_high_dose          2%  Advair 250/50 (fluticasone 500 mcg/day) instead of 500/50 (1000 mcg/day)",
    " no_exacerbations           2%  no steroid bursts / ED / urgent care / hospital in the year before",
    " concurrent_biologic        2%  an active Nucala (mepolizumab) order when the new biologic starts",
    " poor_response              2%  ACT stays < 20, FEV1 flat, 2 steroid bursts while on the biologic",
    " non_specialist_prescriber  2%  biologic ordered at a general-practice visit",
    "Saved in attribute asthma_pa_test_scenario (internal only - not exported)."],
    distributed_transition=dt(*[(p, "Scenario_" + n) for n, p in SCEN]))
for n, _ in SCEN:
    S["Scenario_" + n] = setattr_("asthma_pa_test_scenario", n, "Drug_Choice")

S["Drug_Choice"] = OD(type="Simple", remarks=[
    "Xolair asthma approval Jun 2003; Tezspire Dec 2021. Before 2022 only Xolair exists, so every",
    "patient escalated then is the allergic type. From 2022: PLACEHOLDER 50/50 Xolair / Tezspire."],
    conditional_transition=ct((date_ge(2022), "Drug_Choice_2022"), (None, "Choose_Xolair")))
S["Drug_Choice_2022"] = OD(type="Simple", distributed_transition=dt((0.5, "Choose_Xolair"), (0.5, "Choose_Tezspire")))
S["Choose_Xolair"] = setattr_("asthma_bio_drug", "xolair", "Xolair_Specialist")
S["Xolair_Specialist"] = setattr_("asthma_specialist", "allergist", "Xolair_Phenotype")
S["Xolair_Phenotype"] = setattr_("asthma_phenotype", "allergic", "Scenario_Validity")
S["Choose_Tezspire"] = setattr_("asthma_bio_drug", "tezspire", "Tezspire_Specialist")
S["Tezspire_Specialist"] = setattr_("asthma_specialist", "pulmonologist", "Tezspire_Phenotype_Dice")
S["Tezspire_Phenotype_Dice"] = OD(type="Simple", remarks=["Tezspire has no phenotype limit. PLACEHOLDER 50/50."],
    distributed_transition=dt((0.5, "Tezspire_Allergic"), (0.5, "Tezspire_NonAllergic")))
S["Tezspire_Allergic"] = setattr_("asthma_phenotype", "allergic", "Scenario_Validity")
S["Tezspire_NonAllergic"] = setattr_("asthma_phenotype", "non_allergic", "Scenario_Validity")
S["Scenario_Validity"] = OD(type="Simple", remarks=[
    "IgE / allergen-test defects only matter for Xolair; Nucala exists only from Nov 2015."],
    conditional_transition=ct(
        (AND(OR(a("asthma_pa_test_scenario", "ige_out_of_range"), a("asthma_pa_test_scenario", "no_allergen_test")),
             a("asthma_bio_drug", "tezspire")), "Scenario_Reset_Pass"),
        (AND(a("asthma_pa_test_scenario", "concurrent_biologic"), NOT(date_ge(2016))), "Scenario_Reset_Pass"),
        (None, "StepUp_Visit")))
S["Scenario_Reset_Pass"] = setattr_("asthma_pa_test_scenario", "pass", "StepUp_Visit")

# ---- Phase A: step-up to high-dose ICS/LABA (+/- LTRA), >= 3 months before the biologic
specialist_visit("StepUp_Visit", "StepUp_Vitals")
S["StepUp_Vitals"] = call("encounter/vitals", "StepUp_ACT")
control_panel("StepUp", False, "Stop_Previous_ICS")
S["Stop_Previous_ICS"] = OD(type="MedicationEnd", referenced_by_attribute="maintenance_inhaler",
    reason=STOP_INEFFECTIVE, remarks=["Stock low/medium-dose ICS (no dose in stock Synthea) stopped: not controlling asthma."],
    direct_transition="ICS_LABA_Choice")
S["ICS_LABA_Choice"] = OD(type="Simple", conditional_transition=ct(
    (a("asthma_pa_test_scenario", "ics_not_high_dose"), "Start_Advair_250_50"), (None, "Start_Advair_500_50")))
INHALER = rx(1, 2, 1, "days", "{actuat}", 30, "days")
S["Start_Advair_500_50"] = order(ADVAIR_500, INHALER, "LTRA_Choice", attr="maintenance_inhaler", remark=[
    "High-dose ICS/LABA: 1 inhalation of fluticasone propionate 500 mcg / salmeterol 50 mcg twice daily",
    "= fluticasone 1000 mcg/day (highest Advair Diskus strength = 'maximally dosed'; > 440 mcg/day Humana example)."])
S["Start_Advair_250_50"] = order(ADVAIR_250, INHALER, "LTRA_Choice", attr="maintenance_inhaler", remark=[
    "Test scenario ics_not_high_dose: fluticasone 250/salmeterol 50 twice daily = 500 mcg/day (medium dose)."])
S["LTRA_Choice"] = OD(type="Simple", remarks=["PLACEHOLDER: half also get montelukast (LTRA = extra controller)."],
    distributed_transition=dt((0.5, "Start_Montelukast"), (0.5, "End_StepUp_Visit")))
S["Start_Montelukast"] = order(MONTELUKAST, rx(10, 1, 1, "days", "mg", 30, "days"), "End_StepUp_Visit")
S["End_StepUp_Visit"] = OD(type="EncounterEnd", direct_transition="Exacerbation_Branch")
S["Exacerbation_Branch"] = OD(type="Simple", conditional_transition=ct(
    (a("asthma_pa_test_scenario", "no_exacerbations"), "Quiet_Year"), (None, "Wait_Exacerbation_1")))
S["Quiet_Year"] = delay(6, 9, "months", "Candidacy_Visit")
S["Wait_Exacerbation_1"] = delay(2, 3, "months", "Exac1_Visit")
burst("Exac1", "urgentcare", ENC_URGENT, "Wait_Exacerbation_2")
S["Wait_Exacerbation_2"] = delay(2, 3, "months", "Exac2_Visit")
burst("Exac2", "emergency", ENC_ED, "Hospitalization_Choice")
S["Hospitalization_Choice"] = OD(type="Simple", remarks=["PLACEHOLDER: half are also admitted once."],
    distributed_transition=dt((0.5, "Wait_Exacerbation_3"), (0.5, "Wait_Before_Candidacy")))
S["Wait_Exacerbation_3"] = delay(1, 2, "months", "Exac3_Visit")
burst("Exac3", "inpatient", ENC_INPT, "Wait_Before_Candidacy", inpatient_days=3)
S["Wait_Before_Candidacy"] = delay(1, 3, "months", "Candidacy_Visit")

# ---- Phase B: candidacy visit (prescribing visit)
specialist_visit("Candidacy_Visit", "Candidacy_Vitals", allow_gp=True)
S["Candidacy_Vitals"] = call("encounter/vitals", "Candidacy_ACT", "Weight (LOINC 29463-7) used for the Xolair dose.")
control_panel("Candidacy", False, "Candidacy_FEV1_Pre")
S["Candidacy_FEV1_Pre"] = obs(FEV1_PRE, "L", 1.8, 2.0, "Candidacy_FEV1_Post", cat="exam", dec=2)
S["Candidacy_FEV1_Post"] = obs(FEV1_POST, "L", 2.3, 2.5, "Candidacy_Eosinophils", cat="exam", dec=2,
    remark="Reversibility: post minus pre >= 0.30 L and >= 15% by construction (Cigna: >= 12% AND >= 200 mL).")
S["Candidacy_Eosinophils"] = obs(EOS, "10*3/uL", 0.15, 0.6, "Allergy_Workup_Check", dec=2)
S["Allergy_Workup_Check"] = OD(type="Simple", conditional_transition=ct(
    (a("asthma_phenotype", "non_allergic"), "NonAllergic_IgE"),
    (a("asthma_pa_test_scenario", "no_allergen_test"), "Severity_Update"),
    (None, "Skin_Prick_Test")))
S["NonAllergic_IgE"] = obs(IGE_TOTAL, "[IU]/mL", 5, 60, "Severity_Update", remark="Non-allergic Tezspire patient.")
S["Skin_Prick_Test"] = proc(PRICK_TEST, "Specific_IgE_Dust_Mite")
S["Specific_IgE_Dust_Mite"] = obs(IGE_MITE, "kU/L", 0.7, 30, "Specific_IgE_Cat", dec=2,
    remark="Perennial aeroallergen sensitization: specific IgE >= 0.35 kU/L is positive.")
S["Specific_IgE_Cat"] = obs(IGE_CAT, "kU/L", 0.35, 15, "Severity_Update", dec=2)
S["Severity_Update"] = OD(type="ConditionEnd", referenced_by_attribute=REASON, remarks=[
    "Replace the stock unspecified 'Asthma' with a severity-coded diagnosis (maps to ICD-10 J45.40 / J45.50)."],
    direct_transition="Severity_Choice")
S["Severity_Choice"] = OD(type="Simple", conditional_transition=ct(
    (a("asthma_phenotype", "non_allergic"), "Dx_Severe_Persistent"),
    (a("asthma_bio_drug", "tezspire"), "Dx_Severe_Persistent_Allergic"),
    (None, "Xolair_Severity_Dice")))
S["Xolair_Severity_Dice"] = OD(type="Simple", remarks=["Xolair: moderate-to-severe. PLACEHOLDER 50/50."],
    distributed_transition=dt((0.5, "Dx_Moderate_Persistent_Allergic"), (0.5, "Dx_Severe_Persistent_Allergic")))
for st_name, key in (("Dx_Severe_Persistent", "sev"), ("Dx_Severe_Persistent_Allergic", "sev_allergic"),
                     ("Dx_Moderate_Persistent_Allergic", "mod_allergic")):
    S[st_name] = OD(type="ConditionOnset", assign_to_attribute=REASON, codes=[COND[key]],
                    direct_transition="Concurrent_Biologic_Check")
S["Concurrent_Biologic_Check"] = OD(type="Simple", conditional_transition=ct(
    (a("asthma_pa_test_scenario", "concurrent_biologic"), "Start_Nucala"), (None, "Route_Choice")))
S["Start_Nucala"] = order(NUCALA, biologic_rx(100, 4), "Route_Choice", remark=
    "Test scenario concurrent_biologic: anti-IL5 still active (never stopped) when the new biologic starts.")

# ---- route: pharmacy (self-injection) vs medical (clinic) benefit, chosen from the payer
pharm_xol = OR(a("payer_name", "UnitedHealthcare Commercial"), a("payer_name", "Humana Medicare Advantage"))
pharm_tez = OR(a("payer_name", "Humana Medicare Advantage"), a("payer_name", "Cigna Commercial"))
S["Route_Choice"] = OD(type="Simple", remarks=[
    "Benefit routing from the rule records: Xolair = pharmacy at UHC and Humana, medical at Cigna and Blue Shield;",
    "Tezspire = pharmacy at Humana and Cigna, medical at UHC and Blue Shield. Needs ASTHMA-PA EDIT B (payer_name).",
    "Self-injection only once the label allowed it: Xolair prefilled syringe Apr 2021 (first 3 doses still in",
    "clinic), Tezspire pen Feb 2023 (first dose in clinic for training). Before that, clinic doses."],
    conditional_transition=ct(
        (AND(a("asthma_bio_drug", "xolair"), pharm_xol, date_ge(2022)), "Form_Xolair_PFS"),
        (a("asthma_bio_drug", "xolair"), "Form_Xolair_Vial"),
        (AND(pharm_tez, date_ge(2023)), "Form_Tezspire_Pen"),
        (pharm_tez, "Form_Tezspire_PFS"),
        (None, "Form_Tezspire_Vial")))
FORMS = [("Xolair_PFS", "xolair_pfs", "pharmacy", 3), ("Xolair_Vial", "xolair_vial", "medical", 999),
         ("Tezspire_Pen", "tezspire_pen", "pharmacy", 1), ("Tezspire_PFS", "tezspire_pfs", "pharmacy", 999),
         ("Tezspire_Vial", "tezspire_vial", "medical", 999)]
for nm, form, route, clinic in FORMS:
    S["Form_" + nm] = setattr_("asthma_form", form, "Route_" + nm)
    S["Route_" + nm] = setattr_("asthma_route", route, "Clinic_Doses_" + nm)
    nxt = "Xolair_Weight_Band" if form.startswith("xolair") else "Key_tezspire_" + form.split("_")[1] + "_210_q4"
    S["Clinic_Doses_" + nm] = setattr_("asthma_clinic_doses_left", clinic, nxt)

# ---- Xolair dose from weight x IgE
S["Xolair_Weight_Band"] = OD(type="Simple", remarks=["Weight columns of the FDA dose table (Vital Sign = latest weight)."],
    conditional_transition=ct(*[(wlt(ub) if ub else None, "Xolair_" + w) for w, ub in WEIGHT_COLS]))
for wi, (w, _) in enumerate(WEIGHT_COLS):
    valid = [bi for bi in range(len(IGE_BANDS)) if XOLAIR_TABLE[bi][wi]]
    tot = sum(BAND_WEIGHTS[bi] for bi in valid)
    S["Xolair_" + w] = OD(type="Simple", conditional_transition=ct(
        (a("asthma_pa_test_scenario", "ige_out_of_range"), f"IgE_Low_{w}"), (None, f"Xolair_{w}_IgE_Dice")))
    S[f"IgE_Low_{w}"] = obs(IGE_TOTAL, "[IU]/mL", 10, 28, f"Cell_b0_{w}",
                            remark="Test scenario ige_out_of_range: below the 30 IU/mL floor; dosed as the lowest row anyway.")
    probs = [round(BAND_WEIGHTS[bi] / tot, 4) for bi in valid]
    probs[-1] = round(1 - sum(probs[:-1]), 4)
    S[f"Xolair_{w}_IgE_Dice"] = OD(type="Simple", remarks=["Only IgE rows that have a dose for this weight."],
        distributed_transition=dt(*[(p, f"IgE_b{bi}_{w}") for p, bi in zip(probs, valid)]))
    for bi in valid:
        lo, hi = IGE_BANDS[bi]
        S[f"IgE_b{bi}_{w}"] = obs(IGE_TOTAL, "[IU]/mL", lo + (5 if bi == 0 else 0), hi, f"Cell_b{bi}_{w}",
                                  remark="Baseline (pre-omalizumab) total IgE.")
        mg, q = XOLAIR_TABLE[bi][wi]
        S[f"Cell_b{bi}_{w}"] = OD(type="Simple", remarks=[f"FDA table: IgE {lo}-{hi}, weight band {w} -> {mg} mg every {q} weeks"],
            conditional_transition=ct((a("asthma_form", "xolair_pfs"), f"Key_xolair_pfs_{mg}_q{q}"),
                                      (None, f"Key_xolair_vial_{mg}_q{q}")))
XOL_DOSES = sorted({c for row in XOLAIR_TABLE for c in row if c})
DOSE_KEYS = OD()
for form in ("xolair_vial", "xolair_pfs"):
    for mg, q in XOL_DOSES:
        DOSE_KEYS[f"{form}_{mg}_q{q}"] = (PRODUCTS[form], mg, q)
for form in ("tezspire_vial", "tezspire_pfs", "tezspire_pen"):
    DOSE_KEYS[f"{form}_210_q4"] = (PRODUCTS[form], 210, 4)
for k, (code, mg, q) in DOSE_KEYS.items():
    S["Key_" + k] = setattr_("asthma_dose_key", k, f"Interval_q{q}")
S["Interval_q2"] = setattr_("asthma_bio_interval", 2, "Standing_Order")
S["Interval_q4"] = setattr_("asthma_bio_interval", 4, "Standing_Order")
S["Standing_Order"] = OD(type="Simple", conditional_transition=ct(*[(a("asthma_dose_key", k), "Order_" + k) for k in DOSE_KEYS]
                                                                  + [(None, "Order_tezspire_vial_210_q4")]))
for k, (code, mg, q) in DOSE_KEYS.items():
    S["Order_" + k] = order(code, biologic_rx(mg, q), "First_Dose", attr="asthma_biologic", remark=
        "Xolair: 75-375 mg SC every 2 or 4 weeks by pretreatment IgE and weight (label Table 1)." if "xolair" in k
        else "Tezspire: 210 mg SC every 4 weeks (label).")
S["First_Dose"] = OD(type="Simple", conditional_transition=ct(
    (a("asthma_clinic_doses_left", 0, ">"), "First_Dose_Given"), (None, "Reset_Week")))
S["First_Dose_Given"] = call("pulmonology/asthma_biologic_dose", "First_Dose_Count")
S["First_Dose_Count"] = OD(type="Counter", attribute="asthma_clinic_doses_left", action="decrement", amount=1,
                           direct_transition="Reset_Week")
S["Reset_Week"] = setattr_("asthma_bio_week", 0, "End_Candidacy_Visit")
S["End_Candidacy_Visit"] = OD(type="EncounterEnd", direct_transition="Next_Interval")

# ---- Phase C: dosing + follow-up loop for 52 weeks
S["Next_Interval"] = OD(type="Simple", conditional_transition=ct(
    (a("asthma_bio_interval", 2), "Wait_2_Weeks"), (None, "Wait_4_Weeks")))
S["Wait_2_Weeks"] = delay(2, 2, "weeks", "Add_2_Weeks")
S["Wait_4_Weeks"] = delay(4, 4, "weeks", "Add_4_Weeks")
S["Add_2_Weeks"] = OD(type="Counter", attribute="asthma_bio_week", action="increment", amount=2, direct_transition="Visit_Needed")
S["Add_4_Weeks"] = OD(type="Counter", attribute="asthma_bio_week", action="increment", amount=4, direct_transition="Visit_Needed")
assess_week = OR(a("asthma_bio_week", 16), a("asthma_bio_week", 52))
S["Visit_Needed"] = OD(type="Simple", remarks=[
    "A clinic visit happens when a clinic dose is due (medical benefit, or the first pharmacy doses) or",
    "at the week-16 and week-52 response checks. Self-injected doses leave no visit, only the active prescription."],
    conditional_transition=ct((OR(a("asthma_clinic_doses_left", 0, ">"), assess_week), "Followup_Visit"),
                              (None, "Poor_Response_Burst_Check")))
specialist_visit("Followup_Visit", "Dose_Due")
S["Dose_Due"] = OD(type="Simple", conditional_transition=ct(
    (a("asthma_clinic_doses_left", 0, ">"), "Clinic_Dose"), (None, "Assessment_Due")))
S["Clinic_Dose"] = call("pulmonology/asthma_biologic_dose", "Clinic_Dose_Count")
S["Clinic_Dose_Count"] = OD(type="Counter", attribute="asthma_clinic_doses_left", action="decrement", amount=1,
                            direct_transition="Assessment_Due")
S["Assessment_Due"] = OD(type="Simple", conditional_transition=ct(
    (AND(assess_week, a("asthma_pa_test_scenario", "poor_response")), "Poor_ACT"),
    (assess_week, "Good_ACT"),
    (None, "End_Followup_Visit")))
control_panel("Good", True, "End_Followup_Visit")
control_panel("Poor", False, "End_Followup_Visit")
S["End_Followup_Visit"] = OD(type="EncounterEnd", direct_transition="Poor_Response_Burst_Check")
S["Poor_Response_Burst_Check"] = OD(type="Simple", remarks=["poor_response: exacerbations continue on the biologic."],
    conditional_transition=ct(
        (AND(a("asthma_pa_test_scenario", "poor_response"), OR(a("asthma_bio_week", 20), a("asthma_bio_week", 40))),
         "OnTx_Visit"),
        (None, "Done_Check")))
burst("OnTx", "urgentcare", ENC_URGENT, "Done_Check")
S["Done_Check"] = OD(type="Simple", conditional_transition=ct(
    (a("asthma_bio_week", 52, ">="), "Terminal"), (None, "Next_Interval")))
S["Terminal"] = OD(type="Terminal", remarks=[
    "Back to asthma.json. The biologic and the ICS/LABA stay active (chronic). No dose records after week 52."])

esc = OD(name="Asthma Biologic Escalation (Xolair / Tezspire)", specialty="PULMONARY DISEASE", remarks=[
    "ASTHMA PRIOR-AUTH ADD-ON (v1). Called once from asthma.json (Maintaining_Asthma -> Escalation_Trigger).",
    "Generates chart evidence only; met / not met is decided by the matcher.",
    "Phase A  step-up visit: ACT, spirometry, stop old ICS (reason ineffective), Advair 500/50 BID (+/- montelukast).",
    "         Then exacerbations over 6-12 months: urgent-care steroid burst, ED steroid burst, +/- 3-day admission.",
    "Phase B  candidacy visit (allergist for Xolair, pulmonologist for Tezspire): weight, ACT, FEV1 % predicted,",
    "         FEV1/FVC, pre/post bronchodilator FEV1, eosinophils, total IgE, prick test + specific IgE (allergic),",
    "         severity-coded diagnosis, payer-based route, standing order, first dose.",
    "Phase C  52 weeks: clinic dose visits (medical benefit) or self-injection (pharmacy benefit, only the",
    "         prescription), response checks at weeks 16 and 52, ICS/LABA continued.",
    "Every visit is opened through pulmonology/asthma_visit_*.json so the clinician has the right specialty.",
    "NEEDS: RA-PA Java edits 1-5 plus ASTHMA-PA EDIT A (specialty codes) and EDIT B (payer_name attribute).",
    "SOURCES: Xolair and Tezspire FDA labels (dose table, self-injection rules); ACT LOINC 82668-5 / 82672-7;",
    "LOINC spirometry codes; NUCC 207K00000X / 207RP1001X; RxNorm codes in each state."], gmf_version=1)
esc["states"] = S
json.dump(esc, open(os.path.join(OUT, "pulmonology", "asthma_biologic_escalation.json"), "w"), indent=2)

# ====================================================================== DOSE SUBMODULE
D = OD()
D["Initial"] = OD(type="Initial", conditional_transition=ct(*[(a("asthma_dose_key", k), "Give_" + k) for k in DOSE_KEYS]
                                                          + [(None, "Terminal")]))
for k, (code, mg, q) in DOSE_KEYS.items():
    D["Give_" + k] = order(code, biologic_rx(mg, q), "Terminal", admin=True)
D["Terminal"] = OD(type="Terminal")
json.dump(OD(name="Asthma Biologic Dose (one clinic administration)", remarks=[
    "Call inside an open visit. Reads asthma_dose_key and records one MedicationAdministration in mg."],
    gmf_version=1, states=D), open(os.path.join(OUT, "pulmonology", "asthma_biologic_dose.json"), "w"), indent=2)

# ====================================================================== VISIT OPENERS
for fname, spec, label in (("asthma_visit_allergist", "ALLERGY/IMMUNOLOGY", "allergist/immunologist"),
                           ("asthma_visit_pulmonologist", "PULMONARY DISEASE", "pulmonologist"),
                           ("asthma_visit_gp", "GENERAL PRACTICE", "general practitioner")):
    V = OD()
    V["Initial"] = OD(type="Initial", direct_transition="Asthma_Specialty_Visit")
    V["Asthma_Specialty_Visit"] = OD(type="Encounter", encounter_class="ambulatory", reason=REASON,
                                     codes=ENC_PROBLEM, direct_transition="Terminal")
    V["Terminal"] = OD(type="Terminal")
    json.dump(OD(name=f"Asthma visit with a {label}", specialty=spec, remarks=[
        f"Opens an ambulatory asthma visit with a {label} and returns with the visit STILL OPEN.",
        "The calling module records the visit content and closes it with EncounterEnd."],
        gmf_version=1, states=V), open(os.path.join(OUT, "pulmonology", fname + ".json"), "w"), indent=2)

# ====================================================================== BASE MODULE EDITS
base = json.load(open(ORIG), object_pairs_hook=OD)
B = base["states"]
B["Atopic"]["distributed_transition"] = dt((1.0, "PA_Era_Dice"), (0.0, "Terminal"))
B["Atopic"]["remarks"] = B["Atopic"]["remarks"] + ["[ASTHMA-PA TEST MODE] 100% develop asthma (stock 45%)."]
B["Not_Atopic"]["distributed_transition"] = dt((1.0, "PA_Era_Dice"), (0.0, "Terminal"))
B["Not_Atopic"]["remarks"] = B["Not_Atopic"]["remarks"] + ["[ASTHMA-PA TEST MODE] 100% develop asthma (stock 2.3%)."]
B["Childhood_Asthma_May_Subside"]["distributed_transition"] = dt(
    (1.0, "Childhood_Asthma_Becomes_Lifelong_Asthma"), (0.0, "Next_Wellness_Encounter"))
B["Childhood_Asthma_May_Subside"]["remarks"] = B["Childhood_Asthma_May_Subside"]["remarks"] + [
    "[ASTHMA-PA TEST MODE] childhood asthma never subsides (stock 83% / 17%)."]
B["PA_Era_Dice"] = OD(type="Simple", remarks=[
    "[ASTHMA-PA] When this patient may escalate to a biologic: early era (Xolair only, from 2004) or",
    "late era (from 2022, Xolair or Tezspire). PLACEHOLDER 50/50 so both drugs get patients."],
    distributed_transition=dt((0.5, "PA_Era_Early"), (0.5, "PA_Era_Late")))
B["PA_Era_Early"] = setattr_("asthma_pa_era", "early", "Asthma_Incidence")
B["PA_Era_Late"] = setattr_("asthma_pa_era", "late", "Asthma_Incidence")
mt = B["Maintaining_Asthma"]["conditional_transition"]
eligible = AND(is_nil("asthma_escalated"),
               OD(condition_type="Age", operator=">=", quantity=12, unit="years"),
               OR(AND(a("asthma_pa_era", "early"), date_ge(2004)), AND(a("asthma_pa_era", "late"), date_ge(2022))))
B["Maintaining_Asthma"]["conditional_transition"] = [OD(condition=eligible, transition="Escalation_Trigger")] + mt
B["Escalation_Trigger"] = OD(type="Simple", remarks=[
    "[ASTHMA-PA] Every 6 months an eligible patient (12+, era reached, not yet escalated) has a 20% chance",
    "(PLACEHOLDER) of becoming severe/uncontrolled and starting the biologic pathway."],
    distributed_transition=dt((0.2, "Asthma_Biologic_Escalation"), (0.8, "Potential_Asthma_Attack")))
B["Asthma_Biologic_Escalation"] = call("pulmonology/asthma_biologic_escalation", "Maintaining_Asthma",
                                       "[ASTHMA-PA] Step-up, exacerbations, biologic and one year of follow-up.")
base["remarks"] = base["remarks"] + [
    "--- ASTHMA-PA (2026-12) ---",
    "TEST MODE: every patient gets asthma, childhood asthma never subsides.",
    "Escalation_Trigger calls pulmonology/asthma_biologic_escalation.json once per patient (age 12+)."]
json.dump(base, open(os.path.join(OUT, "asthma.json"), "w"), indent=2)
print("escalation states:", len(S), "dose keys:", len(DOSE_KEYS), "base states:", len(B))
