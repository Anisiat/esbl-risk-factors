# To do (from the 2026-11-27 SDE run)

No real results in this file (it goes to GitHub). The numbers behind each item are in
`outputs/sde_results/2026-11-27/` (local, git-ignored).

## 0. Finish syncing the SDE copy

- [x] Typing sheet §13, `config.yaml` line 41: `\btoes\b` -> `\btoe\b`; add `\bstoma\b` and
      `\bumbilical\b`. Last three site lines in the order sputum, drain, wound.
- [ ] Re-run the Python steps (`python scripts/run_all.py`). Pipeline SQL is unchanged since d37e486,
      so no SQL re-run is needed. `AT_PARAMS` git_hash only feeds the QA export: update it the next
      time the SQL is run.
- [ ] `check_surgery_ids` guard (branch `clinical/event-id-guard`, not merged) is not in the typing
      sheet (its §8 is the separate zero-event guard). Merge it and add it to the sheet, or leave it
      for the next bundle.

## 1. Site `other` may contain screening swabs (priority)

`other` has a much higher ESBL proportion than any other site and a large adjusted OR. Remaining
names include `recs`, `groin`, `perineum` and unspecified `swab`. Carriage screens are often grown
on ESBL-selective agar, so a positive screen is ESBL almost by design: selection bias, and a screen
is not an infection.

- [ ] In the SDE, from the project folder (codes and ESBL status for every `other` sample):
  ```bash
  python -c "import pandas as pd; d=pd.read_csv('data/interim/eligible_samples.csv',dtype=str); o=d[d.site_grouped=='other']; print(pd.crosstab(o.site.fillna('-'),o.culture_code.fillna('-')).to_string())"
  ```
  The ESBL column name in `eligible_samples.csv` still needs checking before adding it to the table.
- [ ] Decide (study definition change): add screening culture codes to `screening.culture_codes`
      and screening sites (e.g. recs, groin, perineum) to the screening site list, so they drop out
      at the flowchart step "non-screening samples".
- [x] Sensitivity analysis: model without `other`-site episodes (Table S5, decision 39).
- [ ] Footnote listing what `other` contains (names only, no counts < 5).

## 2. Prophylaxis capture

"No prophylaxis" is very common for elective surgery, and every prophylaxis group looks
"protective" against cefuroxime. Probably doses given in theatre are not recorded.

What the data dictionary says: `icare_pharmacy_administration_anon` is Cerner Orders (ward
administration records) and **excludes time in ICU**. No theatre or anaesthetic drug table is
listed (v1.3.1). So theatre doses are probably not in iCARE Anon.

- [ ] Ask the iCARE / SDE team: are anaesthetic-record (theatre) drug administrations available
      anywhere, and is ICU prescribing (a separate system) available?
- [x] SDE checks (aggregate only), run 2026-11-30 (results kept locally, outside git):
  - % "no recorded prophylaxis" by specialty and by year (capture problems show as whole
    specialties or years near 0% or 100%);
  - timing of the first IV antibacterial relative to surgery start, -24 h to +24 h, all surgeries
    (real prophylaxis gives a spike just before incision);
  - among "no prophylaxis" surgeries, % with any IV antibacterial later in the spell;
  - cardiothoracic separately (post-op ICU, so doses can be missing).
- [x] Relabel the group "No recorded prophylaxis" (label only).
- [x] Decide how to use it: recording jumps from 2019, so prophylaxis is out of the full-cohort
      models and estimated on surgeries from 2019-01-01 (Table S4; analysis plan decision 38).
- [ ] SDE: % no recorded prophylaxis by quarter, 2018-2019, to confirm the cut-off date
      (table 6 of `python scripts/check_prophylaxis_capture.py`).

## 3. Ethnicity missingness

Complete-case models lose about a fifth of episodes, mostly through ethnicity. Missingness is
similar in ESBL and non-ESBL episodes (a good sign).

- [x] Sensitivity analysis: ethnicity "missing" as its own category (Table S5, decision 39).
      Multiple imputation not chosen (statsmodels has no multinomial imputation for ethnicity).

## 4. Interpretation notes for the discussion

- [ ] Prior antibiotics: the OR flips below 1 after adjustment (shared with prior ESBL and prior
      admission). Capture is secondary care only: state as a limitation, do not read as protective.
- [ ] Tissue/biopsy: few episodes, wide CI.

## 5. Small fixes

- [x] `level_labels`: add `genital: Genital` (shows in lower case in Table 1 and Table 2).
- [ ] Sex: fewer than 5 missing forces secondary suppression of the whole Male row. Report
      "Female, n (%)" only, or another layout that needs no suppression.
- [ ] Flowchart footnote: counts rounded to the nearest 5 (so they differ slightly from Table 1).

## 6. Compare with the manuscript

- [ ] Put the manuscript's Table 1 / Table 2 next to this run (locally, outside git).
- [ ] Expected differences to explain: outcome rule (S to any 3GC, cefalexin S = non-ESBL) lowers
      ESBL prevalence and changes the urine OR; 30-day post-surgery sample window; `other` sites
      and specialties kept; new site groups.

## Older open items (still open)

- [ ] Cefalexin rule: primary or sensitivity (suggest reporting both); strict-outcome sensitivity
      not yet built.
- [ ] Confirm the urine cascade rule with the microbiology lab.
- [ ] Length of stay / in-hospital death per spell (decided, not built).
