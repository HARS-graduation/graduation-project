# F6.2 - fight model behaviour results

Generated 2026-12-08T08:06:26+00:00 from `qa/fight-detection/model-behavior/scenarios.json`.

> Status: **dependency-blocked**. The F2.4 fight classifier is not in this
> repository yet. The scores below are illustrative replays used to prove the
> harness and the F1.1 alert rules. They are not model acceptance evidence.

## Rule under test

- window: 0.5 s
- a fight needs 3 consecutive windows above the threshold
- 10 s cooldown per camera
- an event counts as a hit when it starts inside the fight window ± 1 s

## Threshold sweep

| Threshold | Precision | Recall | F1 | Detected | Misses | False alarms |
| --- | --- | --- | --- | --- | --- | --- |
| 0.40 | 0.12 | 0.25 | 0.17 | 1/4 | 3 | 7 |
| 0.45 | 0.43 | 0.75 | 0.55 | 3/4 | 1 | 4 |
| 0.50 | 0.43 | 0.75 | 0.55 | 3/4 | 1 | 4 |
| 0.55 | 0.50 | 0.75 | 0.60 | 3/4 | 1 | 3 |
| 0.60 | 0.50 | 0.50 | 0.50 | 2/4 | 2 | 2 |
| 0.65 | 0.67 | 0.50 | 0.57 | 2/4 | 2 | 1 |
| 0.70 | 0.67 | 0.50 | 0.57 | 2/4 | 2 | 1 |
| 0.75 | 1.00 | 0.25 | 0.40 | 1/4 | 3 | 0 |
| 0.80 | 1.00 | 0.25 | 0.40 | 1/4 | 3 | 0 |
| 0.85 | 1.00 | 0.00 | 0.00 | 0/4 | 4 | 0 |
| 0.90 | 1.00 | 0.00 | 0.00 | 0/4 | 4 | 0 |

## Per scenario at the standard threshold (0.65)

| Scenario | Kind | Expected | Detected | False alarms | Misses | Peak score |
| --- | --- | --- | --- | --- | --- | --- |
| Clear two-person fight | fight | 1 | 1 | 0 | 0 | 0.91 |
| Two persons hugging (false-alarm trap) | no-fight | 0 | 0 | 0 | 0 | 0.70 |
| Basketball rebound (false-alarm trap) | no-fight | 0 | 0 | 1 | 0 | 0.74 |
| Crowd crossing (false-alarm trap) | no-fight | 0 | 0 | 0 | 0 | 0.58 |
| Short scuffle missed by the model | fight | 1 | 0 | 0 | 1 | 0.60 |
| Camera shake spike | no-fight | 0 | 0 | 0 | 0 | 0.80 |
| Single person moving fast | no-fight | 0 | 0 | 0 | 0 | 0.62 |
| Two fights inside the cooldown | fight | 2 | 1 | 0 | 1 | 0.80 |

## Interpreted limitations

- `Two persons hugging` and `Basketball rebound` are deliberate false-alarm
  traps. A motion/pose baseline will alarm on close contact and sustained
  sports movement; the UI must make dismissal fast and the threshold visible.
- `Short scuffle` models a fight shorter than the 1.5 s persistence window.
  This is reported as a miss by design, so the persistence rule stays honest.
- `Two fights inside the cooldown` is expected to collapse into one event.
  The second fight is suppressed by the 10 s cooldown and must be reviewed
  with F1.1 before acceptance.
- `Camera shake` is a single-window spike and should not raise an event once
  three consecutive windows are required.

## What is still required for acceptance

1. F2.4 provides a trained classifier and its per-window scores.
2. Replace the illustrative series with real clips and model output.
3. Re-run this harness unchanged and archive the JSON plus clip hashes.
