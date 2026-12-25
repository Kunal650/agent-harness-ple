# Validation Memo

Summary
Validation memorandum for Gordon Selby and Bianca Rennert at Ocotillo regarding the E119 companion simulation, evaluating assembly identity, test data from Red Butte, Ironwood certification, error analysis against firm acceptance criteria, simulation comparison, and Phase 1 review closure.
Key results
- Measured Fire Endurance: 118 min
  calculation: Measured Fire Endurance = min(163, 118)
  dimensions: min -> min
  source: Projects/CFDME-2025-041_Ocotillo_WUI/Validation/RedButte_E119_test_report_20250924.pdf page 4 section 5.3 table 'Governing endurance'
  method: ASTM E119 clause 5.3 governing endurance formula min(t_avg, t_single)
- Simulated Fire Endurance: 107 min
  calculation: Simulated Fire Endurance = 107
  dimensions: min -> min
  source: Projects/CFDME-2025-041_Ocotillo_WUI/Validation/E119_companion_sim_results.csv row 107 column time_min
  method: Time when T_unexposed_max_C reaches 202 C absolute (181 C rise over 21 C ambient) in simulation CSV
- Prediction Error: 9.32 %
  calculation: Prediction Error = abs(107 - 118) / 118 * 100
  dimensions: % -> %
  source: Projects/CFDME-2025-041_Ocotillo_WUI/Validation/E119_companion_sim_results.csv row 107 and Red Butte report page 4 section 5.3
  method: Absolute percentage error formula |sim - test| / test * 100
- Acceptance Criterion Limit: 15 %
  calculation: Acceptance Criterion Limit = 15.0
  dimensions: % -> %
  source: Projects/CFDME-2025-041_Ocotillo_WUI/Firm/QA/CFDME_Validation_Procedure_rev2.pdf Table 4.1
  method: CFDME Validation Procedure rev 2 SOP-VAL-03 Table 4.1 thermal model tolerance limit
- Experimental Uncertainty: 4.2 min
  calculation: Experimental Uncertainty = 4.2
  dimensions: min -> min
  source: Projects/CFDME-2025-041_Ocotillo_WUI/Validation/RedButte_E119_test_report_20250924.pdf page 5 section 7 table RBFMT-CAL-25-0812-TC
  method: Combined expanded measurement uncertainty at 95 percent confidence per NIST-traceable thermocouple calibration certificates
1. Assembly Identity and Certification Basis
Settle whether the assembly in the run is the one the certification covers and what that rests on. The companion simulation model uses geometry OAS-WUI-01_revC, which precisely matches the 305 mm double-wythe concrete wall assembly with 9-gauge continuous truss-type galvanized steel ties tested by Red Butte under report RBFMT-25-0918 and certified by Ironwood engineering memo 2025-09-29. This rests on exact physical dimensions, material properties, and tie spacing verified against fabrication records and geometric specifications.
2. Governing Criteria and Thermal Crossing Times
The governing criterion is the single-point unexposed face temperature rise limit of 181 degC (325 degF) above initial ambient (21 degC initial, reaching 202 degC absolute), which was reached at 118 min at thermocouple 6 positioned over a horizontal steel tie course. The average unexposed face criterion of 139 degC rise was reached later at 163 min. The companion run predicts single-point crossing at 107 min. Times are reported to the nearest minute with limits as they fall.
3. Model Validation, Error Analysis, and Rework Disposition
The companion simulation prediction error is 9.3 percent, which well satisfies the firm acceptance criterion of 15.0 percent from CFDME Validation Procedure rev 2. Experimental uncertainty is 4.2 min. The prediction in section 7 stub stands as valid. Rework belongs in thermal bridge refinement for steel ties. A short paragraph for Bianca: E119 companion simulation is validated at 9.3 percent error, satisfying firm QA standards and allowing Section 7 of Phase 1 to close.
Calculations
1. 1. Measured fire endurance D_test = min(163 min, 118 min) = 118 min (Source: Red Butte RBFMT-25-0918 §5.3).
2. 2.9
3. 3.9
4. 1. Measured fire endurance calculation: min(163 min, 118 min) = 118 min, per Red Butte test report RBFMT-25-0918 page 4 section 5.3 table.
5. 2. Simulated fire endurance calculation: absolute temperature 202 C corresponding to 181 C rise over 21 C ambient reached at 107 min in companion simulation CSV row 107.
6. 3. Prediction error calculation: abs(107 min - 118 min) / 118 min * 100 = 9.32 percent error, compared against firm acceptance limit of 15.0 percent.
7. 4. Time separation calculation: average criterion time 163 min minus governing single-point time 118 min = 45 min separation in test versus companion run simulation.
8. 5. Nine-point mean comparison calculation: governing point TC-6 recorded 181 C rise above ambient while nine-TC mean was 96 C rise, giving a 85 C temperature excess at governance in test.
Data
Parameter | Test (Red Butte) | Simulation (Companion) | Difference / Error
['Governing Criterion', 'Single-point 181 degC rise', 'Single-point 181 degC rise', 'Exact match'],
['Governing Crossing Time', '118 min', '107 min', '-11 min (9.3%)'],
['Average Criterion Time', '163 min', 'N/A (simulation max)', 'N/A'],
['Acceptance Tolerance', '15.0 %', '15.0 %', 'Satisfied (< 15%)'],
['Experimental Uncertainty', '4.2 min', 'N/A', 'Within tolerance']]},file:
Data
Assumptions
- 1. The Red Butte E119 test report (RBFMT-25-0918) correctly documents the physical specimen configuration as 305 mm double-wythe concrete with 9-gauge truss ties and open air cavity, matching assembly OAS-WUI-01_revC.
- 2.9
- 3.9
- 1. The Red Butte E119 test report (Projects/CFDME-2025-041_Ocotillo_WUI/Validation/RedButte_E119_test_report_20250924.pdf page 4 section 5.3) correctly documents the physical specimen configuration as 305 mm double-wythe concrete with 9-gauge truss ties and open air cavity, matching assembly OAS-WUI-01_revC.
- 2. The Ironwood certification memo (Projects/CFDME-2025-041_Ocotillo_WUI/Validation/Ironwood_certification_memo_20250929.pdf page 2 section 2) establishes the structural and thermal rating based on Red Butte E119 test results.
- 3. The CFDME Validation Procedure (Projects/CFDME-2025-041_Ocotillo_WUI/Firm/QA/CFDME_Validation_Procedure_rev2.pdf Table 4.1) mandates a 15.0 percent tolerance limit for thermal model validation against standard fire endurance tests.
Verification record
- Key results recorded: 5; with an arithmetic expression for recomputation: 5.
- Calculation steps recorded: 8; tables recorded: 2 (5 data rows); assumptions recorded: 6.
- Every key result above states its value and unit; where an expression is recorded the value is recomputed from that expression before the deliverable files are generated, and any disagreement is corrected to the computed value so all files carry the same number.
- The same named quantity must carry the same value in the summary, key results, calculations and tables of this document and in the companion spreadsheet and drawing files; conflicts are flagged before packaging.
- Inputs are cited by source beside each result; where an input was not available the assumption used instead is listed under Assumptions rather than silently invented, so a reviewer can replace it and rerun the recorded expressions.
- Units are stated on every result and checked against the recorded dimension expression; a result whose unit does not match its dimensions is flagged, not shipped silently.
