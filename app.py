import streamlit as st
import datetime
import anthropic
from io import BytesIO
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont

# フォント登録
pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
pdfmetrics.registerFont(UnicodeCIDFont("HeiseiMin-W3"))

ACTIVITY_OPTIONS = [
    "B型就労支援",
    "自由時間（休日）",
    "ホーム内で休養",
    "外出（自由外出）",
    "通院",
    "その他",
]
WEEKDAYS = ["月", "火", "水", "木", "金", "土", "日"]

# ホーム設定
HOME_CONFIG = {
    "ネクスト": {
        "title": "グループホーム　ネクスト　日報",
        "residents": ["細川隆希", "武長笑美", "中島皆奈美"],
        "empty_slots": [],
        "day_staff": "",
        "night_staff": "坂口・寺岡",
        "recorder": "坂口　寺岡",
        "color": "#3d5a4c",
        "badge_color": "#e8f5e9",
        "badge_border": "#a5d6a7",
        "badge_text": "#2e7d32",
        "check_color": "#4caf50",
        "drive_folder": "ネクスト日報",
        "file_prefix": "グループホームネクスト日報",
        "month_prefix": "N",
    },
    "アモーレ": {
        "title": "グループホーム　アモーレ 3号館　日報",
        "residents": ["館野真央", "小島勇人", "大塚蓮太", "大畑美奈"],
        "empty_slots": [],
        "day_staff": "",
        "night_staff": "伊藤・稲田",
        "recorder": "伊藤　稲田",
        "color": "#c45e1a",
        "badge_color": "#fff3e0",
        "badge_border": "#ffcc80",
        "badge_text": "#e65100",
        "check_color": "#ff8c00",
        "drive_folder": "アモーレ3号館 日報",
        "file_prefix": "グループホームアモーレ日報",
        "month_prefix": "A",
    },
}

DRIVE_BASE_STR = "/Users/maruyamashunya/Library/CloudStorage/GoogleDrive-nextinnovation.gpt@gmail.com/マイドライブ/グループホームフォルダ"


def load_plans():
    """個別支援計画（具体的到達目標・本人の役割・支援内容）を読む。
    計画には個人の健康情報が含まれるため、公開リポジトリには置かず
    Streamlit の Secrets（PLANS_JSON）か、git管理外の plans.json から読む。"""
    import json, os
    raw = ""
    try:
        raw = st.secrets.get("PLANS_JSON", "")
    except Exception:
        raw = ""
    if not raw and os.path.exists("plans.json"):
        raw = open("plans.json", encoding="utf-8").read()
    try:
        return json.loads(raw) if raw else {}
    except Exception:
        return {}


def plan_for(plans, name, date_obj):
    """その日付が支援期間に入っている計画を返す（無ければNone）"""
    d = date_obj.isoformat()
    for p in plans.get(name, []):
        if p["start"] <= d <= p["end"]:
            return p
    return None


def plan_words(p):
    if not p:
        return ""
    lines = [f"短期目標：{p.get('short','')}"]
    for i, g in enumerate(p["goals"], 1):
        lines.append(f"目標{i}：{g['goal']}")
        lines.append(f"　本人の役割：{g['role']}")
        for sp in g["support"]:
            lines.append(f"　支援内容：{sp}")
    return "\n".join(lines)


