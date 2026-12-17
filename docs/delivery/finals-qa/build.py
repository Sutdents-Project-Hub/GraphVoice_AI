# Builds GraphVoice_評審問答準備.html from content.py. Then: node build-pdf.cjs
import html
from content import SECTIONS, NUMBERS, WEAK
e = html.escape
PRI = {"必": ("必準備", "p-must"), "應": ("應準備", "p-should"), "選": ("可選", "p-opt")}
parts = []
n = 0
toc = []
for title, qs in SECTIONS:
    sid = f"s{len(toc)+1}"
    toc.append((sid, title, len(qs)))
    parts.append(f'<section class="sec" id="{sid}"><h2>{e(title)}</h2>')
    for pri, q, wants, ans, avoid, follow, src in qs:
        n += 1
        label, cls = PRI[pri]
        h = [f'<article class="q"><div class="qh"><span class="no">Q{n}</span><span class="pri {cls}">{label}</span><h3>{e(q)}</h3></div>']
        h.append(f'<p class="wants">評審想知道：{e(wants)}</p>')
        h.append(f'<div class="ans"><div class="lab">建議回答</div><p>「{e(ans)}」</p></div>')
        if avoid:
            h.append(f'<div class="row avoid"><span class="lab2">別這樣說</span><span>{e(avoid)}</span></div>')
        if follow:
            fq, _, fa = follow.partition(" → ")
            body = f'<b>{e(fq)}</b>' + (f'<br>{e(fa)}' if fa else "")
            h.append(f'<div class="row follow"><span class="lab2">可能追問</span><span>{body}</span></div>')
        if src:
            h.append(f'<p class="src">出處：{e(src)}</p>')
        h.append("</article>")
        parts.append("".join(h))
    parts.append("</section>")

num_rows = "".join(f"<tr><td>{e(a)}</td><td class='v'>{e(b)}</td><td>{e(c)}</td></tr>" for a, b, c in NUMBERS)
weak_rows = "".join(f"<tr><td class='w'>{e(a)}</td><td>{e(b)}</td></tr>" for a, b in WEAK)
toc_rows = "".join(f'<li><a href="#{s}">{e(t)}</a><span>{c} 題</span></li>' for s, t, c in toc)

