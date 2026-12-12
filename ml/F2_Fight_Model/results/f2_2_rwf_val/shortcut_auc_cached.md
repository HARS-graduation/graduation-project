Clips: 400 (200 fight, 200 non-fight), preset `default`.
AUC 0.5 = the feature says nothing about the label; gap = |AUC - 0.5| (0 to 0.5).
roi_area_fraction (ROI cache only): share of the original frame inside the crop.

| feature | source AUC | model_eval AUC | model_train AUC |
|---|---|---|---|
| height | 0.51 | 0.5 | 0.5 |
| width | 0.453 | 0.5 | 0.5 |
| black_border | 0.542 | 0.5 | 0.5 |
| sharpness | 0.485 | 0.45 | 0.434 |
| brightness | 0.568 | 0.487 | 0.503 |
| contrast | 0.506 | 0.577 | 0.525 |