def generate_all_texts(residents_input, report_date=None):
    api_key = st.secrets.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        import os
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")

    client = anthropic.Anthropic(api_key=api_key)

    import hashlib

    plans = load_plans()
    results = []
    for r in residents_input:
        staff_words = (r.get("staff_words") or "").strip()
        plan = plan_for(plans, r["name"], report_date) if report_date else None

        # その日に取り上げる計画の支援内容を2つ選ぶ（日付と名前で毎日変わる）
        supports = [s for g in (plan or {}).get("goals", []) for s in g["support"]]
        focus = []
        if supports:
            seed = int(hashlib.md5(f"{r['name']}{report_date}".encode()).hexdigest(), 16)
            i = seed % len(supports)
            focus = [supports[i]]
            if len(supports) > 1:
                focus.append(supports[(i + 1 + seed // 7 % (len(supports) - 1)) % len(supports)])

        meal = "・".join(f"{t}{'○' if ok else '×'}" for t, ok in r["meal"].items())
        med = "・".join(f"{t}{'○' if ok else '×'}" for t, ok in r["med"].items())
        kk = r.get("koekake", True); ys = r.get("yousu", True)
        facts = (f"体調：{r['condition']}／昼間活動：{r['activity']}／食事：{meal}／服薬：{med}"
                 f"／声掛け：{'した' if kk else 'してない'}／様子確認：{'した' if ys else 'してない'}")

        prompt = f"""あなたはグループホームの日報の《本日の様子》を書く係です。
下の材料だけを使って、この利用者の本日の様子を100文字前後（80〜130文字）の1段落で書いてください。

材料
1. 画面で選んだ値：{facts}
2. 職員のメモ：{staff_words or "（なし）"}
3. 本日取り上げる個別支援計画の支援内容：
{chr(10).join("- " + f for f in focus) or "（なし）"}

書き方
- 職員のメモがあれば、その内容を必ず入れ、意味を変えない（一番大事な材料）
- 選んだ値（体調・昼間活動・食事・服薬）を自然に入れる。×があればその事を書く
- 計画の支援内容は、職員の関わりとして一般的な言い方で1つか2つ入れる。ただし
  ・声掛けが「した」の時だけ「声かけを行いました」と書ける。「してない」なら声かけをしたと書かない
  ・様子確認が「した」の時だけ「様子を確認しました／見守りました」と書ける。「してない」なら書かない
  ・両方「してない」なら、計画の支援を行ったとは書かない
- 作らない物：具体的な会話・発言、時刻や回数などの数字、メモに無い出来事や趣味の行動、メモに無い体調不良や気分
- 日中の作業所・在宅作業の中身は、見たように書かない（「〜に通所されました」程度にとどめる）
- 病名・診断名・医療機関名・担当者名は書かない
- 利用者は「ご本人」と書く。敬体（〜されました／〜行いました）
- 「穏やかに過ごされました」などの決まり文句だけで終わらせない

出す物：本文の1段落だけ（見出し・前置き不要）"""
        fallback = f"本日の体調は{r['condition']}で、{r['activity']}。" + (staff_words if staff_words else "")
        try:
            msg = client.messages.create(
                model="claude-opus-5-5",
                max_tokens=2048,
                messages=[{"role": "user", "content": prompt}],
            )
            # 考えた内容（thinking）ではなく、本文（text）だけを取り出す
            text = "".join(getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text").strip()
            text = text.replace("【本日の様子】", "").strip()
            note = "個別支援計画の支援内容から書いた部分があります。実際に行った支援か確認してください。" if focus else ""
            results.append({"text": text or fallback, "missing": note, "mapping": ""})
        except Exception as e:
            results.append({"text": fallback, "missing": f"文の自動生成に失敗しました（{e}）", "mapping": ""})

    return results


def _section(out, label):
    """AIの出力から【label】の中身を取り出す"""
    import re
    m = re.search(rf"【{label}】\s*(.*?)(?=\n【|\Z)", out, re.S)
    return m.group(1).strip() if m else ""


def find_repeated_sentences(texts, min_len=15):
    """同じ文が複数の利用者に並んでいないかを点検（資料 第1部4「守っている2つの線」）"""
    import re
    seen = {}
    for name, t in texts:
        for s in re.split(r"[。\n]", t):
            s = s.strip()
            if len(s) >= min_len:
                seen.setdefault(s, set()).add(name)
    return [(s, sorted(n)) for s, n in seen.items() if len(n) > 1]


def build_pdf(date_obj, weekday, cfg, residents_data, special):
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=15*mm,
        rightMargin=15*mm,
        topMargin=12*mm,
        bottomMargin=12*mm,
    )

    gothic = "HeiseiKakuGo-W5"
    theme = colors.HexColor(cfg["color"])
    check_col = colors.HexColor(cfg["check_color"])

    def style(size=10, bold=False, color=colors.black, align="LEFT"):
        return ParagraphStyle(
            "s",
            fontName=gothic,
            fontSize=size,
            textColor=color,
            alignment={"LEFT": 0, "CENTER": 1, "RIGHT": 2}[align],
            leading=size * 1.6,
            wordWrap="CJK",
        )

    story = []

    # ヘッダー
    date_str = f"{date_obj.year}/{date_obj.month}/{date_obj.day}（{weekday}）"
    staff_line = f"記録：{cfg['night_staff']}" if cfg.get("day_staff") == "" else f"日中：{cfg['day_staff']}　／　夜間：{cfg['night_staff']}"
    header_data = [[
        Paragraph(cfg["title"], style(13, bold=True, color=colors.white)),
        Paragraph(staff_line, style(9, color=colors.white, align="CENTER")),
        Paragraph(date_str, style(10, color=colors.white, align="RIGHT")),
    ]]
    header_table = Table(header_data, colWidths=[85*mm, 60*mm, 35*mm])
    header_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), theme),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (0, -1), 10),
        ("RIGHTPADDING", (-1, 0), (-1, -1), 8),
    ]))
    story.append(header_table)
    story.append(Spacer(1, 4))

    # 入所者カード（空スロット込み）
    slot_idx = 0
    resident_idx = 0
    total_slots = len(cfg["residents"]) + len(cfg["empty_slots"])

    for slot in range(total_slots):
        if slot in cfg["empty_slots"]:
            empty = Table([[Paragraph("（利用者なし）", style(9, color=colors.gray, align="CENTER"))]],
                          colWidths=[180*mm])
            empty.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fafafa")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#dddddd")),
                ("TOPPADDING", (0, 0), (-1, -1), 20),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 20),
            ]))
            story.append(empty)
            story.append(Spacer(1, 4))
            continue

        r = residents_data[resident_idx]
        resident_idx += 1

        def check_cell(ok):
            return Paragraph("○" if ok else "×",
                             style(10, color=check_col if ok else colors.HexColor("#cccccc"), align="CENTER"))

        m = r["meal"]
        med = r["med"]

        left_content = [
            [Paragraph(f"{r['name']}　さん", style(12, bold=True))],
            [Paragraph(r["condition"], style(9, color=colors.HexColor(cfg["badge_text"])))],
            [Table([
                [Paragraph("食事", style(8, color=colors.gray)),
                 check_cell(m["朝"]), Paragraph("朝", style(8, color=colors.gray)),
                 check_cell(m["昼"]), Paragraph("昼", style(8, color=colors.gray)),
                 check_cell(m["夕"]), Paragraph("夕", style(8, color=colors.gray))],
                [Paragraph("服薬", style(8, color=colors.gray)),
                 check_cell(med["朝"]), Paragraph("朝", style(8, color=colors.gray)),
                 check_cell(med["昼"]), Paragraph("昼", style(8, color=colors.gray)),
                 check_cell(med["夕"]), Paragraph("夕", style(8, color=colors.gray))],
                [Paragraph("声掛け", style(8, color=colors.gray)),
                 check_cell(r.get("koekake", True)),
                 Paragraph("した" if r.get("koekake", True) else "してない", style(8, color=colors.gray)), "", "", "", ""],
                [Paragraph("様子確認", style(8, color=colors.gray)),
                 check_cell(r.get("yousu", True)),
                 Paragraph("した" if r.get("yousu", True) else "してない", style(8, color=colors.gray)), "", "", "", ""],
            ], colWidths=[13*mm, 6*mm, 5*mm, 6*mm, 5*mm, 6*mm, 5*mm],
               rowHeights=[5*mm]*4,
               style=[("SPAN", (2, 2), (6, 2)), ("SPAN", (2, 3), (6, 3)),
                      ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                      ("VALIGN", (0, 0), (-1, -1), "MIDDLE")])],
            [Spacer(1, 4)],
            [Paragraph(f"昼間活動　{r['activity']}", style(8, color=colors.HexColor("#444444")))],
        ]

        left_table = Table([[row] for row in left_content], colWidths=[55*mm])
        left_table.setStyle(TableStyle([
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))

        right_header = Table([[
            Paragraph("本日の様子", style(8, color=colors.gray)),
            Paragraph(f"記：{r['recorder']}", style(8, color=colors.gray, align="RIGHT")),
        ]], colWidths=[50*mm, 60*mm])

        text = r.get("generated_text", "")
        right_content = Table([
            [right_header],
            [Paragraph(text, style(10))],
        ], colWidths=[120*mm])
        right_content.setStyle(TableStyle([
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))

        card_data = [[left_table, right_content]]
        card = Table(card_data, colWidths=[58*mm, 122*mm])
        card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#dddddd")),
            ("LINEBEFORE", (1, 0), (1, -1), 0.5, colors.HexColor("#eeeeee")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ("LEFTPADDING", (0, 0), (0, -1), 10),
            ("LEFTPADDING", (1, 0), (1, -1), 10),
            ("RIGHTPADDING", (-1, 0), (-1, -1), 10),
        ]))
        story.append(card)
        story.append(Spacer(1, 4))

    # 特記事項
    special_data = [
        [Paragraph("ホーム特記事項", style(8, color=colors.gray))],
        [Paragraph(special, style(10))],
    ]
    special_table = Table(special_data, colWidths=[180*mm])
    special_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#dddddd")),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
    ]))
    story.append(special_table)

    doc.build(story)
    buffer.seek(0)
    return buffer


