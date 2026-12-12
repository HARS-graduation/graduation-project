| approach   | model   |   cv_auc |   val_auc |   val_auc_lo |   val_auc_hi |   val_ap |   val_f1_at_0p5 |   val_recall_at_trainFPR10 |   val_fpr_at_trainFPR10 |   hard_neg_fa_rate |   hard_neg_n |   n_features |   ms_per_clip |   val_auc_stress |
|:-----------|:--------|---------:|----------:|-------------:|-------------:|---------:|----------------:|---------------------------:|------------------------:|-------------------:|-------------:|-------------:|--------------:|-----------------:|
| meta       | logreg  |    0.666 |     0.771 |        0.706 |        0.839 |    0.723 |           0.703 |                      0.225 |                   0.07  |              0.095 |           21 |            8 |        940.72 |          nan     |
| meta       | hgb     |    0.737 |     0.78  |        0.724 |        0.831 |    0.723 |           0.75  |                      0.225 |                   0.075 |              0.238 |           21 |            8 |        940.72 |          nan     |
| motion     | logreg  |    0.805 |     0.82  |        0.743 |        0.882 |    0.816 |           0.762 |                      0.615 |                   0.145 |              0.286 |           21 |           30 |        940.72 |            0.821 |
| motion     | hgb     |    0.815 |     0.855 |        0.796 |        0.903 |    0.857 |           0.791 |                      0.6   |                   0.105 |              0.238 |           21 |           30 |        940.72 |            0.858 |

| approach   | model   | part      | height   |   n |   n_fight |   n_non |   auc |
|:-----------|:--------|:----------|:---------|----:|----------:|--------:|------:|
| meta       | logreg  | train_oof | <=240    | 635 |       164 |     471 | 0.643 |
| meta       | logreg  | train_oof | 241-480  | 403 |       287 |     116 | 0.497 |
| meta       | logreg  | train_oof | >480     | 538 |       325 |     213 | 0.401 |
| meta       | logreg  | val       | <=240    | 137 |        18 |     119 | 0.732 |
| meta       | logreg  | val       | 241-480  |  99 |        70 |      29 | 0.474 |
| meta       | logreg  | val       | >480     | 164 |       112 |      52 | 0.591 |
| meta       | hgb     | train_oof | <=240    | 635 |       164 |     471 | 0.758 |
| meta       | hgb     | train_oof | 241-480  | 403 |       287 |     116 | 0.519 |
| meta       | hgb     | train_oof | >480     | 538 |       325 |     213 | 0.587 |
| meta       | hgb     | val       | <=240    | 137 |        18 |     119 | 0.896 |
| meta       | hgb     | val       | 241-480  |  99 |        70 |      29 | 0.605 |
| meta       | hgb     | val       | >480     | 164 |       112 |      52 | 0.466 |
| motion     | logreg  | train_oof | <=240    | 635 |       164 |     471 | 0.83  |
| motion     | logreg  | train_oof | 241-480  | 403 |       287 |     116 | 0.757 |
| motion     | logreg  | train_oof | >480     | 538 |       325 |     213 | 0.76  |
| motion     | logreg  | val       | <=240    | 137 |        18 |     119 | 0.821 |
| motion     | logreg  | val       | 241-480  |  99 |        70 |      29 | 0.833 |
| motion     | logreg  | val       | >480     | 164 |       112 |      52 | 0.647 |
| motion     | hgb     | train_oof | <=240    | 635 |       164 |     471 | 0.837 |
| motion     | hgb     | train_oof | 241-480  | 403 |       287 |     116 | 0.731 |
| motion     | hgb     | train_oof | >480     | 538 |       325 |     213 | 0.779 |
| motion     | hgb     | val       | <=240    | 137 |        18 |     119 | 0.85  |
| motion     | hgb     | val       | 241-480  |  99 |        70 |      29 | 0.809 |
| motion     | hgb     | val       | >480     | 164 |       112 |      52 | 0.737 |
