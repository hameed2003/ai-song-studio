"""Offline listening page: play each candidate, approve or reject, copy the result."""
import json
import urllib.parse
from html import escape

TEMPLATE = """<!doctype html>
<html lang="ar" dir="rtl">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>مراجعة الأغاني</title>
<style>
body{font-family:sans-serif;max-width:40rem;margin:auto;padding:16px}
article{border:1px solid #ccc;border-radius:8px;padding:12px;margin:12px 0}
audio,textarea{width:100%}
textarea{height:14rem;direction:ltr}
button{font-size:1rem;padding:8px 16px}
</style>
<h1>مراجعة الأغاني</h1>
<p>استمع لكل مقطع ثم اختر. اقبل الأغاني الحقيقية فقط. ما تتركه دون اختيار يبقى للمراجعة لاحقاً.</p>
<p id="total"></p>
__TRACKS__
<h2>النتيجة</h2>
<p>انسخ النص كله والصقه مكان محتوى الملف <code dir="ltr">songs/approved.json</code> في GitHub.</p>
<textarea id="out" readonly></textarea>
<button id="copy" type="button">نسخ</button>
<script>
const data = __DATA__;
function update() {
  const approved = [...data.decisions.approved];
  const rejected = [...data.decisions.rejected];
  let seconds = approved.reduce((sum, t) => sum + (t.duration_seconds || 0), 0);
  data.tracks.forEach((track, i) => {
    const choice = document.querySelector(`input[name="t${i}"]:checked`);
    if (!choice) return;
    if (choice.value === "yes") {
      approved.push({file: track.file, sha256: track.sha256, duration_seconds: track.duration_seconds});
      seconds += track.duration_seconds;
    } else rejected.push(track.file);
  });
  document.getElementById("out").value = JSON.stringify({approved, rejected}, null, 2);
  document.getElementById("total").textContent =
    `مجموع المقبول: ${(seconds / 60).toFixed(1)} دقيقة من 30 المطلوبة`;
}
document.addEventListener("change", update);
document.getElementById("copy").onclick = () => {
  const out = document.getElementById("out");
  out.select();
  document.execCommand("copy");
};
update();
</script>
</html>
"""

def write_review_page(path, manifest, decisions):
    cards = []
    tracks = []
    for index, (name, item) in enumerate(manifest.items()):
        tracks.append({key: item[key] for key in ("file", "sha256", "duration_seconds")})
        cards.append(
            f'<article><h3 dir="auto">{escape(item["title"])}</h3>'
            f'<p dir="auto">{escape(item["artist"])} | {escape(item["license"])} | '
            f'{item["duration_seconds"]:.0f}s | <a href="{escape(item["page_url"])}">المصدر</a></p>'
            f'<audio controls preload="none" src="{urllib.parse.quote(name)}"></audio>'
            f'<label><input type="radio" name="t{index}" value="yes"> قبول</label> '
            f'<label><input type="radio" name="t{index}" value="no"> رفض</label></article>'
        )
    data = json.dumps({"tracks": tracks, "decisions": decisions}).replace("<", "\\u003c")
    page = TEMPLATE.replace("__TRACKS__", "\n".join(cards)).replace("__DATA__", data)
    path.write_text(page, encoding="utf-8")
