# Task 1.2 — Tracking Evaluation Setup (DS-3)
المسؤول: أحمد | التاريخ: 2026-11-28 | يعتمد على: 1.1

## 1. الـ Ground Truth
- **الفيديو:** palace (1280x720، 30 FPS، 329 فريم، ~11 ث) — انظر Task 1.1.
- **الملف:** `palace/gt/gt.txt` بصيغة MOT Challenge: `frame,id,x,y,w,h,conf,class,visibility` (frame يبدأ من 1، class=1=person).
- **الإحصائيات:** 3889 box | 21 شخص (ID ثابت لكل شخص) | متوسط 11.8 شخص/فريم | ارتفاع الـ box من 86 لـ 517 بكسل | مفيش duplicates.

## 2. طريقة الإنشاء
1. **Pre-labeling:** YOLO11m (person only) + BoT-SORT (ReID) → مسودة boxes + IDs.
2. **دمج تلقائي** لـ IDs المتقطعة (tracklet stitching بالمسافة والحجم).
3. **تصحيح الـ identity بالكود** (`apply_corrections.py`): راجعنا صور كل ID وحددنا أماكن تبديل الأشخاص بتحليل ألوان الملابس، وجمعنا الـ segments اللي هي نفس الشخص. أمثلة تبديلات اتصلحت: ID 4 وID 9 (طفل بكاب أحمر ↔ سيدة بجاكيت أبيض)، وID 5 وID 8 وID 10 وID 16 (كل واحد كان فيه أكتر من شخص).
4. **ملء الفجوات:** interpolation خطي للـ boxes لفجوات ≤ 45 فريم (1.5 ث). الفجوات الأطول اتسابت (شخص مختفي فعلاً).
5. مراجعة بصرية على فيديو `gt_preview.mp4`.

## 3. قواعد الـ Annotation
- نعلّم كل شخص ظاهر منه جزء واضح.
- الـ box على الجزء الظاهر من الشخص.
- نفس الشخص = نفس الـ ID طول الفيديو، حتى بعد الـ occlusion.
- لو شخص اتغطى فترة طويلة (> 1.5 ث) ومفيش box ليه، الفترة دي تتسيب فاضية.
- الأشخاص البعيدين جداً أو اللي ظاهر منهم أجزاء صغيرة جداً ممكن يتسيبوا.

## 4. الـ Metrics والـ Evaluation
| Metric | معناها |
|---|---|
| **MOTA** | الدقة الكلية: 1 − (FP + FN + ID Switches) / عدد GT boxes |
| **IDF1** | مدى ثبات الـ ID للشخص نفسه (أهم مقياس للـ identity) |
| **ID Switches** | عدد مرات تغيّر ID شخص |
| **Fragmentations** | عدد مرات انقطع فيها المسار |
| **MT / ML** | أشخاص اتتبعوا ≥80% / ≤20% من وقتهم |
| **MOTP** | دقة موضع الـ boxes |
| **FP / FN** | boxes زيادة / ناقصة |

- **IoU threshold = 0.5** لمطابقة prediction مع GT.
- **صيغة مخرجات الـ tracker:** `frame,id,x,y,w,h,conf,-1,-1,-1` (frame من 1).
- **الكود:** `evaluate.py` (MOTA, ID switches, FP, FN) — مستقل ولا يحتاج مكتبات خاصة. والـ notebook فيه `motmetrics` بالـ IDF1 وباقي المقاييس الرسمية.

## 5. اختبار السلامة
| الاختبار | النتيجة |
|---|---|
| GT مقابل نفسه | MOTA = 1.0 ، ID Switches = 0 ، FP = FN = 0 ✅ |
| الـ pre-label الخام مقابل الـ GT | MOTA = 0.888 ، 17 ID switches ، 401 FN ، 18 FP |

الاختبار الثاني بيوضح إن التصحيح غيّر الـ GT فعلاً عن مخرجات الـ detector.

## 6. Limitations
- **فيديو واحد قصير (329 فريم، 21 شخص):** الأرقام توضيحية، مش benchmark إحصائي قوي.
- **GT شبه آلي:** الـ boxes من الـ detector (مش مرسومة يدوياً)، والـ identity اتصحح بالكود ومراجعة بصرية. ممكن يكون فيه أخطاء صغيرة (box ناقص أو غير دقيق، أو فريم تبديل غير دقيق بفريمات قليلة).
- **أشخاص ممكن يكونوا فاتوا** من غير box (بعيدين أو مغطيين).
- **احتمال تحيّز:** الـ GT اتبنى بـ YOLO + BoT-SORT، فالمقارنة مع trackers مبنية على YOLO ممكن تكون في صالحها. يُفضّل اختبار الـ baseline على detector/tracker مختلف في 1.3.

## 7. الملفات
`palace/gt/gt.txt`, `palace/seqinfo.ini`, `evaluate.py`, `apply_corrections.py`, `Task_1.2_Tracking_Eval_Setup.ipynb`, `gt_preview.mp4`