# ── Streamlit UI ──────────────────────────────────────

st.set_page_config(page_title="グループホーム 日報作成", page_icon="📋", layout="centered")

# パスワード認証
if "authenticated" not in st.session_state:
    st.session_state["authenticated"] = False

if not st.session_state["authenticated"]:
    st.title("🔒 グループホーム　日報")
    pw = st.text_input("パスワードを入力してください", type="password")
    if st.button("ログイン", use_container_width=True):
        if pw == "346345":
            st.session_state["authenticated"] = True
            st.rerun()
        else:
            st.error("パスワードが違います")
    st.stop()

# ホーム選択
today = datetime.date.today()

st.markdown("### 🏠 ホームを選択してください")
col1, col2 = st.columns(2)
with col1:
    next_selected = st.session_state.get("home_name", "ネクスト") == "ネクスト"
    if st.button("🟢　ネクスト", use_container_width=True,
                 type="primary" if next_selected else "secondary"):
        st.session_state["home_name_select"] = "ネクスト"
        st.session_state.pop("generated", None)
        st.rerun()
with col2:
    amore_selected = st.session_state.get("home_name", "ネクスト") == "アモーレ"
    if st.button("🟠　アモーレ", use_container_width=True,
                 type="primary" if amore_selected else "secondary"):
        st.session_state["home_name_select"] = "アモーレ"
        st.session_state.pop("generated", None)
        st.rerun()

