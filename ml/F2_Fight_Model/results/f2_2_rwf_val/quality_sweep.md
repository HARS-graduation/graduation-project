
Quality bottleneck comparison (same clips; AUC of each feature, 0.5 = no information).
Pick the side with every value closest to 0.5 in BOTH columns; set it as quality_short_side.

| quality side | stage | sharpness | brightness | contrast | black_border | worst gap |
|---|---|---|---|---|---|---|
| 240 | model_eval | 0.454 | 0.488 | 0.577 | 0.5 | 0.077 |
| 240 | model_train | 0.43 | 0.488 | 0.533 | 0.5 | 0.07 |
| 200 | model_eval | 0.451 | 0.488 | 0.576 | 0.5 | 0.076 |
| 200 | model_train | 0.426 | 0.488 | 0.532 | 0.5 | 0.074 |
| 180 | model_eval | 0.368 | 0.489 | 0.582 | 0.5 | 0.132 |
| 180 | model_train | 0.389 | 0.488 | 0.541 | 0.5 | 0.111 |
| 160 | model_eval | 0.441 | 0.489 | 0.577 | 0.5 | 0.077 |
| 160 | model_train | 0.427 | 0.488 | 0.536 | 0.5 | 0.073 |