doc = f'''<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>GraphVoice 決賽評審問答準備</title>
<style>
@page {{ size: A4; margin: 15mm 15mm 16mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: "PingFang TC", "Heiti TC", sans-serif; color: #1b1d20; font-size: 10.5pt; line-height: 1.65; margin: 0; }}
h1 {{ font-size: 20pt; margin: 0 0 1mm; letter-spacing: .5px; }}
.sub {{ color: #555; margin: 0 0 5mm; font-size: 10pt; }}
h2 {{ font-size: 13.5pt; color: #1d3f8f; border-bottom: 2px solid #1d3f8f; padding-bottom: 1mm; margin: 0 0 3mm; break-after: avoid; }}
.box {{ border: 1px solid #d6d9de; border-radius: 2.5mm; padding: 3mm 4mm; margin-bottom: 5mm; break-inside: avoid; }}
.box h4 {{ margin: 0 0 1.5mm; font-size: 11pt; }}
.box ol, .box ul {{ margin: 0; padding-left: 5mm; }}
.box li {{ margin: .6mm 0; }}
table {{ border-collapse: collapse; width: 100%; font-size: 9.5pt; }}
th, td {{ border-bottom: 1px solid #e3e5e8; padding: 1.4mm 2mm; text-align: left; vertical-align: top; }}
th {{ background: #f1f3f6; font-weight: 600; }}
td.v {{ font-weight: 700; color: #1d3f8f; white-space: nowrap; }}
td.w {{ font-weight: 700; white-space: nowrap; }}
.toc {{ list-style: none; padding: 0; margin: 0; columns: 2; column-gap: 8mm; }}
.toc li {{ display: flex; justify-content: space-between; border-bottom: 1px dotted #c9ccd1; padding: .8mm 0; break-inside: avoid; }}
.toc a {{ color: inherit; text-decoration: none; }}
.toc span {{ color: #777; }}
.legend span.pri {{ margin-right: 1mm; }}
.sec {{ margin-top: 6mm; }} .sec:first-of-type {{ break-before: page; margin-top: 0; }}
.q {{ border: 1px solid #dfe2e6; border-radius: 2.5mm; padding: 3mm 4mm 2.5mm; margin: 0 0 3.5mm; break-inside: avoid; }}
.qh {{ display: grid; grid-template-columns: 10mm 14mm 1fr; column-gap: 2mm; align-items: start; }}
.no {{ font-weight: 700; color: #1d3f8f; font-size: 11pt; line-height: 6mm; }}
.pri {{ display: inline-flex; align-items: center; justify-content: center; height: 6mm; border-radius: 1.5mm; font-size: 8.5pt; font-weight: 700; padding: 0 1.5mm; line-height: 1; }}
.p-must {{ background: #c0392b; color: #fff; }}
.p-should {{ background: #e07000; color: #fff; }}
.p-opt {{ background: #e8eaed; color: #444; }}
h3 {{ margin: 0; font-size: 11.5pt; line-height: 6mm; }}
.wants {{ margin: 1mm 0 2mm 26mm; color: #666; font-size: 9pt; }}
.ans {{ background: #f2f5fb; border-left: 3px solid #1d3f8f; border-radius: 0 2mm 2mm 0; padding: 2mm 3mm; margin-bottom: 2mm; }}
.ans .lab {{ font-size: 8.5pt; font-weight: 700; color: #1d3f8f; margin-bottom: .5mm; }}
.ans p {{ margin: 0; font-size: 10.5pt; }}
.row {{ display: grid; grid-template-columns: 17mm 1fr; column-gap: 2mm; font-size: 9.5pt; margin: 1mm 0; }}
.lab2 {{ font-size: 8.5pt; font-weight: 700; padding-top: .4mm; }}
.avoid .lab2 {{ color: #c0392b; }}
.follow .lab2 {{ color: #e07000; }}
.src {{ margin: 1.2mm 0 0; font-size: 8pt; color: #8a8f96; }}
.note {{ font-size: 9pt; color: #555; }}
</style>
<body>
<h1>GraphVoice 決賽評審問答準備</h1>
<p class="sub">聲而有數・2026 全國 AI 專題創意競賽決賽（12/19 攤位展示）・共 {n} 題</p>

<div class="box"><h4>回答三原則</h4><ol>
<li><b>先講結論，再給一個數字或畫面。</b>每題 30 到 60 秒，講完就停，等評審追問。</li>
<li><b>沒做過、沒測過，就直接說「還沒有」。</b>接著講下一步打算怎麼做。誠實比完美更加分。</li>
<li><b>AI 協作要誠實。</b>只講自己真的做過的事。答案裡的〔方括號〕要換成你自己的真實經驗，沒有就照實說。</li>
</ol></div>

<div class="box"><h4>必背數字</h4>
<table><tr><th>項目</th><th>數字</th><th>補充</th></tr>{num_rows}</table>
<p class="note" style="margin:1.5mm 0 0">數字都來自 repo 裡的評測紀錄（主要是 docs/research-evaluation.md），講錯比不講更傷。</p></div>

<div class="box"><h4>最容易被攻擊的六個點</h4>
<table><tr><th>弱點</th><th>回答方向</th></tr>{weak_rows}</table></div>

<div class="box"><h4>評審看什麼</h4>
<p class="note" style="margin:0">官網公開的初賽評分項目是：創意與創新性、技術實作與 AI 應用深度、跨域整合與團隊協作、作品展示。複賽表列「初賽成績、完整性、說明展示表達能力」，但標題是大專組。<b>高中職組決賽的配分和評審名單官網沒有公開</b>，下面的題目是依評分項目和作品實況推論的。現場提醒：海報、畫面、服裝都不能出現校名、校徽或老師姓名；每攤只有一個插座。（2026-12-17 查核官網）</p></div>

<div class="box legend"><h4>目錄</h4>
<p class="note" style="margin:0 0 1.5mm"><span class="pri p-must">必準備</span>每位同學都要會　<span class="pri p-should">應準備</span>至少一人會　<span class="pri p-opt">可選</span>有時間再看</p>
<ul class="toc">{toc_rows}</ul></div>

{"".join(parts)}
</body></html>'''
open("GraphVoice_評審問答準備.html", "w", encoding="utf-8").write(doc)
print(n, "questions")
