# F2.4 result: r2plus1d_18

Best epoch 1 of 6; final eval with 3 crop(s).

| | value |
|---|---|
| val ROC-AUC | **0.949** |
| at 0.5: precision / recall / FPR | 0.856 / 0.895 / 0.150 |
| threshold for recall >= 0.80 | **0.70** |
| at that threshold: precision / recall / FPR | 0.906 / 0.815 / 0.085 |

AUC inside source-resolution groups (a resolution shortcut would drop to ~0.5 here):

| source height | clips | fight | AUC |
|---|---|---|---|
| 241-480 | 99 | 70 | 0.922 |
| <=240 | 137 | 18 | 0.959 |
| >480 | 164 | 112 | 0.894 |

Validation numbers only: the threshold is chosen on the same clips (no test set yet).
