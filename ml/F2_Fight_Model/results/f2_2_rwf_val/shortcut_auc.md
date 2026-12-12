RWF-2000 val, 400 clips (200 fight, 200 non-fight), preset `default`, run on Colab 2026-12-12.

| feature | source AUC | model_eval AUC | model_train AUC |
|---|---|---|---|
| height | 0.749 | 0.5 | 0.5 |
| width | 0.733 | 0.5 | 0.5 |
| black_border | 0.289 | 0.5 | 0.5 |
| sharpness | 0.228 | 0.454 | 0.437 |
| brightness | 0.689 | 0.488 | 0.503 |
| contrast | 0.405 | 0.577 | 0.524 |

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
