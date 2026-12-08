# Fight Detection — Ahmed's Tasks

| Task | What | Status | File |
|---|---|---|---|
| F1.1 | Fight definition, labels, alert rules (with Mahmoud) | Done, approved by Mahmoud | `F1.1_Fight_Definition_Labels_and_Alert_Rules.md` |
| F1.2 | Dataset selection and inspection | Done for RWF-2000 (1,603 of 2,000 clips); review columns not filled | `F1.2_Fight_Dataset_Selection_and_Inspection.md` |
| F1.3 | Data preparation (clips, labels, split by video) | Done: train 1,281 / val 322 clips, split by original video, `validate` OK (files in `data/`) | `F1.3_Data_Preparation.md`, `tools/fight_data.py` |
| F6.1 | Test plan | Draft ready; to be issued after the team finishes its parts | `later/F6.1_Fight_Detection_Test_Plan.md` |
| F6.2 | Model behavior testing (with Mohamed Ezzat) | Template only; blocked by F2.4 | `later/F6.2_Model_Behavior_Testing_Template.md` |
| F1.7 | Final evaluation report | Outline only; blocked by F6.4 | `later/F1.7_Final_Report_Template.md` |

## How to re-run (only needed for the full dataset or another machine)
1. Upload `tools/fight_data.py` to Google Drive (`fight_data/tools/`). The notebook downloads RWF-2000 itself from Zenodo (CC BY 4.0, 9.4 GB; it needs about 25 GB of free Colab disk).
2. Submit the NTU CCTV-Fights request (needs a supervising faculty member).
3. Open `tools/Fight_Data_Colab.ipynb`, run it top to bottom, fill the review sheet, download the outputs zip.
4. Paste `inspection_results.md` into F1.2 section 5 and commit the CSVs.

## Open items
1. Optional: finish the RWF-2000 extraction (397 clips missing) by re-running the notebook; numbers and split change.
2. Submit the NTU CCTV-Fights request now (needs a supervising faculty member). If no approval arrives in the time the team sets, use the UCF-Crime fallback described in F1.2.
3. Do we have real CCTV clips we may use? (F1.1 question 1, still unanswered.)
4. Fill the review columns in the 100-clip sheets (hard negatives, people, night) if the team wants those rows.
5. CCTV-Fights annotation file → `intervals` CSV: written after access is granted.

## Tools
`tools/fight_data.py` — `manifest`, `inspect`, `grid`, `report`, `cut`, `split`, `validate`. `tools/Fight_Data_Colab.ipynb` runs them in Colab. Needs `numpy`, `pandas`, `opencv-python`; `cut --write` also needs `ffmpeg`.
