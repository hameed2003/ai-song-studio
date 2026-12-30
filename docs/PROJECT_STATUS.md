# حالة المشروع (فرع claude/feature-kit)

## دورة العمل
1. البحث: عدّل `.discovery-request` وارفعه، ثم نزّل `open-music-discovery-candidates`.
2. المراجعة: افتح `review.html`، استمع، اعتمد، ونزّل `approved.json`.
3. ارفع `approved.json` إلى الفرع: يبدأ بناء الفيديو تلقائياً.
4. نزّل `song-compilation-full-tracks`: الفيديو، العنوان، الوصف، الصورة المصغرة، قائمة الفحص.
5. انشر يدوياً بوضع Private أولاً.
6. التحليل: `python analyze_analytics.py "Table data.csv"`.

## ما لا يتم آلياً
- الاستماع والتحقق من الحقوق.
- الرفع إلى يوتيوب وربط YouTube Analytics (يحتاجان تفويض صاحب القناة).
- الجدولة: GitHub يشغّل الجداول من `main` فقط.

## الوضع التلقائي
شغّل `Automatic video` بتعديل `.auto-request`. يبحث ويختار ويبني بدون مراجعة بشرية، لذلك استمع للفيديو قبل نشره.
