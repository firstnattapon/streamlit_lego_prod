# LEGO Streamlit Dashboard: PROD

repo นี้คือสำเนาของ [streamlit_lego](https://github.com/firstnattapon/streamlit_lego) สำหรับ `lego-tick-prod`
หน้าเว็บจึงมีป้าย PROD และอ่าน RTDB `lego-firebase-prod` แทน DB ของ UAT

> ⚠️ **repo นี้เป็น public แต่ dashboard แสดงข้อมูลบัญชีจริง**
> - ห้าม commit secrets ใดๆ (`.gitignore` กัน `.streamlit/secrets.toml` และไฟล์ service account ไว้แล้ว)
> - ตั้ง app บน Streamlit Community Cloud เป็น **private**: Share → เชิญเฉพาะ email ที่อนุญาต
>   ถ้า app เป็น public ใครมี URL ก็เห็นยอดเงินและ order ของบัญชีจริง

## ตั้งค่า PROD

ใส่ใน Streamlit Cloud → app → Settings → Secrets (หรือ `.streamlit/secrets.toml` ในเครื่อง):

```toml
FIREBASE_DB_URL = "https://lego-firebase-prod.asia-southeast1.firebasedatabase.app"
FIREBASE_SA_JSON = """{ ... service account JSON ... }"""
```

- service account ควรเป็นตัวแยกสำหรับ dashboard และมีแค่ role `roles/firebasedatabase.viewer` (อ่านอย่างเดียว) ในโปรเจกต์ `lego-firebase`
- rules ของ PROD ปิดการอ่านสาธารณะ แต่ Admin SDK อ่านผ่าน IAM จึงไม่ติด rules
- ถ้า `FIREBASE_DB_URL` ไม่มี `lego-firebase-prod` หน้าเว็บจะขึ้นกรอบแดงเตือนว่าอาจเป็น DB ของ UAT

สร้าง service account และ key ใน Cloud Shell:

```bash
gcloud iam service-accounts create lego-dash-prod --project=lego-firebase --display-name="LEGO PROD dashboard (read-only)"
gcloud projects add-iam-policy-binding lego-firebase --member="serviceAccount:lego-dash-prod@lego-firebase.iam.gserviceaccount.com" --role="roles/firebasedatabase.viewer"
gcloud iam service-accounts keys create lego-dash-prod.json --iam-account=lego-dash-prod@lego-firebase.iam.gserviceaccount.com
```

นำเนื้อหาของ `lego-dash-prod.json` ไปใส่ใน `FIREBASE_SA_JSON` แล้วลบไฟล์ทิ้ง (`rm lego-dash-prod.json`)

## ดู PAPER (ไม่บังคับ)

`LEGO_MODE=paper` ของ lego เก็บจำนวนหุ้นและ fill ปลอมไว้ใน database แยกชื่อ `lego-firebase-paper` จึงไม่ปนกับ `lego-firebase-prod`
ถ้าจะดูใน dashboard ให้เพิ่ม secret นี้:

```toml
FIREBASE_DB_URL_PAPER = "https://lego-firebase-paper.asia-southeast1.firebasedatabase.app"
```

- sidebar จะมีตัวเลือก **ฐานข้อมูล: PROD / PAPER (จำลอง)** (ค่าเริ่มต้นคือ PROD)
- ใช้ service account เดิม เพราะ `roles/firebasedatabase.viewer` ระดับ project อ่านได้ทุก database
- ตอนเลือก PAPER ทั้งหน้าจะมีป้ายสีส้ม **PAPER** และ chain ที่ backend ตีตราว่า paper จะมีป้ายนี้เสมอไม่ว่าอยู่ database ไหน
- ไม่ตั้ง secret นี้ = หน้า PROD อย่างเดียวเหมือนเดิม

---

อัปเดตการตรวจข้อมูลต้นฉบับและ baseline ซื้อครั้งแรก:
[บันทึก audit 16 กันยายน 2026](docs/PERSISTED_LEDGER_AUDIT_20260916.md)

แดชบอร์ดแบบ read-only สำหรับอ่าน committed rows จาก Firebase Realtime Database
และหน้าเรียนรู้ Rebalancing 101 ที่จำลอง DNA gate ได้โดยไม่ต้องเชื่อม Firebase
พร้อมคู่มือ HTML แบบโต้ตอบ (แท็บ Web Apps) และ cheat sheet แผนภาพ Mermaid (แท็บ Cheat Sheet)

> สถานะ candidate นี้ยังไม่พร้อมใช้ Production โปรดอ่าน
> [RELEASE_STATUS_TH.md](RELEASE_STATUS_TH.md) ก่อนใช้งาน

## ไฟล์หลัก

- `streamlit_app.py` — หน้า Live Dashboard, Payoff, Payoff_v2, Payoff_v3, Rebalancing 101, Web Apps และ Cheat Sheet (เรียงตามแท็บ)
- `web_apps/` — คู่มือ/playground แบบ HTML ล้วน แสดงใน iframe ผ่าน `components.html`
  (รายละเอียดด้านล่าง)
- `cheat_sheet/` — แผนภาพ Mermaid `.mmd` + ภาพ PNG ที่ render ไว้ + `summary.md` (สรุป 10 ข้อ + ประโยคเดียว) ·
  `tools/render_cheat_sheet.py` สร้างภาพใหม่ (รายละเอียดด้านล่าง)
- `lego_dash_core.py` — การจัดตาราง ตรวจ integrity และคำนวณ ledger สำหรับการแสดงผล
- `lego_live_data.py` — ชั้นข้อมูลของแท็บ Live: อ่าน Firebase ครั้งเดียวเป็น snapshot, memo ผลคำนวณ,
  สถานะ สด/ค้าง/ผิดพลาด (pure ไม่ import streamlit — `test_live_data.py`)
- `lego_hover_table.py` — ตาราง HTML ที่ชี้เมาส์ดูที่มาของตัวเลขได้ (ฝังด้วย `components.html`)
- `lego_charts.py` — กราฟ Plotly ทั้งหมด (pure ไม่ import streamlit จึง test ได้ตรง ๆ — `test_charts.py`)
- `dna_engine.py` — ตัวถอด DNA แบบเดียวกับ backend
- `lego_positions.py` — position จริงจาก Webull (OpenAPI v3 `legs` / MCP `items`) + chain ของ bot + IV/delta
  (Black-Scholes) ต่อ symbol (pure ไม่ import streamlit / Webull SDK — `test_positions.py`)
- `lego_webull_read.py` — อ่าน position + quote จาก Webull OpenAPI **อ่านอย่างเดียว** (GET 4 path, ไม่ส่ง order,
  ไม่สร้าง token, ไม่เขียนไฟล์ — พิสูจน์ใน `test_positions.py`)
- `lego_goal.py` — สูตรและกราฟของแท็บ 🎯 Payoff (แยกโมดูล: ไม่ import `lego_positions` / streamlit — `test_goal.py`)
- `lego_goal_v2.py` — สูตรและกราฟของแท็บ 🎯 Payoff_v2 (รองรับขา long put เพิ่มเติม โดยไม่กระทบ `lego_goal.py` — `test_goal_v2.py`)
- `lego_goal_v3.py` — สูตรและกราฟของแท็บ 🎯 Payoff_v3 (Sandbox: True Path + เพดาน `P_cap` + Rollover `beta` + Core/Wing + Carry Theta โดยไม่กระทบ `v1`/`v2` — `test_goal_v3.py`)
- `requirements.txt` — dependency ที่ pin แล้ว
- `docs/` — คู่มือและแผนการเรียนรู้เพิ่มเติม

## เริ่มใช้งานในเครื่อง

ต้องใช้ Python 3.12

```powershell
python -m pip install -r requirements.txt
streamlit run streamlit_app.py
```

แท็บ Rebalancing 101, Web Apps และ Cheat Sheet ใช้งานได้ทันทีโดยไม่ต้องมี credential

## แท็บ Cheat Sheet

มี 2 แท็บย่อย: **📝 Summary** (เปิดเป็นแท็บแรก) แสดงสรุป 10 ข้อ + ประโยคเดียวจาก `cheat_sheet/summary.md`
(แก้ข้อความที่ไฟล์นี้ได้โดยไม่ต้องแตะโค้ด) และ **🔀 Diagrams** แสดงแผนภาพตามด้านล่าง

แผนภาพ Mermaid ของขั้นตอน **main rebalancing**, **rollover**
(`beta += (Fix_c − Fix_c_new) * ln(P_acted / P₀)`; beta บวกที่ R เท่านั้น ไม่บวกที่ Aₙ)
และ **Option Scale** (จ่าย K ก่อน → เก็บ E → ขยาย `Fix_c` ด้วยกำไรที่ล็อกแล้ว ย่อจาก
`app_v4_system.mmd` ของ repo super_app ที่มีแผนผังเต็ม)
เก็บเป็นไฟล์ `.mmd` ใน `cheat_sheet/`
(Mermaid มาตรฐาน — วางใน code block ```` ```mermaid ```` ของ Markdown หรือ Mermaid Live Editor ได้)
ส่วนแท็บแสดงภาพ PNG ที่ render ไว้ล่วงหน้า (เปิดทันที ไม่ต้องมี internet ไม่โหลดไลบรารีเพิ่ม)
พร้อมซอร์สให้คัดลอกและปุ่มดาวน์โหลด

ชื่อภาพมี hash ของ `.mmd` (`rollover.<sha8>.png`) ถ้าแก้ `.mmd` แล้วยังไม่ render ใหม่
แท็บจะเตือนและ `test_cheat_sheet.py` จะไม่ผ่าน — แก้แผนภาพแล้วสร้างภาพใหม่ (ต้องมี Node.js;
ครั้งแรก puppeteer จะโหลด Chromium):

```powershell
python tools/render_cheat_sheet.py
```

## แท็บ Web Apps

คู่มือแบบโต้ตอบเป็นไฟล์ HTML เดี่ยวที่ไม่โหลดอะไรจากภายนอก เก็บใน `web_apps/`
แล้วแสดงด้วย `render_web_app()` ใน `streamlit_app.py` (iframe แยก ไม่เรียก Firebase
และไม่อ่าน secrets) หน้า HTML รองรับ `:root[data-theme]` จึงสีตรงกับธีม Streamlit

| ไฟล์ | ที่มา |
| --- | --- |
| `rebalancing101.html`, `rebalancing_playground.html` | คัดลอกทุกไบต์จากแท็บ Web Apps ของ `pages/Manual.py` ใน repo leg-code (commit `c797709`) |

เพิ่มคู่มือใหม่: วางไฟล์ HTML ใน `web_apps/` แล้วเพิ่มชื่อใน `WEB_APPS` (ตัวเลือกในแท็บ
Web Apps) — `test_web_apps.py` จะตรวจให้อัตโนมัติว่าทุกหน้าใน `web_apps/` อยู่ในรายการ
และยัง self-contained

## แท็บ 🎯 Payoff

Payoff = **ขาหุ้น + ขา LEAPS** (+ Eₙ ของ bot) เทียบ **เป้า** FIX_C·ln(x/P₀) จาก position จริงใน Webull ต่อตัวและรวมพอร์ต
(หน่วยเป็น model ไม่ใช่ P/L ของบัญชี) · สูตรและกราฟอยู่ใน `lego_goal.py` ที่แยกจากแท็บอื่น · **ยังไม่คิด premium**
ตัวเลขด้านล่างเป็นตัวอย่างสมมติ

```
🎯 Payoff · เทียบเป้า FIX_C        ดึงเมื่อ 2026-01-02 15:00 UTC · ตลาด: TRADING · 1 บัญชี        [⟳ รีเฟรช]
ตัว: [ AAA | BBB | รวมพอร์ต ]
ราคาตอนนี้ 9.00 │ ขาหุ้น 36.0% │ ขา LEAPS 48.0% │ ครอบคลุม FIX_C 84.0%
Payoff ตอนนี้ −156.89 │ ห่างจากเป้า +1.15 │ Eₙ สะสม (bot) +20.00 │ Payoff + Eₙ ตอนนี้ −136.89
[ กราฟ: เป้า + Payoff + Eₙ (เส้นอื่นคลิก legend) · K · P₀ · ตอนนี้ ]  [ กราฟห่างจากเป้า ]
[ กราฟเวลา: Eₙ เฉลี่ยต่อวัน (ต่อถึงวันคืนทุน) · ต้นทุน option (ev) · Cash Burn · Cash Burn ตอนนี้ ]  ▾ สมการ  ▸ ทุกตัว
```

| ชื่อตัวแปร | (เลขในแอป React) | สมการ | รวมใน payoff |
| --- | --- | --- | --- |
| `goal` เป้า | y₆ | fix_c · ln(x / p0) | ❌ |
| `stock_leg` ขาหุ้น | y₁ | shares · spot · ln(x / p0) | ✅ |
| `leaps_leg` ขา LEAPS | y₈ | Σ leaps_shares · [max(0, x − K) − max(0, p0 − K)] | ✅ |
| `payoff` | y₃ | stock_leg + leaps_leg | — |
| `payoff_e` Payoff + Eₙ | — | payoff + excess · `excess` = Eₙ สะสมของ bot ถึงวันนี้ | — |
| `gap` ห่างจากเป้า | — | payoff − goal | — |
| `gap_e` ห่างจากเป้า + Eₙ | — | payoff_e − goal | — |

น้ำหนักจากสถานะจริง (วัดที่ราคาตอนนี้): `stock_weight = shares · spot / fix_c` ·
`leaps_weight = Σ delta · leaps_shares · spot / fix_c` · `coverage = stock_weight + leaps_weight`

- `fix_c`, `p0`, `excess` (Eₙ = Aₙ − R_basis) จาก chain ของ bot · `spot` (= `last_price` ของหุ้นใน positions), `shares`,
  strike, delta จาก Webull (ไม่มี delta → แก้ IV จาก mark ด้วย Black-Scholes r = 4%) · `leaps_shares` = 100 × สัญญา
- ขา LEAPS เริ่มที่ 0 ที่ p0 (เทียบกับเป้าได้) และนับ LEAPS เป็นหุ้นเต็มเหนือ strike · ขาหุ้นใช้ ln แบบ bot rebalance
- Payoff + Eₙ เลื่อนทั้งเส้นด้วย Eₙ ของวันนี้ (ไม่รวม Eₙ ในอนาคต) · แถบจางระหว่าง Payoff กับ Payoff + Eₙ = Eₙ
- ครอบคลุม 100% และ spot = p0 → payoff ≥ เป้าทุกราคา (x − 1 ≥ ln x) · ความชันเท่ากันที่ p0

**กราฟ**: แกนราคา 0 ถึง 1.5 × P₀ (ข้อมูลเริ่มที่ 1% ของ P₀ เพราะ ln(0) = −∞) · **ตอนเริ่มเปิดเฉพาะเป้ากับ Payoff + Eₙ**
(ขาหุ้น ขา LEAPS และ Payoff คลิกชื่อใน legend เพื่อโชว์ · แถบ Eₙ โชว์พร้อมเส้น Payoff) · แกน y พอดีกับช่วงตั้งแต่ 25% ของ P₀
(ซ้ายกว่านั้น ln ลงลึกจนกราฟแบน — ปุ่ม Autoscale ดูทั้งเส้น) · กราฟห่างจากเป้ามีทั้ง Payoff − เป้า และ Payoff + Eₙ − เป้า
(เส้น 0 = เป้า · โซนจาง ▲ เหนือ / ▼ ใต้) **ตอนเริ่มเปิดเฉพาะ ห่างจากเป้า + Eₙ** (อีกเส้นคลิก legend · ไม่มี Eₙ → ห่างจากเป้า)

**รวมพอร์ต** (มีเมื่อคำนวณได้ ≥ 2 ตัว · **เป็นค่าเริ่มต้นของ "ตัว"**): แกน = 0 ถึง 150% ของ P₀ โดยสมมติทุกตัวขยับ % ของ P₀
ของตัวเองเท่ากัน · แต่ละเส้น = ผลรวมของทุกตัว · **ตอนนี้ (% ของ P₀) เป็นค่าเดียว** = ค่าเฉลี่ยเรขาคณิตถ่วงด้วย FIX_C
`pct* = 100 · exp(Σ fix_cᵢ · ln(pctᵢ / 100) / Σ fix_cᵢ)` — ที่ % นี้เส้นเป้ารวมเท่ากับผลรวมเป้าตอนนี้พอดี (เส้นตั้งและป้าย
"ตอนนี้" อยู่ที่ pct*) · การ์ด = ผลรวมของแต่ละตัวที่ราคาตอนนี้ของตัวเอง และน้ำหนักเทียบ Σ FIX_C · ตัวไหนไม่มี Eₙ →
ไม่มีเส้น Payoff + Eₙ ของทั้งพอร์ต (ไม่รวมแค่บางตัว)

**กราฟเวลา: Eₙ เทียบต้นทุน option (ev) และ Cash Burn** (แกน x = เวลา UTC · ตามตัวเลือก "ตัว": รวมพอร์ต = ผลรวมทุกตัว)

| เส้น | สมการ | ที่มา |
| --- | --- | --- |
| Eₙ เฉลี่ยต่อวัน (ตั้งแต่ t0 P₀) · สีเขียวเข้ม | Σ Ēᵢ · max(0, t − t0ᵢ) · Ēᵢ = Eᵢ(now) / วันปฏิทินตั้งแต่ t0ᵢ | Eᵢ = Eₙ ของ fill ล่าสุดใน `execution_cashflow.finalized_runs` ของ bot (= Order audit ที่ FILLED) · ทึบถึงตอนนี้ + พื้นเขียวจาง t0 → ตอนนี้ เฉพาะส่วนที่ > 0 (คู่กับพื้นแดงของ Cash Burn) แล้วประต่อถึงวันคืนทุน (หรือจน LEAPS หมดอายุ เมื่อเปิดสวิตช์) |
| ต้นทุน option (ev) แนวนอนฝั่งบวก | Σ 100 · สัญญา · (cost_price − max(0, P₀ − K)) — ไม่คิด intrinsic ที่ P₀ | `cost_price` ของ LEAPS ใน Webull |
| Cash Burn สะสม (ขั้นบันได · แดง) | min(0, min_{s ≤ t} Σ Aᵢ(s)) — ติดลบหรือ 0 เท่านั้น ค้างค่าที่ลึกสุด | Aₙ ของ fill เดียวกัน (รวมพอร์ต = รวม Aₙ ก่อน) |
| Cash Burn ตอนนี้ รายวัน (ขั้นบันไดเทาบางมาก + จุดแดง) | min(0, Σ Aᵢ) ณ 00:00 UTC ของทุกวัน (= ปิดวันก่อนหน้า) + จุดตอนนี้ — ไม่ค้างค่าลึกสุด · 1 วัน 1 ขั้น · จุดแดงทุกครั้งที่ขั้นเปลี่ยนค่า (วันที่ค่าเท่าเดิมไม่มีจุด) · **ค่าเริ่มต้นปิด** (คลิกชื่อใน legend เพื่อเปิด · ค่าตอนนี้อยู่ใน subtitle) | Aₙ ของ fill เดียวกัน (รวมพอร์ต = รวม Aₙ ก่อน) |

- ตัวอย่าง Cash Burn: Aₙ 0 −500 −400 −300 −1200 −500 → 0 −500 −500 −500 −1200 −1200 ·
  Cash Burn ตอนนี้ → 0 −500 −400 −300 −1200 −500 (ตอนนี้ = −500) · กราฟโชว์รายวันเฉพาะค่าปิดวัน (ค่าระหว่างวันไม่โชว์)
- t0 = เวลาแถวแรก (version ต่ำสุด) ของ chain ใน `webull_lego_rows` (ราคา P₀) · RTDB ไม่มี index จึงอ่านทั้ง node
  แต่แคชไว้ 1 ชั่วโมง (t0 ไม่เปลี่ยน) · อ่านไม่ได้ → t0 = เวลา fill แรก และบอกใต้กราฟ
- คืนทุน ev: Eₙ ≥ ต้นทุน → "คืนทุนแล้ว" · ไม่งั้น t* = now + (ต้นทุน − Eₙ) / ΣĒ วัน · เส้นประต่อไม่เกินวันหมดอายุ LEAPS
  เร็วสุด (ไม่มี → 1 ปี) และบอกถ้าไม่ทัน · ΣĒ ≤ 0 → คาดไม่ได้
- สวิตช์ **ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ** (ค่าเริ่มต้นเปิด · ปิด = เส้นประต่อถึงวันคืนทุนแบบเดิม): เปิดแล้วเส้นประต่อถึง 16:00 New York ของวันหมดอายุ
  LEAPS เร็วสุด ทั้งก่อน/หลังวันคืนทุน (ΣĒ ≤ 0 ก็ต่อ) · มีเส้นตั้ง "LEAPS หมดอายุ" + ค่าเส้นเฉลี่ย ณ วันนั้นใน subtitle
  และสมการ · ไม่เปลี่ยนวันคืนทุน · ไม่มีวันหมดอายุ → สวิตช์กดไม่ได้ · หมดอายุแล้ว → ต่อเส้นแบบเดิมและบอกใต้กราฟ
- กราฟนี้ไม่วาดเส้น Eₙ เอง (ดูได้ในแท็บ Live) · เส้นเฉลี่ยผ่าน Eₙ ตอนนี้ = การ์ด "Eₙ สะสม (bot)" · แท็บ Live ปรับ
  genesis baseline จึงต่างได้เล็กน้อย
- ไม่มี LEAPS หรือ Webull ไม่ส่ง `cost_price` → ไม่มีเส้นต้นทุน · chain ไม่มี t0 และ fill → ไม่อยู่ในกราฟเวลา (บอกเหตุผล)

**Fail closed**: ไม่มี chain / P₀ / ราคา, Webull กับ bot เห็นหุ้นจริงหรือ LEAPS ไม่ตรงกัน (ต่างเกิน 0.01 หุ้น),
มี put หรือขา short → ไม่วาดตัวนั้นและบอกเหตุผล · ไม่มี delta → ไม่แสดงน้ำหนักของ LEAPS (เส้นยังวาดได้)

### ตั้งค่า (Streamlit secrets)

```toml
WEBULL_APP_KEY = "…"
WEBULL_APP_SECRET = "…"
WEBULL_REGION_ID = "th"
WEBULL_ENVIRONMENT = "prod"
WEBULL_TOKEN_TXT = """
<token>
<expires (ms)>
<status>
"""
```

- `WEBULL_TOKEN_TXT` = เนื้อหา `token.txt` ล่าสุดของ bot (ใช้แค่บรรทัดแรกเป็น header `x-access-token`)
  ถ้าแท็บขึ้น "token ใช้ไม่ได้" ให้คัดลอก token.txt ล่าสุดมาใส่แล้วกด ⟳ รีเฟรช
- FIX_C, P₀ และ Eₙ ของ bot ใช้ `FIREBASE_SA_JSON` + `FIREBASE_DB_URL` ของ PROD ชุดเดิม
  (อ่าน `webull_lego_state` 1 node + แถวล่าสุด 1 แถวต่อ chain · `webull_lego_rows` ทั้ง node ชั่วโมงละครั้งเพื่อหา t0)
  ไม่ขึ้นกับตัวเลือก PROD/PAPER ใน sidebar
- ข้อมูลเก็บไว้ 5 นาที (ปุ่มรีเฟรชกดซ้ำได้ทุก 30 วินาที) เพื่อไม่แย่ง rate limit กับ bot

### รูปแบบ positions ที่อ่านได้

`GET /trading/assets/positions/list` (v3) ส่งขาของ option ใน `legs` และไม่มี `side`
([เอกสาร Webull TH](https://developer.webull.co.th/apis/docs/reference/trade-api/account-position.md))
แท็บอ่านได้ทั้ง `legs` และ `items` (รูปแบบของ Webull MCP) · symbol แบบ OCC (`AAA270521C00007000`) ใช้แยกชื่อหุ้น/strike/
วันหมดอายุได้ · ทิศทางใช้ `side` ถ้ามี ไม่งั้นดูเครื่องหมายของจำนวน · position ที่อ่านไม่ได้ขึ้นเตือนบนสุดของแท็บ
พร้อม **ชื่อ field** ที่ Webull ส่งมา (ไม่มีค่าบัญชี) เพราะผลรวมจะไม่ครบ

### อ่านอย่างเดียว (ตรวจจากซอร์ส SDK 3.0.4)

key ชุดนี้ส่ง order ได้ แท็บนี้จึงกันไว้ที่โค้ด:

- ทุก request ผ่าน `ReadOnlyGuard` ที่ให้ผ่านเฉพาะ `GET /trading/accounts/list`, `GET /trading/assets/positions/list`,
  `GET /market-data/stocks/snapshots/list`, `GET /market-data/options/snapshots/list` — endpoint ที่เปลี่ยนสถานะของ
  Webull (order place/preview/replace/cancel, token create/refresh/check) เป็น POST ทั้งหมด จึงถูกปฏิเสธก่อนออก network
- ไม่สร้าง `TradeClient` / `DataClient` เพราะ constructor ของ SDK สร้าง token ใหม่ (อาจต้องยืนยัน 2FA และกระทบ token ของ bot)
  และเขียน `conf/token.txt` — แท็บนี้ไม่สร้าง/ต่ออายุ token และไม่เขียนไฟล์ใด ๆ
- log ของ SDK (ซึ่งพิมพ์ header ที่มี token ตอน Webull ตอบ error) ถูกปิดไม่ให้ขึ้น log ของแอป · ข้อความ error ปิดค่าลับเป็น `***`
  · ถ้าตั้ง `WEBULL_API_DEBUG` แท็บจะไม่ทำงาน

## แท็บ 🎯 Payoff_v2

แท็บแยกจาก `🎯 Payoff` (สูตรและกราฟอยู่ใน `lego_goal_v2.py` โดยไม่แก้พฤติกรรมเดิมของ `lego_goal.py`)
ใช้ Webull read-only (`lego_webull_read.py` / `lego_positions.py`) และ state ของ bot ชุดเดียวกับ `🎯 Payoff`
แต่เพิ่มการรองรับขา **long put** ครบทุกส่วน (ยังคง fail closed สำหรับขา short ทั้งหุ้น, call และ put):

- **Payoff**: `put_leg = Σ put_shares · [max(0, K − x) − max(0, K − P₀)]` (เริ่มที่ `0` ที่ `P₀` เหมือนขา LEAPS)
  และ `payoff = stock_leg + leaps_leg + put_leg` · เส้น `ขา Put` บนกราฟหลักแสดงเมื่อมี put (ค่าเริ่มต้นปิดเป็น `legendonly`)
  และป้ายเส้นตั้งแยก `K … (C)` / `K … (P)` (ยุบเป็น `K … (C+P)` เมื่อ strike ตรงกัน)
- **น้ำหนักและครอบคลุม**: `put_weight = Σ delta · put_shares · spot / fix_c` (delta ของ put ติดลบ) ·
  `coverage = stock_weight + leaps_weight + put_weight` (net delta) · เมื่อมีตัวที่ถือ put จะเพิ่มการ์ด `ขา Put (% FIX_C)` และคอลัมน์ `ขา Put %`
- **กราฟเวลาและต้นทุน option (ev)**:
  `ev_cost = Σ leaps_shares · (cost − max(0, P₀ − K)) + Σ put_shares · (cost − max(0, K − P₀))`
  และ `first_expiry` ใช้วันหมดอายุเร็วสุดจากทั้งขา call และขา put

## แท็บ 🎯 Payoff_v3 (Sandbox)

แท็บ Sandbox ที่แยกจาก `🎯 Payoff` และ `🎯 Payoff_v2` (`lego_goal_v3.py`, ไม่กระทบ `v1`/`v2`) เพื่อแก้รอยรั่ว **"ภาพลวงตาของ Convexity"** โดยยังรักษากติกา `"ยังไม่คิด premium"` บนกราฟราคา:

- **True Rebalancing Path**: คำนวณขาหุ้นตามเส้นทางบอทจริง `Q_real(u) = max(0, FIX_C / u − core_leaps_shares)` → `true_stock_leg(x) = beta + FIX_C · ln(b / a) − core_leaps_shares · (b − a)` (เทียบตรงๆ กับเส้นเดิมที่ล็อกสัดส่วนหุ้นคงที่) แสดงชัดเจนว่าในช่วง `[K_c, P_cap]` เส้นจริงแบนเท่า `Eₙ` และแก้อาการวาดต่ำกว่าจริงฝั่งขาลงด้วย
- **เพดาน `P_cap` และแกน 200%**: แสดงเส้นตั้ง `P_cap = FIX_C / core_leaps_shares`, สวิตช์ขยายแกนขวาถึง `200% P₀`, การ์ด/คำเตือนเมื่อ `stock_weight < 20%` หรือห่าง `P_cap < 15%`, และเชื่อมคำเตือนเข้า `cash_summary` เมื่อตัวที่ยังไม่คืนทุน `ev` เข้าใกล้เพดาน `PASS_SELL_EXCEEDS_REAL`
- **Rollover `beta`, Core/Wing และ Theta Carry**: รองรับ `beta` และ `wing_occs` ใน `LegoChain` (`lego_positions.py`), วัด Option Theta เทียบ `Eₙ/วัน` พร้อม fallback ใช้ sibling IV เมื่อ mark ค้าง, และเปิดดูเส้น `Live BS MTM + Eₙ (หัก cost จริง)` ใน legend ได้

## แท็บ Live Dashboard

```
(•) AAPL_new  ( ) QBTS_x  ( ) AAPL_old          ← เลือก Chain 1 คลิก (ซ่อนเมื่อมี chain เดียว)
AAPL · Live     [สด] อัปเดต 14:05 UTC · 3 นาทีที่แล้ว · chain AAPL_new     [⟳ รีเฟรช]
วัน (UTC) [2026-08-02 ▾]  แสดง 3 จาก 6 แถว      ← ตัวกรองวัน ใช้ร่วมทั้งสองแท็บ
(คำเตือน: PAPER · engine เขียน ledger ผิด · broker fee PENDING)
[ข้อมูล] [กราฟ]
  ข้อมูล: การ์ด 5 metric → ตาราง 17 คอลัมน์ (สวิตช์ ดูที่มา) → Order audit → ▸ Integrity E1–E8 → ▸ State pointer
  กราฟ:  Rₙ / Aₙ / Eₙ ของ chain ตามวัน → Eₙ ผลรวมทุกตัว ตามเวลา
```

- **อ่าน Firebase ครั้งเดียวต่อการโหลดหน้า** (4 node) แล้วส่ง snapshot เข้า `st.fragment`: สลับ Chain / แท็บ / วัน /
  สวิตช์ / เปิด Integrity = rerun เฉพาะส่วนนี้บน snapshot เดิม ไม่อ่าน Firebase ซ้ำและไม่คำนวณซ้ำ (ผลคำนวณ memo บน snapshot)
- **รีเฟรช**: ปุ่มมุมขวา = อ่าน Firebase ใหม่ทั้ง 4 node — หน้าไม่รีเฟรชเอง (ไม่มี timer) ชี้เมาส์ที่ปุ่มเห็นเวลาที่ดึงข้อมูลล่าสุด
- **สถานะ**: สด = มีแถว/`updated_at` ใหม่ภายใน 2 slot (ความยาว slot อ่านจากระยะห่างแถวท้าย ๆ ของ chain, ไม่มีใช้ 15 นาที) ·
  ค้าง = นานกว่านั้น พร้อมเหตุผล "ตลาดปิด" เมื่ออยู่นอก จ–ศ 09:30–16:00 เวลา New York (ไม่มีปฏิทินวันหยุด จึงเป็นการประมาณ) ·
  ผิดพลาด = โหลดข้อมูลไม่ได้ หรือ System health มีรายการ ACTIVE
- **Chain ใน URL**: `?chain=<chain_key>` เปิด chain นั้นตรง ๆ (แชร์ลิงก์ได้) ค่าที่ไม่มีอยู่จริงถูกเมินและลบจาก URL
  ค่าเริ่มต้นคือ chain ที่ `updated_at` ใน state pointer ล่าสุด
- **ข้อมูล/กราฟ** รันเฉพาะแท็บที่เปิด · **Integrity E1–E8** คำนวณเมื่อเปิด expander เท่านั้น (chain v3 ที่ PASS เยอะใช้เวลา
  O(n²) — ราว 7 วินาทีที่ 500 แถว และ 28 วินาทีที่ 1,040 แถว ในการวัดของ PR นี้) แล้วจำผลไว้จนกว่าจะกดรีเฟรช
- **ไม่ล่มทั้งหน้า**: อ่าน `webull_lego_rows` / `webull_lego_state` ไม่ได้ = กรอบแดง + ปุ่มรีเฟรช (อีก 3 แท็บใช้ได้ตามปกติ);
  `webull_lego_order_audit` / `webull_lego_warnings` อ่านไม่ได้ = คำเตือนแล้วแสดงส่วนที่เหลือ; ช่องที่เป็น null แสดง "—"
- State pointer แสดงเฉพาะ chain ที่เลือก (ค่าซ้อนแสดงเป็น JSON)

## ดูที่มาของตัวเลขในตาราง 17 คอลัมน์

ในแท็บ Live Dashboard ชี้เมาส์ (หรือกด Tab) ที่ตัวเลขคอลัมน์ Rₙ, ΔAₙ, Aₙ, Eₙ เพื่อดูสูตรพร้อมแทนค่าจริงของแถวนั้น เช่น P_acted มาจากแถว act ไหน และเหตุผลที่แถว pass แช่แข็ง ตารางปัด 2 ตำแหน่ง ส่วน tooltip แสดง 4 ตำแหน่งเพื่อตรวจทาน ปิดสวิตช์ **ดูที่มา** เหนือตารางเพื่อกลับไปใช้ตารางแบบเรียงได้

### แถวแรกของ chain (n = 0) เริ่มจาก 0

ที่ n = 0: Rₙ = FIX_C × ln(P₀ / P₀) = 0 และ ΔAₙ = FIX_C × (P₀ / P₀ − 1) = 0 จึง Aₙ = Eₙ = 0 — fill แรกมี slippage (quote → fill) แต่ไม่นับเป็นกำไร/ขาดทุน
และ P_acted ของ act ถัดไปคือ P₀ เหมือน chain ที่แถวแรกไม่มี fill (act แรกเทียบ P₀) ตารางแถวแรกจึงเป็น `0.00` ทั้งสี่คอลัมน์ และ tooltip แสดงสูตรแทนค่า เช่น `1,500.0000 × (10.1900 / 10.1900 − 1)`

ถ้า DB ของ chain นั้นบันทึก ΔA₀ ≠ 0 จาก slippage ของ fill แรกไว้ (พบใน chain ที่เริ่มด้วย LEAPS) dashboard แสดงแบบเริ่มจาก 0:
หัก ΔA₀ ที่ DB บันทึกออกจาก Aₙ/Eₙ ของแถวถัดไป และคิด ΔAₙ ของ act ถัดไปใหม่จาก P₀ (DB เทียบราคา fill แรก) แล้วปรับ Aₙ/Eₙ หลังจากนั้นตามผลรวมใหม่
ตัวเลขทุกแถวจึงเท่ากับ chain เดียวกันที่แถวแรกเป็น PASS ที่ P₀ (ไม่มี fill)
หน้าไม่ขึ้นป้ายแจ้งเรื่องนี้ (ปิดแล้ว) — **ไม่แก้ DB**: ชี้เมาส์ที่ตัวเลขเพื่อดูค่าที่ DB บันทึกและจำนวนที่ตัดออก และ Integrity check ด้านล่างยังตรวจค่าที่ DB บันทึกจริง
เมื่อ backend แก้ให้ fill แรกเป็น funding (ΔA₀ = 0) กฎนี้จะไม่มีผลเอง รายละเอียดใน [docs/PERSISTED_LEDGER_AUDIT_20260916.md](docs/PERSISTED_LEDGER_AUDIT_20260916.md)

### LEAPS แทนหุ้น (`LEGO_LEAPS` ฝั่ง bot)

chain ที่ bot ใช้ LEAPS: คอลัมน์ 7 "จำนวนถือครอง (หุ้น)" = หุ้นจริง + LEAPS (หุ้นจำลอง, 1 สัญญา = 100) ตาราง 17 คอลัมน์ไม่เปลี่ยน ค่าแยกมาจาก field แบน `real_holdings` / `leaps_shares` (ต่อท้ายหลัง 17 คอลัมน์) — ชี้เมาส์ที่คอลัมน์ 7 เห็น "หุ้นจริง X + LEAPS Y = Z", SELL ได้ไม่เกินหุ้นจริง, แถวที่ LEAPS เปลี่ยน (`leaps_shares_changed_from`) และค่าหลัง fill; caption ใต้หัวตารางสรุปแถวล่าสุด. แถว `PASS_SELL_EXCEEDS_REAL` = ต้องขาย ≥ หุ้นจริง จึงไม่ส่ง order. chain ที่ไม่ใช้ LEAPS แสดงผลเหมือนเดิมทุกตัวอักษร

## ตัวกรองวัน (UTC) และ Eₙ ผลรวมทุกตัว

เปลี่ยนแค่การแสดงผล สูตรคำนวณเหมือนเดิมทุกอย่าง

**ตัวกรองวัน (UTC)**: selectbox "วัน (UTC)" อยู่ใต้หัวข้อของแท็บ Live Dashboard ใช้ร่วมทั้งแท็บ ข้อมูล และ กราฟ

- ค่าเริ่มต้นคือวันล่าสุดที่ chain มีแถว (ตัวแรกของรายการ) ไม่ใช่วันนี้ตามปฏิทิน เช่น ก่อนตลาด US เปิด (13:30 UTC = 20:30 น. เวลาไทย) จะเห็น session ล่าสุด
- ตัวเลือกสุดท้ายคือ "ทุกวัน (ทั้ง chain)"
- กลับไปวันล่าสุดเองเมื่อสลับ PROD/PAPER เปลี่ยน chain หรือมีวันใหม่ ส่วนวันที่เลือกเองยังค้างอยู่ระหว่างกด widget อื่นและสลับแท็บ
- มีผลกับกราฟ ตาราง 17 คอลัมน์ และ Order audit (order ผูกกับแถวด้วย `run_id` วันของ order จึงเป็นวันของแถวนั้น)
- Rₙ / ΔAₙ / Aₙ / Eₙ และ tooltip ยังคำนวณจากทั้ง chain ก่อนกรอง ตัวกรองแค่เลือกแถวที่แสดง: tooltip ของแถวแรกในวันยังอ้าง P_acted / Aₙ₋₁ จากวันก่อนได้ถูกต้อง
- metric, caption LEAPS, Integrity check และคำเตือน broker fee PENDING (money fence) ใช้ทั้ง chain เสมอ
  ถ้า fee ของ fill วันก่อนยัง PENDING คำเตือนก็ยังขึ้นตอนดูวันล่าสุด

**metric "Eₙ สะสม (USD) ผลรวมทุกตัว"**: การ์ดสุดท้ายในแท็บ ข้อมูล ข้าง "Eₙ สะสม (USD)" ซึ่งยังเป็นค่าของ chain ที่เลือก

- ผลบวก Eₙ ของ chain ล่าสุดของแต่ละหุ้น โดย Eₙ ของแต่ละตัวคือค่าที่ metric "Eₙ สะสม (USD)" แสดงเมื่อเลือก chain นั้น
- chain ล่าสุดของหุ้น = chain ที่ `updated_at` ใน state pointer ล่าสุด (ไม่มี state ใช้เวลาแถวล่าสุด) chain เก่าของหุ้นเดียวกัน เช่นหลังเปลี่ยน FIX_C / DIFF / DNA จึงไม่ถูกนับ
- หน้า PROD ไม่นับ chain PAPER (state pointer หรือแถวมี `paper = true`) ส่วนหน้า PAPER นับทุก chain ในฐานข้อมูล paper
- ชี้เมาส์ที่ไอคอน ? ข้างชื่อ metric เพื่อดูรายการแต่ละหุ้น สมการผลรวม และ chain ที่ไม่นับ
- ไม่มี chain ให้นับ หรือมี Eₙ ที่อ่านไม่ได้ จะแสดง "—"

**กราฟ "Eₙ ผลรวมทุกตัว ตามเวลา"**: อยู่ท้ายแท็บ กราฟ (`excess_total_timeline`)

- นับ chain ชุดเดียวกับ metric ผลรวม (ใช้ `_counted_chains` ร่วมกัน) และ Eₙ จากสูตรเดียวกัน ค่าปลายกราฟจึงเท่ากับ metric
- เส้นหนาคือผลรวม เส้นบางคือ Eₙ ของแต่ละหุ้น แกน x เป็นเวลา (UTC) มีปุ่ม 1D / 1W / 1M / ทั้งหมด และตาราง Eₙ ล่าสุดรายหุ้นใน expander
- Eₙ เป็นค่าสะสมอยู่แล้ว: ผลรวม ณ เวลา t = ผลบวก Eₙ ล่าสุดของแต่ละ chain ที่ ≤ t (ไม่ cumsum ซ้ำ) ก่อนแถวแรกของ chain นับเป็น 0
- ไม่ขึ้นกับตัวกรองวัน แถวที่เวลาอ่านไม่ได้ไม่อยู่ในกราฟนี้

## กราฟ (Plotly)

กราฟทุกจุดสร้างจาก `lego_charts.py` แสดงด้วย `st.plotly_chart(theme=None)` สีเลือกแยกสำหรับธีม light/dark
(ตามธีม Streamlit) ชี้เมาส์เห็นค่าทุกเส้น ณ จุดเดียวกันเป็น USD ลากเพื่อซูม ดับเบิลคลิกเพื่อรีเซ็ต และกดปุ่มกล้องเพื่อบันทึก PNG

- **Rₙ / Aₙ / Eₙ** (Live Dashboard ตามตัวกรองวัน และ Rebalancing 101): Rₙ เป็นเส้นประอ้างอิง, Aₙ มีจุดที่แถว act
  (Live: ΔAₙ ≠ 0, 101: gate 1; ซ่อนจุดเมื่อมี act เกิน 60 รอบ), Eₙ มีพื้นที่ใต้เส้น และมี label ค่าล่าสุดที่ปลายเส้น
- หุ้นเกิน 8 ตัวในกราฟผลรวม ตัวที่ |Eₙ| เล็กสุดถูกรวมเป็น "อื่น ๆ"
- เส้นที่มีเกิน 1,500 จุด (`MAX_LINE_POINTS`) วาดเฉพาะจุดตัวแทนที่ห่างเท่ากัน + จุดแรก/ท้าย + แถว act
  (`downsample_positions`) — ค่าที่วาดคือค่าจริงของแถวนั้น ตาราง/metric ไม่เปลี่ยน

## เชื่อม Firebase สำหรับ Live Dashboard

สร้าง `.streamlit/secrets.toml` เฉพาะในเครื่องหรือกำหนดค่าใน Streamlit Community
Cloud โดยห้าม commit ไฟล์ secret:

```toml
FIREBASE_SA_JSON = """{ ... service account JSON ... }"""
FIREBASE_DB_URL = "https://lego-firebase-prod.asia-southeast1.firebasedatabase.app"
```

service account ควรมีสิทธิ์อ่านข้อมูลเท่าที่จำเป็น แดชบอร์ดอ่าน path ต่อไปนี้ (ครั้งละ 4 node ต่อการโหลดหน้า/กดรีเฟรช):

- `webull_lego_rows`
- `webull_lego_state`
- `webull_lego_order_audit`
- `webull_lego_warnings`

## ทดสอบ

```powershell
python -m pip install -r requirements.txt pytest
python -m py_compile *.py
python -m pytest -q
```

แดชบอร์ดนี้ไม่ส่งคำสั่งซื้อขาย `READY_BUY` และ `READY_SELL` เป็น decision intent
ไม่ใช่หลักฐานว่า order ถูก fill แล้ว

