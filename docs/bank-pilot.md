# T11 · Physics question bank pilot

**Status — planning only, pending teacher review.** No item on this page is approved for release. The three draft problems below are original proposals for authoring and review. They have no production IDs. Keep this document and its answer keys out of student retrieval and live seed data.

## Evidence and selection rules

The local source is `ch23_heating_effect_of_an_electric_current.html`. Cross-checks use the sibling extract project's `out/corpus.sqlite` tables `question`, `example` and `visual`, plus [the current seed mapping](../app/seed.py). In the tables below, `x2` means the example ID suffix from the extract. Q01 means the printed source question number. IDs such as `heat:1` are question ID suffixes. Cross-chapter candidates need their own review.

An independent check must test the same target through a fresh problem. Record the source version, target skills, related stems, prior exposure, hints and whether a worked solution was visible. Compare the student's history across chapters, examples, review, practice and previous tests. Exclude the exact question, shared data and answer-preserving rewordings. Mark unknown exposure as unverified. After a hint or answer reveal, use the attempt as assisted practice and reserve a different item for the independent check.

| Target | Diagnostic or prerequisite | Teaching and practice | Reserved check | Gap |
|---|---|---|---|---|
| Heat transfer · derive power and energy from electrical measurements | ch23 Q02 `heat:2` checks the resistance definition only. ch22 Q02 repeats this prompt. | Example x2, then Q01 `heat:1` for resistance, power and energy | Draft A below. Unseen ch21 `power:4A` or ch19 `current:1` can check energy transfer separately. | Draft A omits resistance. Require separate resistance evidence before claiming the whole skill. |
| Home circuits · parallel branch current and open circuits | Unseen ch21 `parallel:6A` tests shared voltage and power. | Example x12, then Q11 `home:11`. Q12 `home:12` covers wiring knowledge separately. | Draft B below | ch21 does not test branch loss. Q12 needs separate scoring for device functions, wire colours and switch placement. |
| Energy cost · time, kWh and tariff | Q19 `energy:19` checks kWh to J. | Example x25, then Q20 `energy:20` for consumption and cost | Draft C below | Q19, ch21 `power:4B` and the first step of Q21 `water:21` reuse 4.3 kWh. Treat them as one exposure family for this conversion. |

The three checks below target immediate transfer only. No complete, unseen, teacher-approved pretest and delayed-test sets have been established. Reserve separate 24-hour and 7-day forms before using the pilot for retention claims.

## Draft A · Two power settings

**Student prompt** — A heater runs at a constant 24 V. It draws 2.0 A for 90 s, then 1.0 A for 2.5 minutes. Assume all electrical energy becomes heat. Determine the power at each setting and the total heat produced. Show how the two periods contribute.

**Key and suggested marks (5)**

- 1 mark for using P = VI to obtain 48 W and 24 W.
- 1 mark for converting the second interval to 150 s.
- 1 mark for 48 × 90 = 4,320 J.
- 1 mark for 24 × 150 = 3,600 J.
- 1 mark for adding the intervals to obtain 7,920 J or 7.92 kJ.

**Independence check** — Q01 uses a single operating point. This item requires combining two time intervals. If the student multiplies the initial power by the entire duration, ask which quantity changed between intervals after scoring the independent attempt.

## Draft B · Infer a failed branch

**Student prompt** — Three independent parallel branches across an ideal 12 V source contain lamps rated 6 W, 12 W and 18 W at 12 V. The supply current falls from 3.0 A to 1.5 A when exactly one branch opens. Identify the failed lamp and explain whether the current through either remaining lamp changes. Assume constant resistance.

**Key and suggested marks (5)**

- 1 mark for recognising 12 V across each connected branch.
- 1 mark for finding the lost current, 3.0 − 1.5 = 1.5 A.
- 1 mark for using P = VI to obtain 12 × 1.5 = 18 W.
- 1 mark for correctly identifying the 18 W branch and checking the remaining branch currents, 0.50 A and 1.0 A, sum to 1.5 A.
- 1 mark for explaining that each remaining current is unchanged because its voltage and resistance stay fixed.

Accept a solution that computes all three branch currents first. **Independence check** — Q11 predicts total current after one identical lamp fails. This item asks the student to infer which unequal branch opened from a measured change.

## Draft C · Recover operating time from a bill

**Student prompt** — A 1.5 kW appliance runs for the same number of minutes each day for eight days. Its total energy charge is €1.80 at €0.30 per kWh. Ignore all other charges. Calculate the total energy used, the daily running time in minutes and the new total cost if the tariff rises to €0.35 per kWh while usage stays fixed.

**Key and suggested marks (5)**

- 1 mark for €1.80 ÷ (€0.30/kWh) = 6 kWh.
- 1 mark for 6 kWh ÷ 1.5 kW = 4 h total.
- 1 mark for 4 h ÷ 8 = 0.5 h per day.
- 1 mark for 30 minutes per day.
- 1 mark for 6 × €0.35 = €2.10.

**Independence check** — Q20 starts from usage and asks for cost. This item reverses that relationship and asks for a tariff comparison. A student who has seen this bill or an equivalent worked solution needs a fresh form.

## Review gate and second-chapter import

Each draft remains **pending teacher review** for physics accuracy, prompt clarity, equivalence of units and methods, follow-through marks, level, overlap and scoring completeness. Accept prose and valid formulas alongside numbers. Do not infer unshown working or automatically award explanation marks from numeric agreement. An unsupported part goes to review. Record per-part results and preserve the original answer. Suggested marks are local proposals only.

Before releasing ch23, isolate Q05 (circuit drawing), Q06 (two resistances plus graph explanation), Q13 (fault current plus bonding function) and Q21 (mass plus two reasons). Q16 requires two mechanisms and an advantage. Treat intermediate fields added by the app as scaffolding unless the source or reviewed rubric requires them.

| Import check | Evidence from local extract and source | Expected handling |
|---|---|---|
| ch22 Resistance · first trial | 20 questions, 11 examples, 22 visual records. Q07–14 have question-owned visuals. Q06 and Q14 flatten tables into strings. Printed Q23–24 follow Q18. | Preserve printed IDs and diagram ownership. Reconstruct rows and units before publishing. Route Q05, Q06, Q08, Q10, Q13, Q14 and Q15 to review for explanation or derivation despite numeric classification. |
| ch24 Semiconductors · template regression | 18 questions, 25 visual records, zero extracted examples. Source has 11 `article.card.worked-example` elements and 11 `worked-answer` elements. ch22 and ch23 use `card worked`. | Flag the missing 11 examples and verify pairing before release. Inspect `experiment:1` for curve description and modelling, and `switch:1` for a reference to a diagram above the question. |

A successful dry run reports unresolved records explicitly and leaves existing learning history intact. An extract flag such as `gradeable=1` is insufficient evidence for automatic publication.
