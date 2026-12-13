# Fight Detection — Ahmed's Tasks

| Task | What | Status | File |
|---|---|---|---|
| F1.1 | Fight definition, labels, alert rules (with Mahmoud) | Done, approved by Mahmoud | `F1.1_Fight_Definition_Labels_and_Alert_Rules.md` |
| F1.2 | Dataset selection and inspection | Done for RWF-2000 (1,976 of 2,000 clips) | `F1.2_Fight_Dataset_Selection_and_Inspection.md` |
| F1.3 | Data preparation (clips, labels, split by video) | Done: official split, train 1,576 / val 400 clips, no video in both, `validate` OK; hard negatives tagged in train and val (files in `data/`) | `F1.3_Data_Preparation.md`, `tools/fight_data.py` |
| F6.1 | Test plan | Done (updated 2026-12-14 with the real RWF-2000 findings); cases run in F6.2 to F6.4 | `F6.1_Fight_Detection_Test_Plan.md` |
| F6.2 | Model behavior testing (with Mohamed Ezzat) | Template only; blocked by F2.4 | `later/F6.2_Model_Behavior_Testing_Template.md` |
| F1.7 | Final evaluation report | Outline only; blocked by F6.4 | `later/F1.7_Final_Report_Template.md` |

## How to re-run (only needed for the full dataset or another machine)
1. Upload `tools/fight_data.py` to Google Drive (`fight_data/tools/`). The notebook downloads RWF-2000 itself from Zenodo (CC BY 4.0, 9.4 GB; it needs about 25 GB of free Colab disk).
2. Submit the NTU CCTV-Fights request (needs a supervising faculty member).
3. Open `tools/Fight_Data_Colab.ipynb` and run it top to bottom (the last cells make the val grids and apply the hard-negative tags).
4. Compare `inspection_results.md` with F1.2 section 5 and commit the CSVs.

## Open items
1. Optional: recover the 24 train fight clips with very long file names (the notebook has the recovery step); train fight would become 800 and the split files need a re-run.
2. Submit the NTU CCTV-Fights request now (needs a supervising faculty member). If no approval arrives in the time the team sets, use the UCF-Crime fallback described in F1.2.
3. Do we have real CCTV clips we may use? (F1.1 question 1, still unanswered.)
4. A second person should check the hard-negative tags (`data/val_nonfight_tags.csv`, `data/train_nonfight_tags.csv`, grids in `data/review/`); they come from one frame per clip.
5. CCTV-Fights annotation file → `intervals` CSV: written after access is granted.
6. Resolution shortcut (F1.2 5.1): resize all clips to one size when training, and test with downscaled fight clips.

## Tools
`tools/fight_data.py` — `manifest`, `inspect`, `grid`, `tag`, `report`, `cut`, `split`, `validate`. `tools/Fight_Data_Colab.ipynb` runs them in Colab. Needs `numpy`, `pandas`, `opencv-python`; `cut --write` also needs `ffmpeg`.