home_name = st.session_state.get("home_name_select", "ネクスト")
cfg = HOME_CONFIG[home_name]

st.markdown("---")
st.title(f"📋 {cfg['title']}")

# フォーム外で日付選択 — 変更を即時検知してリセット可能にする
report_date = st.date_input("日付", value=today, key=f"report_date_{home_name}")

# 日付またはホームが変わったら生成済み文章をリセット
_prev_date = st.session_state.get("report_date")
_prev_home = st.session_state.get("home_name")
if _prev_date is not None and (_prev_date != report_date or _prev_home != home_name):
    st.session_state.pop("generated", None)

st.markdown("---")

PLANS = load_plans()

with st.form(f"report_form_{home_name}"):
    residents_input = []
    for name in cfg["residents"]:
        st.subheader(f"👤 {name} さん")
        col1, col2 = st.columns(2)
        with col1:
            condition = st.selectbox("体調", ["良", "要観察", "不調"], key=f"cond_{home_name}_{name}")
            activity_default = 0 if report_date.weekday() < 5 else 1
            activity = st.selectbox("昼間活動", ACTIVITY_OPTIONS, index=activity_default, key=f"act_{home_name}_{name}")
            recorder = st.text_input("記録者", value=cfg["recorder"], key=f"rec_{home_name}_{name}")
        with col2:
            st.write("**食事**")
            mc1, mc2, mc3 = st.columns(3)
            meal_m = mc1.checkbox("朝", value=True, key=f"mm_{home_name}_{name}")
            meal_n = mc2.checkbox("昼", value=True, key=f"mn_{home_name}_{name}")
            meal_e = mc3.checkbox("夕", value=True, key=f"me_{home_name}_{name}")
            st.write("**服薬**")
            dc1, dc2, dc3 = st.columns(3)
            # 夕のみデフォルトONの利用者
            med_eve_only = ["小島勇人", "大塚蓮太"]
            med_default_m = name not in med_eve_only
            med_default_n = name not in med_eve_only
            med_m = dc1.checkbox("朝 ", value=med_default_m, key=f"dm_{home_name}_{name}")
            med_n = dc2.checkbox("昼 ", value=med_default_n, key=f"dn_{home_name}_{name}")
            med_e = dc3.checkbox("夕 ", value=True, key=f"de_{home_name}_{name}")
            koekake = st.radio("**声掛け**", ["した", "してない"], index=0, horizontal=True, key=f"kk_{home_name}_{name}")
            yousu = st.radio("**様子確認**", ["した", "してない"], index=0, horizontal=True, key=f"ys_{home_name}_{name}")

        _plan = plan_for(PLANS, name, report_date)
        if _plan:
            with st.expander(f"📄 個別支援計画（{_plan['start']}〜{_plan['end']}）の支援内容を見る"):
                for g in _plan["goals"]:
                    st.markdown(f"**{g['goal']}**")
                    for sp in g["support"]:
                        st.markdown(f"- {sp}")
        else:
            st.caption("この日付の個別支援計画は登録されていません")

        staff_words = st.text_area(
            "職員のメモ（任意・空欄でも自動で作成します）",
            value="",
            height=90,
            placeholder="例：帰宅後、作業所で褒められたと嬉しそうに話された。夕食は半分残した。21時に就寝の声かけ。",
            key=f"words_{home_name}_{name}",
        )

        residents_input.append({
            "name": name,
            "condition": condition,
            "activity": activity,
            "recorder": recorder,
            "meal": {"朝": meal_m, "昼": meal_n, "夕": meal_e},
            "med": {"朝": med_m, "昼": med_n, "夕": med_e},
            "koekake": koekake == "した",
            "yousu": yousu == "した",
            "staff_words": staff_words,
        })
        st.markdown("---")

    special = st.text_area("ホーム特記事項", value="特になし。", height=80, key=f"special_{home_name}")
    submitted = st.form_submit_button("✨ 日報を生成してPDFダウンロード", use_container_width=True, type="primary")

if submitted:
    weekday = WEEKDAYS[report_date.weekday()]
    with st.spinner("個別支援計画をもとに日報の文を作成しています..."):
        results = generate_all_texts(residents_input, report_date)
        for r, res in zip(residents_input, results):
            r["generated_text"] = res["text"]
            r["missing"] = res["missing"]
            r["mapping"] = res["mapping"]
    st.session_state["gen_id"] = st.session_state.get("gen_id", 0) + 1
    st.session_state["generated"] = residents_input
    st.session_state["report_date"] = report_date
    st.session_state["special"] = special
    st.session_state["home_name"] = home_name

if "generated" in st.session_state and st.session_state.get("home_name") == home_name:
    st.success("生成完了！文章を確認・編集してからPDFをダウンロードしてください。")

    gen_id = st.session_state.get("gen_id", 0)
    edited_residents = []
    for r in st.session_state["generated"]:
        edited_text = st.text_area(
            f"{r['name']} さん　本日の様子",
            value=r["generated_text"],
            height=120,
            key=f"edit_{home_name}_{r['name']}_{gen_id}",
        )
        if r.get("missing"):
            st.warning(f"足りない事：{r['missing']}")
        if r.get("mapping"):
            with st.expander("職員の言葉との対応を見る"):
                st.markdown(r["mapping"])
        r_copy = dict(r)
        r_copy["generated_text"] = edited_text
        edited_residents.append(r_copy)

    # 点検：同じ文が複数の利用者に並んでいないか
    repeats = find_repeated_sentences([(r["name"], r["generated_text"]) for r in edited_residents])
    for s, names in repeats:
        st.error(f"同じ文が複数の方に入っています（{'・'.join(names)}）：「{s}」")

    report_date = st.session_state["report_date"]
    weekday = WEEKDAYS[report_date.weekday()]
    special = st.session_state["special"]
    cfg = HOME_CONFIG[home_name]

    pdf_buf = build_pdf(report_date, weekday, cfg, edited_residents, special)

    filename = f"{cfg['file_prefix']} - {report_date.year}年{report_date.month}月{report_date.day}日.pdf"
    st.download_button(
        label="📥 PDFをダウンロード",
        data=pdf_buf,
        file_name=filename,
        mime="application/pdf",
        use_container_width=True,
    )
