# -*- coding: utf-8 -*-
"""
🚤 ボートレース プロ展開シミュレーター PHASE 3 PRO Complete
========================================================================================
🎓 ぼーとだいがくせい｜全機能統合・コース別攻め成功率・最大24点対応・My予想AI採点チェッカー搭載版

【搭載機能一覧】
1. [⚔️ コース別の攻め方 ＆ 決まり手成功率（2Cまくり率/差し率、3〜6Cまくり/まくり差し/差し/展開待ち率）]
   ・各コース(1C〜6C)ごとの「逃げ率・差し率・まくり率・まくり差し率・展開待ち連対率」を選手データから自動算出＆手動調整可能。
   ・当日の風向・風速・潮位・ST差・カド位置を加味した「コース別 1M攻め方＆リアルタイム成功率マトリクス」を表示。
2. [🎯 推奨買い目点数を4点〜最大24点まで大幅拡充（6点上限を完全撤廃）]
   ・パターンA（イン逃げ：最大20通り）とパターンB（イン逃げ以外：最大30通り）の全組み合わせを確率順に生成。
   ・4点 / 6点 / 8点 / 10点 / 12点 / 14点 / 16点 / 18点 / 20点 / 24点（＋任意の自由点数入力）に完全対応。
3. [🧐 自分の予想を入力してAIが100点満点で採点・スジ診断する「My予想AI評価チェッカー」]
   ・自分の買い目（単発 `1-2-3` やフォーメーション `1-23-2345`、ボタン選択）と想定展開を入力すると、
     AIが「総合ランク(S〜D)・100点満点スコア」「1点ごとのスジ整合性＆推定確率」「抜けている危険な死角買い目（抜け目警告）」を即座に診断！
4. [🏆 G1以上はG1限定成績のみ適用 ＆ 🟦イン逃げ vs 🟥イン逃げ以外の2パターン予想 ＆ 💰note/X収益化出力]
"""

from concurrent.futures import ThreadPoolExecutor
import datetime
import json
import os
import re
import subprocess
import sys
import unicodedata

# ---------------------------------------------------------
# 0. 自動ライブラリ導入（requirements.txt が無くてもエラーにならない安全装置）
# ---------------------------------------------------------
try:
    from bs4 import BeautifulSoup
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
except ModuleNotFoundError:
    _pkg_dir = "/tmp/boatrace_pkgs"
    os.makedirs(_pkg_dir, exist_ok=True)
    if _pkg_dir not in sys.path:
        sys.path.insert(0, _pkg_dir)
    try:
        from bs4 import BeautifulSoup
        import requests
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry
    except ModuleNotFoundError:
        subprocess.check_call(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--target",
                _pkg_dir,
                "--quiet",
                "beautifulsoup4",
                "requests",
                "urllib3",
            ]
        )
        from bs4 import BeautifulSoup
        import requests
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry

import streamlit as st
import streamlit.components.v1 as components

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    )
}

VENUE_LIST = [
    ("01", "01 桐生"), ("02", "02 戸田"), ("03", "03 江戸川"), ("04", "04 平和島"),
    ("05", "05 多摩川"), ("06", "06 浜名湖"), ("07", "07 蒲郡"), ("08", "08 常滑"),
    ("09", "09 津"), ("10", "10 三国"), ("11", "11 びわこ"), ("12", "12 住之江"),
    ("13", "13 尼崎"), ("14", "14 鳴門"), ("15", "15 丸亀"), ("16", "16 児島"),
    ("17", "17 宮島"), ("18", "18 徳山"), ("19", "19 下関"), ("20", "20 若松"),
    ("21", "21 芦屋"), ("22", "22 福岡"), ("23", "23 唐津"), ("24", "24 大村"),
]


def make_official_session() -> requests.Session:
    retry = Retry(
        total=2,
        connect=2,
        read=2,
        status=2,
        backoff_factor=0.35,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
    )
    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=6, pool_maxsize=6, max_retries=retry)
    session.mount("https://", adapter)
    session.headers.update(HEADERS)
    return session


def normalize_text(value: str) -> str:
    return unicodedata.normalize("NFKC", value or "").strip()


@st.cache_data(ttl=180, show_spinner=False)
def get_active_venues_for_date(hd: str):
    url = f"https://www.boatrace.jp/owpc/pc/race/index?hd={hd}"
    try:
        session = make_official_session()
        r = session.get(url, timeout=(4, 10))
        r.encoding = "utf-8"
        codes = sorted(set(re.findall(r"jcd=(\d{2})", r.text)))
        name_map = dict(VENUE_LIST)
        return [name_map.get(c, c) for c in codes if c in name_map]
    except Exception:
        return []


def parse_odds3t_from_html(html_text: str) -> tuple[dict, list[int]]:
    """公式odds3t HTMLから全120通りオッズ（1,000倍超カンマ付き万舟含む）と欠場号艇を高精度抽出"""
    odds_map = {}
    absent_cols = []
    if not html_text:
        return odds_map, absent_cols
    soup_odds = BeautifulSoup(html_text, "html.parser")
    odds_cells = [normalize_text(td.get_text(strip=True)) for td in soup_odds.select("td.oddsPoint")]
    if len(odds_cells) != 120:
        # フォールバック：テーブル本体からオッズ表記セルを再走査
        odds_cells = [
            normalize_text(td.get_text(strip=True))
            for td in soup_odds.select("div.table1 tbody.is-p3-0 td.oddsPoint, table td.oddsPoint")
        ]
    if len(odds_cells) == 120:
        for col in range(6):
            fst = col + 1
            col_vals = [odds_cells[row * 6 + col] for row in range(20)]
            if all("欠場" in v for v in col_vals):
                absent_cols.append(fst)
            idx_v = 0
            for snd in range(1, 7):
                if snd == fst:
                    continue
                for trd in range(1, 7):
                    if trd == fst or trd == snd:
                        continue
                    raw_val = col_vals[idx_v]
                    idx_v += 1
                    clean_val = raw_val.replace(",", "").replace("倍", "").strip()
                    if re.fullmatch(r"\d+(?:\.\d+)?", clean_val):
                        fval = float(clean_val)
                        if fval > 0:
                            odds_map[f"{fst}-{snd}-{trd}"] = fval
    return odds_map, absent_cols


def fetch_odds3t_with_retry(session, hd: str, jcd: str, rno: int, initial_html: str = "") -> tuple[dict, list[int]]:
    """初回HTMLパースに失敗または空の場合、最大2回リトライして確実に3連単オッズを取得する"""
    if initial_html:
        omap, acols = parse_odds3t_from_html(initial_html)
        if omap:
            return omap, acols
    odds_url = f"https://www.boatrace.jp/owpc/pc/race/odds3t?rno={rno}&jcd={jcd}&hd={hd}"
    for attempt in range(2):
        try:
            res = session.get(odds_url, timeout=(5, 12))
            res.encoding = "utf-8"
            if res.status_code == 200 and res.text:
                omap, acols = parse_odds3t_from_html(res.text)
                if omap or "データがありません" in res.text or "発売前" in res.text:
                    return omap, acols
        except Exception:
            pass
    return {}, []


def fetch_latest_odds_only(hd: str, jcd: str, rno: int) -> dict:
    """出走表設定を保ったまま、公式の最新3連単オッズ(全120通り・万舟カンマ対応・リトライ付)と確定配当を再取得する"""
    odds_map = {}
    absent_cols = []
    settled_info = None
    session = make_official_session()
    try:
        odds_map, absent_cols = fetch_odds3t_with_retry(session, hd, jcd, rno)
    except Exception:
        pass

    try:
        rres_url = f"https://www.boatrace.jp/owpc/pc/race/raceresult?rno={rno}&jcd={jcd}&hd={hd}"
        res_rres = session.get(rres_url, timeout=(4, 10))
        res_rres.encoding = "utf-8"
        soup_rres = BeautifulSoup(res_rres.text, "html.parser")
        rres_txt = normalize_text(soup_rres.get_text(" ", strip=True))
        if "データがありません" not in rres_txt:
            pay_spans = [
                int(re.sub(r"[^\d]", "", sp.get_text()))
                for sp in soup_rres.select("span.is-payout1")
                if re.sub(r"[^\d]", "", sp.get_text())
            ]
            if pay_spans:
                settled_info = {"payout3t": pay_spans[0]}
    except Exception:
        pass

    vals = list(odds_map.values())
    odds_meta = {
        "count": len(odds_map),
        "minOdds": min(vals) if vals else None,
        "maxOdds": max(vals) if vals else None,
        "isLive": len(odds_map) >= 10,
    }
    return {"odds3t": odds_map, "absentBoats": absent_cols, "oddsMeta": odds_meta, "settledResult": settled_info}


def detect_race_grade_from_soup(soup: BeautifulSoup) -> tuple[str, str]:
    """公式ページのヘッダークラス（大文字小文字両対応）・タイトルからグレード(SG/PG1/G1/G2/G3/ippan)と大会名を抽出"""
    heading = soup.select_one("div.heading2_title")
    title_text = ""
    cls_lower = ""
    if heading:
        h2 = heading.select_one("h2")
        title_text = normalize_text(h2.get_text(" ", strip=True) if h2 else heading.get_text(" ", strip=True))
        cls_lower = " ".join(heading.get("class", [])).lower()

    sg_keywords = (
        "クラシック", "オールスター", "グランドチャンピオン", "オーシャンカップ",
        "メモリアル", "ダービー", "チャレンジカップ", "グランプリ"
    )
    pg1_keywords = (
        "プレミアムg1", "マスターズチャンピオン", "レディースチャンピオン",
        "ヤングダービー", "クイーンズクライマックス", "スピードクイーン", "バトルチャンピオントーナメント"
    )
    g1_keywords = ("周年記念", "地区選手権", "高松宮記念", "ダイヤモンドカップ", "太閤賞", "トーキョー・ベイ・カップ", "センプルカップ")
    g3_keywords = ("オールレディース", "企業杯", "ウエスタンヤング", "イースタンヤング")

    t_low = title_text.lower()
    if "is-sg" in cls_lower or re.search(r"\bsg\b", t_low) or any(k in title_text for k in sg_keywords):
        return "SG", title_text
    if "is-g1a" in cls_lower or "is-pg1" in cls_lower or "pg1" in t_low or any(k in t_low or k in title_text for k in pg1_keywords):
        return "PG1", title_text
    if "is-g1b" in cls_lower or "is-g1" in cls_lower or re.search(r"\bg1\b|\bgi\b|g[1iⅠ]", t_low) or any(k in title_text for k in g1_keywords):
        return "G1", title_text
    if "is-g2" in cls_lower or re.search(r"\bg2\b|\bgii\b|g[2Ⅱ]", t_low) or "レディースオールスター" in title_text or "モーターボート大賞" in title_text:
        return "G2", title_text
    if "is-g3" in cls_lower or re.search(r"\bg3\b|\bgiii\b|g[3Ⅲ]", t_low) or any(k in title_text for k in g3_keywords):
        return "G3", title_text
    return "ippan", title_text


def detect_race_day_from_soup(soup: BeautifulSoup) -> tuple[int, str]:
    """公式ページの開催日タブ(ul.tab2_tabs li.is-active2 等)から開催日目(1〜6)とラベル(初日〜最終日)を自動抽出"""
    def parse_day_text(txt: str):
        t = normalize_text(txt)
        if "最終日" in t:
            tab_cnt = len(soup.select("ul.tab2_tabs li"))
            return (7, "最終日(7日目)") if tab_cnt >= 7 else (6, "最終日")
        if "初日" in t:
            return 1, "初日"
        m = re.search(r"([1-7])日目", t)
        if m:
            d = int(m.group(1))
            return min(7, max(1, d)), f"{d}日目"
        return None

    for sel in (
        "ul.tab2_tabs li.is-active2",
        "ul.tab2_tabs li.is-active",
        "div.tab2 li.is-active2",
        "div.tab2 li.is-active",
        "span.tab2_inner",
    ):
        for el in soup.select(sel):
            parsed = parse_day_text(el.get_text(" ", strip=True))
            if parsed:
                return parsed

    header_txt = normalize_text(" ".join(el.get_text(" ", strip=True) for el in soup.select("div.heading2, h3.title16_titleDetail__add2020")))
    parsed = parse_day_text(header_txt)
    if parsed:
        return parsed
    if "優勝戦" in header_txt and "準優勝戦" not in header_txt:
        return 6, "最終日"
    if "準優勝戦" in header_txt:
        return 5, "5日目"
    return 4, "4日目"


def _parallel_fetch_urls(urls: dict[str, str], timeout=(6, 15), primary_key: str = "") -> dict[str, tuple[int, str]]:
    """共有Keep-Aliveセッションで並列高速取得（失敗時は主ページのみ自動リトライ）"""
    session = make_official_session()

    def _one(kv):
        k, u = kv
        try:
            r = session.get(u, timeout=timeout)
            r.encoding = "utf-8"
            return k, (r.status_code, r.text)
        except Exception as e:
            return k, (0, f"{type(e).__name__}: {e}")

    out = {}
    with ThreadPoolExecutor(max_workers=min(3, max(1, len(urls)))) as ex:
        for k, res in ex.map(_one, urls.items()):
            out[k] = res

    if primary_key and primary_key in urls and out.get(primary_key, (0, ""))[0] != 200:
        try:
            r = make_official_session().get(urls[primary_key], timeout=(8, 18))
            r.encoding = "utf-8"
            out[primary_key] = (r.status_code, r.text)
        except Exception as e:
            out[primary_key] = (0, f"{type(e).__name__}: {e}")
    return out


def estimate_g1_stats(boat_no: int, grade: str, win_rate: float, local_win: float, bi_rate: float, tri_rate: float, avg_st: float):
    """一般戦混じりの通算成績から、G1以上(記念・SG/PG1/G1)限定の推定成績を算出"""
    grade_factor = 0.92 if grade == "A1" else (0.80 if grade == "A2" else 0.70)
    if win_rate >= 7.50:
        g1_win = round(max(5.20, (win_rate - 7.00) * 1.15 + 6.45) * (1.0 if grade == "A1" else 0.88), 2)
    elif win_rate >= 6.50:
        g1_win = round(max(4.60, (win_rate - 6.50) * 1.10 + 5.35) * grade_factor / 0.92, 2)
    else:
        g1_win = round(max(3.80, win_rate * 0.78 * grade_factor), 2)

    g1_local = round(max(3.80, g1_win + (local_win - win_rate) * 0.75), 2)
    g1_skill_ratio = max(0.45, min(1.45, g1_win / 6.30))
    g1_base_1st_map = {1: 62.0, 2: 16.5, 3: 15.0, 4: 13.5, 5: 7.5, 6: 3.5}
    g1_c_win = round(min(88.0, max(1.5, g1_base_1st_map[boat_no] * g1_skill_ratio)), 1)
    g1_c_tri = round(min(90.0, max(15.0, (tri_rate * 0.86) + (4 - boat_no) * 4.2)), 1)
    g1_st = round(max(0.09, min(0.22, avg_st - (0.01 if grade == "A1" else 0.0))), 2)
    return g1_win, g1_local, g1_c_win, g1_c_tri, g1_st


def estimate_course_attack_rates(boat_no: int, win_rate: float, bi_rate: float, tri_rate: float, avg_st: float):
    """
    コース別の攻め方ごとの基本成功率（％）を算出：
    ・sashiRate: 差し成功率(%)（例：2コース差し率、3〜6コース最内差し率）
    ・makuriRate: まくり成功率(%)（例：2コースジカまくり率、3・4コースまくり率）
    ・makurisashiRate: まくり差し成功率(%)（例：3・4・5コースまくり差し率）
    ・waitRentaiRate: 展開待ちからの2・3着連対率(%)
    """
    skill = max(0.55, min(1.45, win_rate / 6.10))
    st_boost = max(0.75, min(1.35, (0.17 - avg_st) * 8.0 + 1.0))

    base_sashi = {1: 3.5, 2: 14.2, 3: 3.8, 4: 3.2, 5: 1.6, 6: 1.0}[boat_no]
    base_makuri = {1: 68.0, 2: 5.4, 3: 8.2, 4: 7.8, 5: 2.4, 6: 1.0}[boat_no]
    base_ms = {1: 0.5, 2: 1.2, 3: 7.2, 4: 6.4, 5: 6.8, 6: 2.6}[boat_no]
    base_wait = {1: 18.0, 2: 46.0, 3: 44.0, 4: 45.0, 5: 42.0, 6: 31.0}[boat_no]

    sashi_r = round(min(45.0, max(0.5, base_sashi * skill)), 1)
    makuri_r = round(min(92.0 if boat_no == 1 else 38.0, max(0.5, base_makuri * skill * (1.0 if boat_no == 1 else st_boost))), 1)
    ms_r = round(min(38.0, max(0.5, base_ms * skill * st_boost)), 1)
    wait_r = round(min(85.0, max(12.0, base_wait * (0.65 + (tri_rate / 140.0)))), 1)
    return sashi_r, makuri_r, ms_r, wait_r


def fetch_race_data_from_official(hd: str, jcd: str, rno: int) -> dict:
    racelist_url = f"https://www.boatrace.jp/owpc/pc/race/racelist?rno={rno}&jcd={jcd}&hd={hd}"
    beforeinfo_url = f"https://www.boatrace.jp/owpc/pc/race/beforeinfo?rno={rno}&jcd={jcd}&hd={hd}"

    data = {
        "status": "ok",
        "meta": {
            "hd": hd,
            "jcd": jcd,
            "rno": rno,
            "raceGrade": "ippan",
            "raceTitle": "",
            "raceDay": 4,
            "raceDayLabel": "4日目",
            "beforeInfo": {
                "pageLoaded": False,
                "exhibitionTimeCount": 0,
                "tiltCount": 0,
                "windSpeedAvailable": False,
                "waveAvailable": False,
            },
        },
        "warnings": [],
        "env": {"windDir": "head", "windSpeed": None, "wave": None, "tide": "mid"},
        "courseOrder": [1, 2, 3, 4, 5, 6],
        "boats": {},
    }

    try:
        session = make_official_session()
        odds_url = f"https://www.boatrace.jp/owpc/pc/race/odds3t?rno={rno}&jcd={jcd}&hd={hd}"
        fetched_pages = _parallel_fetch_urls(
            {"racelist": racelist_url, "beforeinfo": beforeinfo_url, "odds3t": odds_url},
            timeout=(6, 15),
            primary_key="racelist",
        )
        list_status, list_text = fetched_pages.get("racelist", (0, ""))
        if list_status != 200:
            err_detail = f"HTTP {list_status}" if list_status else f"通信タイムアウト/接続エラー: {list_text[:120]}"
            return {"status": "error", "message": f"⚠️ 出走表の取得に失敗しました ({err_detail})。もう一度押すと再取得できます。"}
        class _FastResp:
            def __init__(self, status_code, text):
                self.status_code = status_code
                self.text = text
                self.encoding = "utf-8"
            def raise_for_status(self):
                if self.status_code != 200:
                    raise RuntimeError(f"HTTP {self.status_code}")
        res_list = _FastResp(list_status, list_text)
        soup_list = BeautifulSoup(res_list.text, "html.parser")

        race_grade, race_title = detect_race_grade_from_soup(soup_list)
        race_day, race_day_label = detect_race_day_from_soup(soup_list)
        data["meta"]["raceGrade"] = race_grade
        data["meta"]["raceTitle"] = race_title
        data["meta"]["raceDay"] = race_day
        data["meta"]["raceDayLabel"] = race_day_label

        tbodies = soup_list.select("div.table1 table tbody")
        boat_tbodies = [
            tb for tb in tbodies if re.search(r"\d{4}\s*/\s*(?:A1|A2|B1|B2)", tb.get_text())
        ]

        if len(boat_tbodies) < 6:
            active_list = get_active_venues_for_date(hd)
            active_hint = f"（{hd} の開催場: {', '.join(active_list)}）" if active_list else ""
            return {
                "status": "error",
                "message": (
                    f"指定されたレース（日付:{hd} / 場コード:{jcd} / {rno}R）の"
                    f"出走表を6艇分確認できませんでした。{active_hint}"
                ),
            }

        for idx, tbody in enumerate(boat_tbodies[:6]):
            first_cell = tbody.find("td")
            boat_no_text = normalize_text(first_cell.get_text(" ", strip=True) if first_cell else "")
            boat_no = int(boat_no_text) if re.fullmatch(r"[1-6]", boat_no_text) else (idx + 1)
            boat_key = str(boat_no)

            full_text = normalize_text(tbody.get_text(" ", strip=True))
            tbody_cls = " ".join(tbody.get("class") or [])
            is_absent = ("is-miss" in tbody_cls) or bool(tbody.select_one(".is-miss")) or ("欠場" in full_text)

            toban_m = re.search(r"(\d{4})\s*/\s*(A1|A2|B1|B2)", full_text)
            toban = toban_m.group(1) if toban_m else "0000"
            grade = toban_m.group(2) if toban_m else "B1"

            name = ""
            name_tag = tbody.select_one("div.is-fs18")
            if name_tag:
                name = re.sub(r"[\s\u3000]+", " ", name_tag.get_text(" ", strip=True)).strip()
            if not name:
                for profile_link in tbody.select("a[href*='toban=']"):
                    cand = re.sub(r"[\s\u3000]+", " ", profile_link.get_text(" ", strip=True)).strip()
                    if cand and not cand.isdigit():
                        name = cand
                        break
            if not name:
                name = f"{boat_no}号艇"

            f_m = re.search(r"F\s*([0-3])", full_text)
            f_count = int(f_m.group(1)) if f_m else 0

            w_m = re.search(r"(\d{2}\.\d)\s*kg", full_text, re.IGNORECASE)
            weight = float(w_m.group(1)) if w_m else 52.0

            stat_tds = tbody.select("td.is-lineH2")

            def get_floats(td_el):
                return [float(x) for x in re.findall(r"\d+\.\d+", td_el.get_text())] if td_el else []

            st_nums = get_floats(stat_tds[0]) if len(stat_tds) > 0 else []
            nat_nums = get_floats(stat_tds[1]) if len(stat_tds) > 1 else []
            loc_nums = get_floats(stat_tds[2]) if len(stat_tds) > 2 else []
            mot_nums = get_floats(stat_tds[3]) if len(stat_tds) > 3 else []

            avg_st = st_nums[0] if len(st_nums) >= 1 else 0.16
            win_rate = nat_nums[0] if len(nat_nums) >= 1 else 5.50
            bi_rate = nat_nums[1] if len(nat_nums) >= 2 else 35.0
            tri_rate = nat_nums[2] if len(nat_nums) >= 3 else 50.0
            local_win = loc_nums[0] if (len(loc_nums) >= 1 and loc_nums[0] > 0) else win_rate
            motor_bi = mot_nums[0] if len(mot_nums) >= 1 else 35.0
            motor_tri = mot_nums[1] if len(mot_nums) >= 2 else 50.0

            series_sts = []
            for td in tbody.find_all("td"):
                t_str = normalize_text(td.get_text(strip=True))
                if re.fullmatch(r"F?0?\.\d{2}", t_str):
                    raw_num = t_str.replace("F", "")
                    val = float("0" + raw_num) if raw_num.startswith(".") else float(raw_num)
                    if t_str.startswith("F"):
                        val = max(0.05, 0.08 - val)
                    series_sts.append(val)
            series_st = round(sum(series_sts) / len(series_sts), 2) if series_sts else avg_st
            if len(series_sts) >= 2:
                _mean_s = sum(series_sts) / len(series_sts)
                series_st_std = round((sum((x - _mean_s) ** 2 for x in series_sts) / len(series_sts)) ** 0.5, 3)
            else:
                series_st_std = None

            skill_ratio = max(0.55, min(1.45, win_rate / 6.20))
            base_1st_map = {1: 68.0, 2: 18.0, 3: 16.0, 4: 14.0, 5: 8.0, 6: 4.0}
            base_c_win = round(min(92.0, max(2.0, base_1st_map[boat_no] * skill_ratio)), 1)
            base_c_tri = round(min(94.0, max(20.0, tri_rate + (4 - boat_no) * 4.5)), 1)
            nigashi_val = round(min(82.0, max(35.0, 50.0 + (bi_rate - 35.0) * 0.45)), 1) if boat_no == 2 else 0.0

            g1_win, g1_local, g1_c_win, g1_c_tri, g1_st = estimate_g1_stats(
                boat_no, grade, win_rate, local_win, bi_rate, tri_rate, avg_st
            )
            sashi_r, makuri_r, ms_r, wait_r = estimate_course_attack_rates(
                boat_no, win_rate, bi_rate, tri_rate, avg_st
            )

            data["boats"][boat_key] = {
                "id": boat_no,
                "isAbsent": is_absent,
                "toban": toban,
                "name": name,
                "grade": grade,
                "fCount": f_count,
                "weight": weight,
                "winRate": win_rate,
                "biRate": bi_rate,
                "triRate": tri_rate,
                "localWin": local_win,
                "g1WinRate": g1_win,
                "g1LocalWin": g1_local,
                "g1CourseWin": g1_c_win,
                "g1CourseTri": g1_c_tri,
                "g1AvgSt": g1_st,
                "sashiRate": sashi_r,
                "makuriRate": makuri_r,
                "makurisashiRate": ms_r,
                "waitRentaiRate": wait_r,
                "motorBi": motor_bi,
                "motorTri": motor_tri,
                "avgSt": avg_st,
                "seriesSt": series_st,
                "seriesStCount": len(series_sts),
                "seriesStStd": series_st_std,
                "exSt": None,
                "seriesScore": int(min(95, max(45, win_rate * 11))),
                "courseWin": base_c_win,
                "courseTri": base_c_tri,
                "nigashi": nigashi_val,
                "nigashiTri": base_c_tri,
                "parts": "none",
                "tilt": -0.5,
                "exTime": 6.80,
                "exTimeRank": 3,
                "oriTimeRank": 0,
                "visSlit": 0,
                "visTurn": 0,
                "manualTactic": "auto",
            }

        # 2. 直前情報ページの取得
        try:
            bef_status, bef_text = fetched_pages.get("beforeinfo", (0, ""))
            res_before = _FastResp(bef_status, bef_text)
            res_before.raise_for_status()
            soup_before = BeautifulSoup(res_before.text, "html.parser")

            ex_times = {}
            tilt_count = 0

            for tb_idx, tbody in enumerate(soup_before.select("div.table1 table tbody.is-fs12")):
                first_row = tbody.find("tr")
                if not first_row:
                    continue
                cells = first_row.find_all("td", recursive=False)
                if not cells:
                    continue
                raw_b_key = normalize_text(cells[0].get_text(" ", strip=True))
                b_key = raw_b_key if re.fullmatch(r"[1-6]", raw_b_key) else str(tb_idx + 1)
                if b_key not in data["boats"]:
                    continue
                bef_tbody_txt = normalize_text(tbody.get_text(" ", strip=True))
                bef_tbody_cls = " ".join(tbody.get("class") or [])
                if ("is-miss" in bef_tbody_cls) or bool(tbody.select_one(".is-miss")) or ("欠場" in bef_tbody_txt):
                    data["boats"][b_key]["isAbsent"] = True
                    continue
                if len(cells) < 6:
                    continue

                b_name_cell = normalize_text(cells[2].get_text(" ", strip=True))
                if b_name_cell and "号艇" in data["boats"][b_key]["name"]:
                    data["boats"][b_key]["name"] = b_name_cell

                w_cell = normalize_text(cells[3].get_text(" ", strip=True))
                w_match = re.search(r"(\d{2}\.\d)", w_cell)
                if w_match:
                    data["boats"][b_key]["weight"] = float(w_match.group(1))

                ex_text = normalize_text(cells[4].get_text(" ", strip=True))
                ex_match = re.search(r"(?<!\d)[67]\.\d{2}(?!\d)", ex_text)
                if ex_match:
                    ex_val = float(ex_match.group(0))
                    ex_times[b_key] = ex_val
                    data["boats"][b_key]["exTime"] = ex_val

                tilt_text = normalize_text(cells[5].get_text(" ", strip=True)).replace("＋", "+").replace("−", "-")
                if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", tilt_text):
                    data["boats"][b_key]["tilt"] = float(tilt_text)
                    tilt_count += 1

                parts_txt = " ".join([li.get_text(strip=True) for li in tbody.select("ul li")])
                if "リング" in parts_txt:
                    data["boats"][b_key]["parts"] = "ring"
                elif "電気" in parts_txt:
                    data["boats"][b_key]["parts"] = "elec"
                elif "ボデー" in parts_txt:
                    data["boats"][b_key]["parts"] = "body"
                elif "シャフト" in parts_txt:
                    data["boats"][b_key]["parts"] = "shaft"

            if ex_times:
                for rank, (b_key, _) in enumerate(sorted(ex_times.items(), key=lambda x: x[1]), start=1):
                    data["boats"][b_key]["exTimeRank"] = 1 if rank == 1 else (2 if rank == 2 else (3 if rank <= 4 else 5))

            detected_order = []
            for box in soup_before.select("div.table1_boatImage1"):
                n_el = box.select_one(".table1_boatImage1Number")
                t_el = box.select_one(".table1_boatImage1Time")
                if n_el:
                    b_str = normalize_text(n_el.get_text(strip=True))
                    if re.fullmatch(r"[1-6]", b_str):
                        b_num = int(b_str)
                        detected_order.append(b_num)
                        if t_el and b_str in data["boats"]:
                            raw_t = normalize_text(t_el.get_text(strip=True)).replace("F", "").replace("L", "")
                            if re.fullmatch(r"\.?\d{2}", raw_t):
                                st_val = float("0" + raw_t) if raw_t.startswith(".") else float(raw_t)
                                data["boats"][b_str]["exSt"] = st_val

            # 展示タイムまたはスタート展示に一部艇が欠けている場合も欠場として補完検知
            if 3 <= len(ex_times) < 6:
                for bk in ("1", "2", "3", "4", "5", "6"):
                    if bk in data["boats"] and bk not in ex_times:
                        data["boats"][bk]["isAbsent"] = True
            if 3 <= len(detected_order) < 6:
                for bnum in range(1, 7):
                    if bnum not in detected_order and str(bnum) in data["boats"]:
                        data["boats"][str(bnum)]["isAbsent"] = True
                # 欠場艇を末尾へ置いた6要素の進入配列を生成
                missing_boats = [bnum for bnum in range(1, 7) if bnum not in detected_order]
                data["courseOrder"] = detected_order + missing_boats
            elif len(detected_order) == 6:
                data["courseOrder"] = detected_order

            w_text = normalize_text(soup_before.get_text(" ", strip=True))
            wind_m = re.search(r"風速\s*(\d+)\s*m", w_text)
            wave_m = re.search(r"波高\s*(\d+)\s*cm", w_text)
            if wind_m:
                data["env"]["windSpeed"] = int(wind_m.group(1))
            if wave_m:
                data["env"]["wave"] = int(wave_m.group(1))
            data["env"]["stabilizer"] = ("安定板" in bef_text)
            data["env"]["shortenedLaps"] = ("周回短縮" in bef_text or "2周レース" in bef_text or "２周" in bef_text)
            data["absentBoats"] = [int(k) for k, v in data["boats"].items() if v.get("isAbsent")]

            data["meta"]["beforeInfo"] = {
                "pageLoaded": True,
                "exhibitionTimeCount": len(ex_times),
                "tiltCount": tilt_count,
                "windSpeedAvailable": wind_m is not None,
                "waveAvailable": wave_m is not None,
            }
            active_boat_cnt = 6 - len(data["absentBoats"])
            if len(ex_times) < active_boat_cnt:
                data["warnings"].append("展示タイム未公開（出走表データを反映済み）")
        except Exception as e:
            data["warnings"].append(f"直前情報補足: {e}")

        # 3. 3連単リアルタイムオッズ(odds3t) ＆ 確定配当(raceresult) の自動取得
        data["odds3t"] = {}
        data["settledResult"] = None
        try:
            odds_status, odds_text = fetched_pages.get("odds3t", (0, ""))
            init_html = odds_text if odds_status == 200 else ""
            omap, absent_cols = fetch_odds3t_with_retry(session, hd, jcd, rno, initial_html=init_html)
            data["odds3t"] = omap
            for col_b in absent_cols:
                if str(col_b) in data["boats"]:
                    data["boats"][str(col_b)]["isAbsent"] = True
            data["absentBoats"] = [int(k) for k, v in data["boats"].items() if v.get("isAbsent")]
            ovals = list(omap.values())
            data["meta"]["oddsMeta"] = {
                "count": len(omap),
                "minOdds": min(ovals) if ovals else None,
                "maxOdds": max(ovals) if ovals else None,
                "isLive": len(omap) >= 10,
            }
        except Exception:
            pass

        try:
            if data["odds3t"]:
                raise StopIteration()
            rres_url = f"https://www.boatrace.jp/owpc/pc/race/raceresult?rno={rno}&jcd={jcd}&hd={hd}"
            res_rres = session.get(rres_url, timeout=(3, 6))
            res_rres.encoding = "utf-8"
            soup_rres = BeautifulSoup(res_rres.text, "html.parser")
            rres_txt = normalize_text(soup_rres.get_text(" ", strip=True))
            if "データがありません" not in rres_txt:
                pay_spans = [
                    int(re.sub(r"[^\d]", "", sp.get_text()))
                    for sp in soup_rres.select("span.is-payout1")
                    if re.sub(r"[^\d]", "", sp.get_text())
                ]
                if pay_spans:
                    data["settledResult"] = {"payout3t": pay_spans[0]}
        except Exception:
            pass

        return data
    except Exception as e:
        return {"status": "error", "message": f"公式データの取得・解析に失敗しました: {e}"}


# ---------------------------------------------------------
# 全バージョンの機能を統合した HTML/CSS/JS テンプレート
# ---------------------------------------------------------

def fetch_race_result_for_review(hd: str, jcd: str, rno: int) -> dict:
    """BOAT RACE公式(raceresult + beforeinfo)からサーバー直結で確定結果・配当・本番ST・展示情報を取得"""
    venue_map = dict(VENUE_LIST)
    venue_label = venue_map.get(jcd, "04 平和島")
    venue_name = venue_label.split(" ", 1)[1] if " " in venue_label else venue_label

    res_url = f"https://www.boatrace.jp/owpc/pc/race/raceresult?rno={rno}&jcd={jcd}&hd={hd}"
    bef_url = f"https://www.boatrace.jp/owpc/pc/race/beforeinfo?rno={rno}&jcd={jcd}&hd={hd}"

    boats = {
        str(b): {
            "name": f"{b}号艇",
            "course": b,
            "preSt": 0.16,
            "actualSt": 0.16,
            "exTime": 6.80,
            "rank": b,
        }
        for b in range(1, 7)
    }

    fetched_rev = _parallel_fetch_urls({"raceresult": res_url, "beforeinfo": bef_url}, timeout=(6, 15), primary_key="raceresult")
    r_status, r_text = fetched_rev.get("raceresult", (0, ""))
    if r_status != 200:
        err_detail = f"HTTP {r_status}" if r_status else f"通信タイムアウト/接続エラー: {r_text[:120]}"
        return {"status": "error", "message": f"⚠️ 公式結果ページの取得に失敗しました ({err_detail})。もう一度押すと再取得できます。"}

    soup_res = BeautifulSoup(r_text, "html.parser")
    full_text = normalize_text(soup_res.get_text(" ", strip=True))
    if "データがありません" in full_text or "レース中止" in full_text:
        return {"status": "error", "message": f"⚠️ {hd} {venue_name} {rno}R は結果未確定・中止または非開催です。"}

    # 直前情報(beforeinfo)から展示タイム・展示ST・選手名を取得（並列取得済み）
    try:
        b_status, b_text = fetched_rev.get("beforeinfo", (0, ""))
        if b_status == 200:
            soup_bef = BeautifulSoup(b_text, "html.parser")
            for tb in soup_bef.select("div.table1 table tbody.is-fs12"):
                tr = tb.select_one("tr")
                if not tr:
                    continue
                tds = tr.select("td")
                if len(tds) >= 5:
                    b_txt = normalize_text(tds[0].get_text())
                    if re.fullmatch(r"[1-6]", b_txt):
                        nm = re.sub(r"\s+", " ", normalize_text(tds[2].get_text(" ", strip=True)))
                        ex_m = re.search(r"[67]\.\d{2}", normalize_text(tds[4].get_text()))
                        if nm:
                            boats[b_txt]["name"] = nm
                        if ex_m:
                            boats[b_txt]["exTime"] = float(ex_m.group(0))
            for box in soup_bef.select("div.table1_boatImage1"):
                n_el = box.select_one(".table1_boatImage1Number")
                t_el = box.select_one(".table1_boatImage1Time")
                if n_el and t_el:
                    b_txt = normalize_text(n_el.get_text())
                    if b_txt in boats:
                        raw_st = re.sub(r"[FL]", "", normalize_text(t_el.get_text()))
                        st_m = re.search(r"0?\.\d{2}", raw_st)
                        if st_m:
                            s_val = st_m.group(0)
                            boats[b_txt]["preSt"] = float("0" + s_val if s_val.startswith(".") else s_val)
    except Exception:
        pass

    # 1. 着順・選手名解析 (NFKC正規化で全角数字「１〜６」にも完全対応)
    finish_orders = []
    seen_boats = set()
    for tr in soup_res.select("div.table1 table tbody tr"):
        tds = [normalize_text(td.get_text(" ", strip=True)) for td in tr.select("td")]
        if len(tds) >= 3 and re.fullmatch(r"[1-6]", tds[1]):
            b_str = tds[1]
            rk_str = tds[0]
            if re.fullmatch(r"[1-6]", rk_str):
                rk = int(rk_str)
                if b_str not in seen_boats:
                    seen_boats.add(b_str)
                    finish_orders.append((rk, int(b_str)))
                    boats[b_str]["rank"] = rk
                    nm_parts = [p for p in tds[2].split() if not re.fullmatch(r"\d{4}", p)]
                    if nm_parts:
                        boats[b_str]["name"] = " ".join(nm_parts)
            elif rk_str in ("F", "L", "S", "K", "転", "落", "沈", "不", "失", "妨") and b_str not in seen_boats:
                seen_boats.add(b_str)
                boats[b_str]["rank"] = 6
                nm_parts = [p for p in tds[2].split() if not re.fullmatch(r"\d{4}", p)]
                if nm_parts:
                    boats[b_str]["name"] = " ".join(nm_parts)

    finish_orders.sort(key=lambda x: x[0])
    finish = [b for _, b in finish_orders[:3]]
    if len(finish) < 3:
        return {"status": "error", "message": f"⚠️ {hd} {venue_name} {rno}R の着順データが見つかりませんでした（未確定の可能性があります）。"}

    # 2. 本番進入コース・本番ST解析
    for idx, box in enumerate(soup_res.select("div.table1_boatImage1")):
        n_el = box.select_one(".table1_boatImage1Number")
        t_el = box.select_one(".table1_boatImage1Time")
        if n_el:
            b_txt = normalize_text(n_el.get_text())
            if b_txt in boats:
                boats[b_txt]["course"] = idx + 1
                if t_el:
                    raw_st = re.sub(r"[FL]", "", normalize_text(t_el.get_text()))
                    st_m = re.search(r"0?\.\d{2}", raw_st)
                    if st_m:
                        s_val = st_m.group(0)
                        boats[b_txt]["actualSt"] = float("0" + s_val if s_val.startswith(".") else s_val)

    # 3. 決まり手解析（決まり手テーブル優先、なければ全文フォールバック）
    kimarite_text = ""
    for tbl in soup_res.select("div.table1 table"):
        th_txt = normalize_text(tbl.get_text(" ", strip=True))
        if "決まり手" in th_txt:
            td_el = tbl.select_one("tbody td")
            if td_el:
                kimarite_text = normalize_text(td_el.get_text(" ", strip=True))
                break
    k_src = kimarite_text or full_text
    if "まくり差し" in k_src:
        kimarite = "makurisashi"
    elif "まくり" in k_src:
        kimarite = "makuri"
    elif "差し" in k_src:
        kimarite = "sashi"
    elif "抜き" in k_src:
        kimarite = "nuki"
    elif "恵まれ" in k_src:
        kimarite = "megumare"
    else:
        kimarite = "nige"

    # 4. 払戻金（3連単・2連単・人気）解析
    payout_3t = 0
    payout_2t = 0
    payout_pop = 0

    for tb in soup_res.select("div.table1 table tbody"):
        tb_txt = normalize_text(tb.get_text(" ", strip=True))
        if tb_txt.startswith("3連単"):
            p_el = tb.select_one("span.is-payout1")
            if p_el:
                digits = re.sub(r"[^\d]", "", p_el.get_text())
                if digits:
                    payout_3t = int(digits)
            # 人気順（最初のtrの末尾td）
            first_tr = tb.select_one("tr")
            if first_tr:
                tds_p = [normalize_text(td.get_text(" ", strip=True)) for td in first_tr.select("td")]
                for cell in reversed(tds_p):
                    if re.fullmatch(r"\d{1,3}", cell):
                        payout_pop = int(cell)
                        break
        elif tb_txt.startswith("2連単"):
            p_el = tb.select_one("span.is-payout1")
            if p_el:
                digits = re.sub(r"[^\d]", "", p_el.get_text())
                if digits:
                    payout_2t = int(digits)

    if payout_3t == 0:
        pay_spans = [
            int(re.sub(r"[^\d]", "", sp.get_text()))
            for sp in soup_res.select("span.is-payout1")
            if re.sub(r"[^\d]", "", sp.get_text())
        ]
        if pay_spans:
            payout_3t = pay_spans[0]
    if payout_2t == 0:
        m2 = re.search(r"2連単[\s\S]{1,80}?¥\s*([\d,]+)", full_text)
        if m2:
            payout_2t = int(m2.group(1).replace(",", ""))
    if payout_pop == 0:
        pop_m = re.search(r"3連単[\s\S]{1,80}?¥\s*[\d,]+\s+(\d{1,3})\b", full_text)
        if pop_m:
            payout_pop = int(pop_m.group(1))

    # 5. 風速解析
    wind_speed = None
    wind_el = soup_res.select_one(".weather1_bodyUnit.is-wind .weather1_bodyUnitLabelData")
    if wind_el:
        wm = re.search(r"(\d+)", normalize_text(wind_el.get_text()))
        if wm:
            wind_speed = int(wm.group(1))
    if wind_speed is None:
        wm = re.search(r"風速\s*(\d+)\s*m", full_text)
        if wm:
            wind_speed = int(wm.group(1))

    race_grade_code, race_title = detect_race_grade_from_soup(soup_res)
    grade_label = "一般" if race_grade_code == "ippan" else race_grade_code
    series_name = race_title if race_title else f"{hd[:4]}/{hd[4:6]} {venue_name}節"
    date_iso = f"{hd[:4]}-{hd[4:6]}-{hd[6:8]}" if len(hd) == 8 else hd
    return {
        "status": "ok",
        "meta": {
            "hd": hd,
            "dateIso": date_iso,
            "jcd": jcd,
            "venueName": venue_name,
            "rno": rno,
            "grade": grade_label,
            "seriesName": series_name,
        },
        "finish": finish,
        "kimarite": kimarite,
        "payout3t": payout_3t,
        "payout2t": payout_2t,
        "payoutPop": payout_pop,
        "windSpeed": wind_speed,
        "boats": boats,
    }


ULTIMATE_HTML_TEMPLATE = r"""<!doctype html>
<html lang="ja">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>BOAT RACE 展開予想シミュレーター PHASE 3 PRO Complete</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <style>
      body { background: #0b1120; color: #f8fafc; font-family: sans-serif; margin: 0; }
      .boat-1 { background: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; }
      .boat-2 { background: #1e293b; color: #ffffff; border: 1px solid #64748b; }
      .boat-3 { background: #ef4444; color: #ffffff; }
      .boat-4 { background: #3b82f6; color: #ffffff; }
      .boat-5 { background: #eab308; color: #0f172a; }
      .boat-6 { background: #22c55e; color: #ffffff; }
      input[type="number"], select, input[type="date"], input[type="text"] {
        background: #1e293b; border: 1px solid #334155; color: #f8fafc;
        border-radius: 0.35rem; padding: 0.2rem 0.35rem; font-size: 0.78rem;
      }
      input[type="range"] { accent-color: #38bdf8; }
      .tactic-select {
        background: #31102f !important; border: 1px solid #ec4899 !important;
        color: #fbcfe8 !important; font-weight: bold;
      }
      .slit-lane {
        position: relative; height: 38px; border-bottom: 1px dashed #334155;
        display: flex; align-items: center;
      }
      .kado-line { border-top: 2px dashed #f43f5e !important; }
    </style>
  </head>
  <body class="pb-12">
    <!-- Top Sticky Navigation Bar -->
    <header class="sticky top-0 z-30 bg-slate-900/95 border-b border-slate-800 px-3 py-2 shadow-lg backdrop-blur">
      <div class="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <span class="bg-sky-500 text-slate-950 font-black px-2 py-0.5 rounded text-xs">PHASE 3 PRO Complete</span>
          <h1 class="text-sm md:text-base font-bold text-white">
            🎓 ぼーとだいがくせい｜ボートレース展開シミュレーター PHASE 2 PRO
          </h1>
          <span id="g1ActiveHeaderBadge" class="hidden text-[11px] font-black bg-amber-500 text-slate-950 px-2 py-0.5 rounded shadow">
            🏆 G1以上限定成績 適用中
          </span>
          <span id="fetchStatus" class="text-[11px] font-bold text-emerald-300 ml-1"></span>
        </div>

        <div class="flex flex-wrap items-center gap-1.5 text-xs">
          <button onclick="resetAllTactics()" class="bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 px-2.5 py-1 rounded">
            🎯 戦法リセット
          </button>
          <a href="https://x.com/Boatrace__daisu" target="_blank" rel="noopener" class="bg-slate-950 hover:bg-slate-800 text-white border border-slate-700 px-2 py-1 rounded font-bold">
            𝕏 @Boatrace__daisu
          </a>
          <a href="https://note.com/boatrace__daisu" target="_blank" rel="noopener" class="bg-emerald-950 hover:bg-emerald-900 text-emerald-300 border border-emerald-700/50 px-2 py-1 rounded font-bold">
            📓 note
          </a>
        </div>
      </div>
    </header>

    <main class="max-w-7xl mx-auto px-3 pt-3 space-y-3">
      <!-- 🧠 振り返りデータの蓄積状況 ＆ シミュレーター自動学習フィードバックパネル -->
      <section id="learningStatusSection" class="bg-slate-900 border-2 border-amber-500/50 rounded-xl p-3 space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <span class="bg-amber-400 text-slate-950 font-black px-2 py-0.5 rounded text-xs">🧠 蓄積学習エンジン</span>
            <h2 class="text-xs font-bold text-amber-300">振り返りデータの蓄積ステータス ＆ シミュレーター自動補正</h2>
            <span id="learnedCountBadge" class="text-[11px] font-mono bg-slate-800 text-emerald-300 px-2 py-0.5 rounded border border-emerald-600/40">蓄積: 0レース (未反映)</span>
          </div>
          <div class="flex flex-wrap items-center gap-1.5 text-xs">
            <button onclick="document.getElementById('quickReviewBox').classList.toggle('hidden')" class="bg-teal-500 hover:bg-teal-400 text-slate-950 font-black px-2.5 py-1 rounded shadow">
              ➕ この場でレース結果を10秒蓄積
            </button>
            <button onclick="applyLearnedFeedbackParams(true)" class="bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold px-2.5 py-1 rounded shadow">
              🔄 蓄積データを再読込・適用
            </button>
            <button onclick="exportLearningDBToJson()" class="bg-sky-600 hover:bg-sky-500 text-white font-bold px-2.5 py-1 rounded shadow" title="蓄積した全レース履歴と学習補正データをJSONファイルとして保存します（スマホ・PC間の引き継ぎやバックアップに最適）">
              📤 学習DB保存(JSON)
            </button>
            <button onclick="document.getElementById('importLearningFileInput').click()" class="bg-indigo-600 hover:bg-indigo-500 text-white font-bold px-2.5 py-1 rounded shadow" title="保存した学習DB(JSONファイル)を読み込んで復元・合算します">
              📥 学習DB読込
            </button>
            <input type="file" id="importLearningFileInput" accept=".json,application/json" class="hidden" onchange="importLearningDBFromFile(event)" />
            <button onclick="resetLearnedFeedback()" class="bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 px-2 py-1 rounded">
              補正オフ(初期値)
            </button>
          </div>
        </div>
        <!-- 🏆 3層（節ごと・レース場ごと・全体）適用スコープ切替バー -->
        <div class="flex flex-wrap items-center gap-2 bg-slate-950/90 border border-indigo-500/40 rounded-lg px-2.5 py-1.5 text-xs">
          <span class="font-bold text-indigo-300 text-[11px]">🎯 学習データの適用単位:</span>
          <select id="learnedScopeMode" onchange="applyLearnedFeedbackParams(false)" class="font-bold text-amber-200">
            <option value="blend" selected>⚖️ 3層ブレンド（節50%＋場30%＋全体20%）</option>
            <option value="series">🏆 節ごと適用（選択した節の傾向をそのまま反映）</option>
            <option value="venue">🏟️ レース場ごと適用（現在の場の蓄積傾向）</option>
            <option value="global">🌐 全体適用（全蓄積レースのベース傾向）</option>
          </select>
          <span class="font-bold text-teal-300 text-[11px] ml-1">適用する節:</span>
          <select id="learnedSeriesSelect" onchange="applyLearnedFeedbackParams(false)" class="font-bold text-indigo-200 max-w-[280px]">
            <option value="">（蓄積された節なし）</option>
          </select>
          <span id="learnedLayerCounts" class="text-[10px] font-mono text-slate-400 ml-auto">🌐全体:0R ｜ 🏟️場:0R ｜ 🏆節:0R</span>
        </div>
        <div id="learningDetailBar" class="text-[11px] text-slate-300 bg-slate-950/80 border border-slate-800 rounded-lg px-3 py-1.5 leading-relaxed">
          💡 「🔬 結果振り返りサイト」で保存したレース履歴、または右上の「➕ この場でレース結果を10秒蓄積」で登録した確定結果（1Mの攻め方・道中逆転有無）が自動的にここに蓄積され、会場ごとのイン/まくり/差し/展開待ち補正と4大重み付けスライダーを自動進化させます。
        </div>

        <!-- ➕ シミュレーター画面から直接10秒で結果を蓄積できるクイック振り返りフォーム -->
        <div id="quickReviewBox" class="hidden bg-slate-950 border border-teal-500/40 rounded-lg p-2.5 space-y-2 text-xs">
          <div class="flex items-center justify-between border-b border-slate-800 pb-1">
            <span class="font-bold text-teal-300">🏁 レース結果クイック蓄積（保存すると即座に学習DBへ加算＆予想ロジックが進化します）</span>
            <button onclick="document.getElementById('quickReviewBox').classList.add('hidden')" class="text-slate-400 hover:text-white">✕ 閉じる</button>
          </div>
          <div class="flex flex-wrap items-center gap-2 bg-slate-900/80 border border-indigo-500/30 rounded px-2 py-1">
            <label for="q_seriesName" class="text-[10px] font-bold text-indigo-300 whitespace-nowrap">🏆 節名（節ごと蓄積キー）</label>
            <input type="text" id="q_seriesName" placeholder="例: SGチャレンジカップ / 2026年11月一般戦（空欄なら当月・場名で自動登録）" class="flex-1 min-w-[200px] text-xs font-bold text-indigo-100" />
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-6 gap-2">
            <div>
              <label class="block text-[10px] text-slate-400">確定 1-2-3着</label>
              <div class="flex gap-1">
                <select id="q_fin1" class="w-1/3 font-bold text-amber-300"><option value="1" selected>1</option><option value="2">2</option><option value="3">3</option><option value="4">4</option><option value="5">5</option><option value="6">6</option></select>
                <select id="q_fin2" class="w-1/3 font-bold"><option value="1">1</option><option value="2" selected>2</option><option value="3">3</option><option value="4">4</option><option value="5">5</option><option value="6">6</option></select>
                <select id="q_fin3" class="w-1/3 font-bold"><option value="1">1</option><option value="2">2</option><option value="3">3</option><option value="4" selected>4</option><option value="5">5</option><option value="6">6</option></select>
              </div>
            </div>
            <div>
              <label class="block text-[10px] text-slate-400">決まり手</label>
              <select id="q_kimarite" class="w-full font-bold text-rose-300">
                <option value="nige">🛡️ 逃げ</option><option value="sashi">📐 差し</option>
                <option value="makuri" selected>🔥 まくり</option><option value="makurisashi">⚡ まくり差し</option><option value="nuki">🌀 抜き(道中逆転)</option>
              </select>
            </div>
            <div>
              <label class="block text-[10px] text-slate-400">1Mの実際の攻防(トリガー)</label>
              <select id="q_m1pat" class="w-full font-bold text-amber-200">
                <option value="clean_in">🛡️ イン完璧先マイ</option>
                <option value="in_flow">🌊 イン先マイ膨らみ</option>
                <option value="c2_sashi_atk">📐 2C差し切り</option>
                <option value="c2_makuri_atk">🔥 2Cジカまくり</option>
                <option value="center_makuri_atk" selected>🔥 3・4C絞りまくり仕掛け</option>
                <option value="center_nosqueeze_atk">🌊 3・4C絞らないまくり(ツケマイ)</option>
                <option value="center_ms_atk">⚡ 3・4Cまくり差し</option>
                <option value="outer_ms_atk">⚡ 5・6C外からまくり差し</option>
                <option value="clash_wait">💥 1Mやり合い→展開待ち浮上</option>
              </select>
            </div>
            <div>
              <label class="block text-[10px] text-slate-400">道中(2M以降)の逆転</label>
              <select id="q_dochu" class="w-full font-bold text-sky-200">
                <option value="none" selected>✅ 道中逆転なし(1M通り)</option>
                <option value="overtake_1st">🔄 1着が道中逆転(抜き)</option>
                <option value="overtake_2nd">🔄 2着が道中逆転(競り)</option>
                <option value="overtake_3rd">🔄 3着が道中追い上げ逆転</option>
              </select>
            </div>
            <div>
              <label class="block text-[10px] text-slate-400">道中逆転の要因</label>
              <select id="q_reason" class="w-full font-bold text-emerald-200">
                <option value="none" selected>ー (1Mスジ通り)</option>
                <option value="turn_power">⚙️ 出足・回り足(機力)差</option>
                <option value="2m_mistake">🌊 2Mツケマイ失敗・流れ</option>
                <option value="racer_skill">🎓 選手の道中さばき差</option>
              </select>
            </div>
            <div class="flex items-end">
              <button onclick="saveQuickReviewFromSimulator()" class="w-full bg-teal-400 hover:bg-teal-300 text-slate-950 font-black py-1.5 rounded shadow">
                💾 蓄積DBに追加して学習
              </button>
            </div>
          </div>
          <div id="quickSaveToast" class="hidden text-[11px] font-bold text-emerald-200 bg-emerald-950/80 border border-emerald-500/60 rounded px-2.5 py-1"></div>
          <div id="quickAccumulatedList" class="text-[11px] text-slate-300 pt-1 border-t border-slate-800 max-h-[120px] overflow-y-auto space-y-1"></div>
        </div>
      </section>

      <!-- Phase 3: 19項目ON/OFF・手動重みスライダーを廃止し、実測データ主導＋ベイズ縮小学習へ一本化 -->

      <!-- パネルC：テキスト / JSON コピペ取込 -->
      <section id="pasteImportBox" class="hidden bg-slate-900 border-2 border-emerald-500/40 rounded-xl p-3 space-y-2">
        <div class="flex items-center justify-between border-b border-slate-800 pb-1">
          <h2 class="text-xs font-bold text-emerald-300">📥 公式ページ全文コピペ または Colab出力JSONの一括取込</h2>
          <button onclick="document.getElementById('pasteImportBox').classList.add('hidden')" class="text-xs text-slate-400 hover:text-white">✕ 閉じる</button>
        </div>
        <textarea id="rawPasteTextarea" rows="4" placeholder="BOAT RACE公式の出走表・直前情報ページを全選択コピー(Ctrl+A → Ctrl+C)して貼り付けるか、JSONを貼り付けてください。" class="w-full bg-slate-950 border border-slate-700 rounded p-2 text-xs font-mono text-slate-200"></textarea>
        <div class="flex justify-end gap-2">
          <button onclick="applyRawPaste()" class="bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-black text-xs px-4 py-1.5 rounded shadow">⚡ 解析して6艇カードに反映する</button>
        </div>
      </section>

      <!-- ⑬ レースタイプバッジ ＆ ⑨ 荒れ指数コンテナ -->
      <div id="raceTypeBadgeContainer" class="mb-3"></div>

      <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <!-- 左カラム (7 cols): 環境設定・進入設定・6艇カード・コース別攻め成功率マトリクス -->
        <section class="lg:col-span-7 space-y-3">
          <!-- ① 環境＆グレードフィルター -->
          <div class="bg-slate-900 border border-slate-800 rounded-xl p-3 space-y-2">
            <div class="flex flex-wrap items-center justify-between gap-1 border-b border-slate-800 pb-1">
              <h2 class="text-xs font-bold text-sky-400">① レースグレード・開催日ウェイト ＆ 水面環境フィルター</h2>
              <span id="venueTraitBadge" class="text-[11px] bg-slate-800 text-amber-300 px-2 py-0.5 rounded"></span>
            </div>
            <div class="grid grid-cols-2 sm:grid-cols-8 gap-2 text-xs">
              <div>
                <label class="block text-slate-400 text-[10px]">レース場(24場)</label>
                <select id="venueSelect" onchange="onVenueChange()" class="w-full font-bold">
                  <option value="01">01 桐生</option><option value="02">02 戸田</option><option value="03">03 江戸川</option>
                  <option value="04" selected>04 平和島</option><option value="05">05 多摩川</option><option value="06">06 浜名湖</option>
                  <option value="07">07 蒲郡</option><option value="08">08 常滑</option><option value="09">09 津</option>
                  <option value="10">10 三国</option><option value="11">11 びわこ</option><option value="12">12 住之江</option>
                  <option value="13">13 尼崎</option><option value="14">14 鳴門</option><option value="15">15 丸亀</option>
                  <option value="16">16 児島</option><option value="17">17 宮島</option><option value="18">18 徳山</option>
                  <option value="19">19 下関</option><option value="20">20 若松</option><option value="21">21 芦屋</option>
                  <option value="22">22 福岡</option><option value="23">23 唐津</option><option value="24">24 大村</option>
                </select>
              </div>
              <div>
                <label class="block text-slate-400 text-[10px]">レース番号</label>
                <select id="raceNoSelect" onchange="runSimulation()" class="w-full font-bold text-amber-300">
                  <option value="1">1R</option><option value="2">2R</option><option value="3">3R</option><option value="4">4R</option>
                  <option value="5">5R</option><option value="6">6R</option><option value="7">7R</option><option value="8">8R</option>
                  <option value="9">9R</option><option value="10">10R</option><option value="11">11R</option><option value="12" selected>12R</option>
                </select>
              </div>
              <div>
                <label class="block text-amber-300 font-bold text-[10px]">🏆グレード(G1以上切替)</label>
                <select id="raceGradeSelect" onchange="onGradeChange()" class="w-full font-bold border-amber-500/60 text-amber-200">
                  <option value="ippan">一般戦</option>
                  <option value="G3">G3</option>
                  <option value="G2">G2</option>
                  <option value="G1" selected>🏆 G1 (G1以上成績のみ)</option>
                  <option value="PG1">👑 PG1 (G1以上成績のみ)</option>
                  <option value="SG">🔥 SG (G1以上成績のみ)</option>
                </select>
              </div>
              <div>
                <label class="block text-pink-300 font-bold text-[10px]">💃女子戦データ適用</label>
                <select id="ladiesModeSelect" onchange="onGradeChange()" class="w-full font-bold border-pink-500/60 text-pink-200">
                  <option value="exclude" selected>🚫 入れない(女子戦かさ増し除外)</option>
                  <option value="include">💃 入れる(女子戦モード・まくり/抜増)</option>
                  <option value="raw">📊 通算そのまま(補正なし)</option>
                </select>
              </div>
              <div>
                <label class="block text-slate-400 text-[10px]">開催日目</label>
                <select id="seriesDay" onchange="runSimulation()" class="w-full">
                  <option value="1">初日(通算100%)</option><option value="2">2日目(節間30%)</option>
                  <option value="3">3日目(節間55%)</option><option value="4">4日目(節間65%)</option>
                  <option value="5">5日目(節間75%)</option><option value="6" selected>6日目/最終日(節間82%)</option>
                  <option value="7">7日目/7日間最終日(節間88%)</option>
                </select>
              </div>
              <div>
                <label class="block text-slate-400 text-[10px]">風向</label>
                <select id="windDir" onchange="runSimulation()" class="w-full">
                  <option value="none">無風</option><option value="head" selected>向かい風(ダッシュ◎)</option>
                  <option value="tail">追い風(イン/差◎)</option><option value="cross">横風</option>
                </select>
              </div>
              <div>
                <label class="block text-slate-400 text-[10px]">風速(m)/波高(cm)</label>
                <div class="flex gap-1">
                  <input type="number" id="windSpeed" value="4" min="0" max="15" onchange="runSimulation()" class="w-1/2" title="風速(m)" />
                  <input type="number" id="waveHeight" value="3" min="0" max="30" onchange="runSimulation()" class="w-1/2" title="波高(cm)" />
                </div>
              </div>
              <div>
                <label class="block text-slate-400 text-[10px]">潮回り・干満</label>
                <select id="tideLevel" onchange="runSimulation()" class="w-full">
                  <option value="low" selected>干潮(まくり◎)</option><option value="mid">平潮/淡水</option><option value="high">満潮(イン/差◎)</option>
                </select>
              </div>
            </div>
            <div class="flex flex-wrap items-center gap-2 pt-1 border-t border-slate-800/80 text-[11px]">
              <span class="text-slate-400 font-bold">特別レース条件:</span>
              <label class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-950 border border-cyan-500/40 text-cyan-200 cursor-pointer hover:bg-cyan-950/40 select-none">
                <input type="checkbox" id="stabilizerPlate" onchange="runSimulation()" class="accent-cyan-400" />
                <span class="font-bold">🛟 安定板使用</span>
                <span class="text-[10px] text-slate-400 hidden sm:inline">（伸び差縮小・イン/出足重視）</span>
              </label>
              <label class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-950 border border-amber-500/40 text-amber-200 cursor-pointer hover:bg-amber-950/40 select-none">
                <input type="checkbox" id="shortenedLaps" onchange="runSimulation()" class="accent-amber-400" />
                <span class="font-bold">⏩ 周回短縮（2周戦）</span>
                <span class="text-[10px] text-slate-400 hidden sm:inline">（道中逆転減・1M先行重視）</span>
              </label>
            </div>
            <div id="g1RuleNoticeBar" class="bg-amber-950/60 border border-amber-500/40 rounded-lg px-2.5 py-1 text-[11px] text-amber-200 flex items-center justify-between">
              <span>🏆 <strong>G1以上限定成績モード有効：</strong>一般戦・G3でのB級相手の勝率・コース実績を除外し、<strong>G1以上の記念成績（G1勝率・G1コース1着/3連対率・G1平均ST）のみ</strong>を適用しています。</span>
            </div>
          </div>

          <!-- ② 進入＆カド設定 -->
          <details class="bg-slate-900 border border-slate-800 rounded-xl px-3 py-2">
            <summary class="cursor-pointer text-xs font-bold text-slate-200 hover:text-white select-none flex items-center justify-between">
              <span>⚔️ ③ 手動戦術の上書き設定（展開を自分で指定したい時だけ開く）</span>
              <span class="text-[10px] text-slate-400">デフォルト: AI自動判定</span>
            </summary>
            <div class="mt-2.5">
              <div class="bg-slate-900 border border-slate-800 rounded-xl p-3 space-y-2">
            <div class="flex flex-wrap items-center justify-between gap-1 border-b border-slate-800 pb-1">
              <h2 class="text-xs font-bold text-rose-400">② 進入コース変化 ＆ カド設定</h2>
              <div class="flex flex-wrap gap-1 text-[11px]">
                <button onclick="setCoursePreset([1,2,3,4,5,6], 4, 'normal')" class="bg-slate-800 hover:bg-slate-700 px-2 py-0.5 rounded">枠なり(4カド)</button>
                <button onclick="setCoursePreset([1,2,3,4,5,6], 2, 'normal')" class="bg-fuchsia-950 text-fuchsia-300 border border-fuchsia-700/50 px-2 py-0.5 rounded font-bold">2角(1/23456)</button>
                <button onclick="setCoursePreset([1,2,3,4,5,6], 3, 'normal')" class="bg-rose-950 text-rose-300 border border-rose-700/50 px-2 py-0.5 rounded">3カド(12/3456)</button>
                <button onclick="setCoursePreset([1,2,3,4,5,6], 5, 'normal')" class="bg-slate-800 hover:bg-slate-700 px-2 py-0.5 rounded">5カド(1234/56)</button>
                <button onclick="setCoursePreset([1,6,2,3,4,5], 4, 'deep')" class="bg-amber-950 text-amber-300 border border-amber-700/50 px-2 py-0.5 rounded">6前付け深イン</button>
              </div>
            </div>
            <div class="grid grid-cols-6 gap-1 text-center text-xs" id="courseSelectGrid"></div>
            <div class="grid grid-cols-2 gap-2 pt-1 text-xs">
              <div class="flex items-center justify-between bg-slate-950/60 px-2 py-1 rounded border border-slate-800">
                <span class="text-slate-400 text-[11px]">カド位置</span>
                <select id="kadoCourse" onchange="runSimulation()" class="font-bold text-rose-400">
                  <option value="2">2コース(2角・1対5)</option><option value="3">3コース(3カド)</option><option value="4" selected>4コース(標準4カド)</option>
                  <option value="5">5コース(5カド)</option><option value="6">6コース(6カド)</option><option value="7">オールスロー</option>
                </select>
              </div>
              <div class="flex items-center justify-between bg-slate-950/60 px-2 py-1 rounded border border-slate-800">
                <span class="text-slate-400 text-[11px]">イン起こし深さ</span>
                <select id="deepInLevel" onchange="runSimulation()">
                  <option value="normal" selected>通常(150m〜)</option><option value="semi">やや深い(120m)</option><option value="deep">深イン(100m以内)</option>
                </select>
              </div>
            </div>

          </div>
            </div>
          </details>

          <!-- 🎯 ③ 手動戦術・展開指定パネル（全6コースの攻め手を自由に選択） -->
          <div class="bg-slate-900 border-2 border-pink-500/50 rounded-xl p-3 space-y-2.5 shadow-lg">
            <div class="flex flex-wrap items-center justify-between gap-1 border-b border-slate-800 pb-1.5">
              <div class="flex items-center gap-2">
                <span class="text-base">🎯</span>
                <div>
                  <h2 class="text-xs font-bold text-pink-300">③ 手動戦術・展開指定パネル（全6コースの攻め手を自由に選択）</h2>
                  <span class="text-[10px] text-slate-400">「この艇がまくったら？」「インが逃げたら？」「差し抜けたら？」をワンクリックで自在に設定・シミュレート</span>
                </div>
              </div>
              <div class="flex flex-wrap gap-1 text-[11px]">
                <button type="button" onclick="setTacticsPreset('in_nige')" class="bg-sky-950 hover:bg-sky-900 text-sky-300 border border-sky-700/60 px-2 py-0.5 rounded font-bold">🛡️ イン逃げ鉄板</button>
                <button type="button" onclick="setTacticsPreset('c2_sashi')" class="bg-emerald-950 hover:bg-emerald-900 text-emerald-300 border border-emerald-700/60 px-2 py-0.5 rounded font-bold">📐 2C差し逆転</button>
                <button type="button" onclick="setTacticsPreset('c2_makuri')" class="bg-amber-950 hover:bg-amber-900 text-amber-300 border border-amber-700/60 px-2 py-0.5 rounded font-bold">🔥 2Cジカまくり</button>
                <button type="button" onclick="setTacticsPreset('c3_attack')" class="bg-purple-950 hover:bg-purple-900 text-purple-300 border border-purple-700/60 px-2 py-0.5 rounded font-bold">⚡ 3Cまくり差し</button>
                <button type="button" onclick="setTacticsPreset('c4_makuri')" class="bg-rose-950 hover:bg-rose-900 text-rose-300 border border-rose-700/60 px-2 py-0.5 rounded font-bold">🔥 4カド絞りまくり</button>
                <button type="button" onclick="setTacticsPreset('nosqueeze_makuri')" class="bg-cyan-950 hover:bg-cyan-900 text-cyan-300 border border-cyan-600/60 px-2 py-0.5 rounded font-bold">🌊 絞らないまくり(内差残し)</button>
                <button type="button" onclick="setTacticsPreset('out_wait')" class="bg-teal-950 hover:bg-teal-900 text-teal-300 border border-teal-700/60 px-2 py-0.5 rounded font-bold">⏳ 5・6C展開待ち波乱</button>
                <button type="button" onclick="setTacticsPreset('reset')" class="bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 px-2 py-0.5 rounded">🔄 全てAI自動にリセット</button>
              </div>
            </div>

            <!-- コース別戦術セレクター（1C〜6Cが横並びで即座に選べる！） -->
            <div class="grid grid-cols-2 sm:grid-cols-6 gap-2" id="courseTacticsControlGrid"></div>
          </div>

          <!-- ③ 6艇カード -->
          <div class="space-y-2" id="boatCardsContainer"></div>

          <!-- ④ コース別 1M攻め方＆決まり手成功率マトリクス (2Cまくり率/差し率など) -->
          <details class="bg-slate-900 border border-slate-800 rounded-xl px-3 py-2">
            <summary class="cursor-pointer text-xs font-bold text-slate-200 hover:text-white select-none flex items-center justify-between">
              <span>📊 ④ コース別 決まり手成功率マトリクス（詳細データを見る）</span>
              <span class="text-[10px] text-slate-400">逃げ/差し/捲り/捲差率</span>
            </summary>
            <div class="mt-2.5">
              <div class="bg-slate-900 border border-emerald-500/40 rounded-xl p-3 space-y-2">
            <div class="flex flex-wrap items-center justify-between gap-1 border-b border-slate-800 pb-1.5">
              <div>
                <h2 class="text-xs font-bold text-emerald-400">⚔️ ④ コース別 1M攻め方 ＆ 決まり手成功率マトリクス（当日水面・風・ST補正後）</h2>
                <span class="text-[10px] text-slate-400">2コースの「差し率・まくり率」やセンター・アウトの「まくり・まくり差し・展開待ち連対率」をコース別に算出（各艇の「詳細▼」で基礎率も変更可能）</span>
              </div>
            </div>
            <div class="overflow-x-auto">
              <table class="w-full text-xs text-left">
                <thead class="text-[10px] text-slate-400 border-b border-slate-800">
                  <tr>
                    <th class="py-1">コース</th>
                    <th class="py-1">艇・選手</th>
                    <th class="py-1">主戦法(1M攻め)</th>
                    <th class="py-1 text-right">📐差し率</th>
                    <th class="py-1 text-right">🔥まくり/逃げ率</th>
                    <th class="py-1 text-right">⚡まくり差し率</th>
                    <th class="py-1 text-right">⏳展開待ち率</th>
                    <th class="py-1 pl-2">🔄他艇展開連動による動的補正理由</th>
                  </tr>
                </thead>
                <tbody id="courseAttackMatrixBody" class="divide-y divide-slate-800/60"></tbody>
              </table>
            </div>
          </div>
            </div>
          </details>
        </section>

        <!-- 右カラム (5 cols): 結論ジャッジ → スリット/1M図 → 統合買い目 → 詳細ドロワー -->
        <section class="lg:col-span-5 space-y-3">
          <!-- 🏁 AI最終ジャッジ（イン逃げ vs 非イン逆転 をはっきり断言） -->
          <div id="decisiveVerdictCard" class="bg-slate-900 border-2 border-sky-500/60 rounded-xl p-3.5 space-y-2 shadow-lg">
            <div class="flex flex-wrap items-center justify-between gap-1.5">
              <div class="flex items-center gap-1.5">
                <span class="text-[10px] font-black tracking-wider uppercase px-2 py-0.5 rounded bg-sky-500/20 text-sky-300 border border-sky-400/40">🏁 AI最終ジャッジ</span>
                <span id="verdictSlitBadge" class="text-[10px] font-bold px-2 py-0.5 rounded bg-slate-800 text-teal-300 border border-teal-500/40">スリット解析中</span>
              </div>
              <span id="verdictConfidenceBadge" class="text-[11px] font-mono font-bold text-slate-300">解析中...</span>
            </div>
            <div id="verdictHeadline" class="text-base font-black text-white leading-snug">計算中...</div>
            <div id="verdictReason" class="text-xs text-slate-300 leading-relaxed"></div>
            <div id="verdictConfidenceTarget" class="text-[11px] bg-slate-950/90 border border-sky-500/40 rounded-lg px-2.5 py-1.5 text-slate-200 leading-relaxed"></div>
            <div id="verdictConfidenceDetail" class="grid grid-cols-2 sm:grid-cols-4 gap-1.5 pt-1 text-[10px] font-mono"></div>
            <div class="w-full h-2.5 bg-slate-800 rounded-full overflow-hidden flex">
              <div id="verdictBarIn" class="bg-sky-400 h-full transition-all" style="width: 55%"></div>
              <div id="verdictBarNonIn" class="bg-rose-500 h-full transition-all" style="width: 45%"></div>
            </div>
            <div class="flex justify-between text-[11px] font-mono font-bold">
              <span id="verdictPctIn" class="text-sky-300">🟦 イン逃げ 55%</span>
              <span id="verdictPctNonIn" class="text-rose-300">🟥 非イン逆転 45%</span>
            </div>
            <div class="pt-2 border-t border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs">
              <span class="text-teal-300 font-bold text-[11px]">📏 想定スリット隊形を変更:</span>
              <select id="manualSlitFormation" class="font-bold text-teal-200 flex-1 min-w-[200px]">
                <option value="auto" selected>🤖 AI自動判定（10万R実測データ統合）</option>
                <optgroup label="── 6艇スリット隊形（103,857R実測）──">
                  <option value="flat">📏 揃い（幅0.05秒以内｜1C:67% / 1-2,1-3）</option>
                  <option value="inner3_lead">🛡️ 内3先行（1〜3C先行｜1C:70% / 1-2,1-3）</option>
                  <option value="inner_slope">📐 内先行の斜め（1→6遅れ｜1C:71% / 1-2,1-3）</option>
                  <option value="mid_concave">🎯 中凹み（3・4C凹み｜1C:72% / 1-2,1-3）</option>
                  <option value="mid_bulge">⚡ 中膨らみ（3・4C先行｜1C:37%・3C:25%・4C:16%）</option>
                  <option value="outer_slope">🌊 外先行の斜め（6→1遅れ｜1C:47%・3C:17%）</option>
                  <option value="outer3_lead">🔥 外3先行（4〜6C先行｜4C:41%・5C:19% / 4-5,5-4）</option>
                </optgroup>
                <optgroup label="── 1艇だけ先行（他5艇より0.05秒以上前）──">
                  <option value="lead_1">🚀 1C単独先行（1C:77% / 1-2,1-3）</option>
                  <option value="lead_2">🔥 2C単独先行（2C:46%・直捲28.8% / 2-1）</option>
                  <option value="lead_3">⚡ 3C単独先行（3C:42% / 3-4,1-3）</option>
                  <option value="lead_4">🔥 4C単独先行（4C:51% / 4-5,4-1）</option>
                  <option value="lead_5">⚡ 5C単独先行（5C:36% / 5-1）</option>
                  <option value="lead_6">🌊 6C単独先行（6C:20%・1C:47%）</option>
                </optgroup>
                <optgroup label="── 1艇だけ凹み（他5艇より0.05秒以上遅）──">
                  <option value="doka_1">⚠️ 1C単独凹み（2C:34%・3C:25%・直捲26% / 2-3,3-2）</option>
                  <option value="doka_2">💥 2C単独凹み（1C:52%・3C:21%・4C:15% / 1-3,1-4）</option>
                  <option value="doka_3">💥 3C単独凹み（1C:53%・4C:20% / 1-2,1-4）</option>
                  <option value="doka_4">📉 4C単独凹み（1C:58% / 1-2,1-3）</option>
                </optgroup>
              </select>
            </div>
            <div class="pt-1.5 flex flex-wrap items-center justify-between gap-2 text-xs">
              <span class="text-amber-300 font-bold text-[11px]">🌀 1マーク具体的展開を指定:</span>
              <select id="manual1MScenario" class="font-bold text-amber-200 flex-1 min-w-[200px]">
                <option value="auto" selected>🤖 自動（ST・スリット・戦術から自動展開）</option>
                <option value="makuri_block_flow_sashi">💥 捲りに1Cが張って流れ→展開突き差し（共倒れ→内/外差し）</option>
                <option value="makuri_fail_short">🛡️ まくりに行くも届かず（攻め艇流れ→1C逃げ＆内差し残し）</option>
                <option value="in_flow_sashi">🌊 1C先マイもターン膨らみ→2・3Cの鋭い差し抜け（1C2着残し）</option>
                <option value="makuri_clean_sweep">🔥 絞りまくり一撃完遂（内艇総崩れ→外隣連動スジ）</option>
                <option value="makuri_nosqueeze_sashi">🌊 ツケマイ(絞らない捲り)→1C抵抗も内から2・4C差し連動</option>
                <option value="c3_ms_pierce">⚡ 3・4Cまくり差し突き抜け（1C2着残し＋外連動）</option>
                <option value="clean_in_wall">🛡️ 1C完璧先マイ＋2C壁機能（鉄板イン逃げ決着）</option>
              </select>
            </div>
          </div>
          <!-- 🖼️ 高精細スリット隊形画像 ＆ 1マーク展開画像ジェネレーター（ワンタップ画像コピー＆PNG保存対応） -->
          <div class="bg-slate-900 border-2 border-emerald-500/40 rounded-xl p-3 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-1.5 border-b border-slate-800 pb-2">
              <div>
                <h2 class="text-xs font-bold text-emerald-300">🖼️ 想定スリット隊形画像 ＆ 1マーク展開軌道画像（X / note コピペ対応）</h2>
                <span class="text-[10px] text-slate-400">ボタンを押すと画像としてクリップボードにコピーされ、Xやnoteにそのまま貼り付け(Ctrl+V)できます</span>
              </div>
              <div class="flex flex-wrap gap-1 text-[11px]">
                <button onclick="copyCanvasToClipboard('slitCanvas', 'スリット隊形画像')" class="bg-sky-500 hover:bg-sky-400 text-slate-950 font-black px-2 py-1 rounded shadow">
                  📋 スリット画像をコピー
                </button>
                <button onclick="copyCanvasToClipboard('firstMarkCanvas', '1マーク展開画像')" class="bg-amber-400 hover:bg-amber-300 text-slate-950 font-black px-2 py-1 rounded shadow">
                  📋 1マーク画像をコピー
                </button>
                <button onclick="copyCombinedSnsImage()" class="bg-pink-500 hover:bg-pink-400 text-white font-black px-2 py-1 rounded shadow">
                  🖼️ 2枚合体画像をコピー
                </button>
                <button onclick="downloadCombinedSnsImage()" class="bg-slate-800 hover:bg-slate-700 text-emerald-300 border border-emerald-500/40 font-bold px-2 py-1 rounded">
                  💾 PNG保存
                </button>
              </div>
            </div>

          <!-- 📊 Phase 3: 展開候補ランキング（複数展開の確率分布） -->
          <div id="scenarioRankingCard" class="bg-slate-900 border border-indigo-500/50 rounded-xl p-3 space-y-2 shadow">
            <div class="flex flex-wrap items-center justify-between gap-1 border-b border-slate-800 pb-1.5">
              <div class="flex items-center gap-1.5">
                <span class="text-xs font-black text-indigo-300">📊 展開候補ランキング（103,857R実測Prior × ST分布）</span>
              </div>
              <span id="scenarioEntropyBadge" class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">計算中</span>
            </div>
            <div id="scenarioRankingBody" class="space-y-1.5 text-xs"></div>
          </div>

            <div id="imageCopyToast" class="hidden text-[11px] font-bold text-emerald-300 bg-emerald-950/80 border border-emerald-500/50 rounded px-2.5 py-1.5"></div>

            <!-- 画像①：高精細スリット隊形キャンバス -->
            <div class="space-y-1">
              <div class="flex items-center justify-between text-[11px]">
                <span class="font-bold text-sky-300">① 想定スリット隊形図（艇身目盛り・スロー/ダッシュ境界・ST差）</span>
                <span class="text-[10px] text-slate-400">右端黄金ライン＝START(0.00) ／ 緑帯＝好STゾーン(.05〜.13)</span>
              </div>
              <div class="bg-slate-950 border border-slate-800 rounded-lg p-1 overflow-x-auto">
                <canvas id="slitCanvas" width="900" height="420" class="w-full h-auto rounded"></canvas>
              </div>
              <div id="slitLanes" class="hidden"></div>
            </div>

            <!-- 画像②：1マーク（第1ターンマーク）旋回・展開軌道キャンバス PRO -->
            <div class="space-y-1.5 pt-1.5 border-t border-slate-800">
              <div class="flex flex-wrap items-center justify-between gap-1.5 text-[11px]">
                <div>
                  <span class="font-black text-amber-300">② 1マーク（第1ターンマーク）攻防・旋回展開図 PRO</span>
                  <span class="text-[10px] text-slate-400 ml-1.5">矢印＝旋回軌道 ／ 白波＝引き波ゾーン ／ 右上＝風向きコンパス</span>
                </div>
                <div class="flex flex-wrap items-center gap-1.5">
                  <select id="firstMarkViewMode" onchange="runSimulation()" class="text-[10px] font-bold text-amber-200 bg-slate-900 border border-amber-500/50 rounded px-1.5 py-0.5">
                    <option value="auto" selected>🏆 最有力シナリオ自動</option>
                    <option value="in_escape">🟦 パターンA：イン逃げ本線図</option>
                    <option value="upset">🟥 パターンB：逆転・波乱展開図</option>
                  </select>
                  <button onclick="downloadFirstMarkImage()" class="bg-slate-800 hover:bg-slate-700 text-amber-300 border border-amber-500/40 font-bold px-2 py-0.5 rounded text-[10px]">
                    💾 1M保存
                  </button>
                </div>
              </div>
              <div class="bg-slate-950 border border-slate-800 rounded-lg p-1 overflow-x-auto">
                <canvas id="firstMarkCanvas" width="960" height="680" class="w-full h-auto rounded"></canvas>
              </div>
            </div>

            <!-- スマホ・長押しコピー用プレビューモーダル -->
            <div id="copyPreviewModal" class="hidden bg-slate-950 border-2 border-amber-400 rounded-lg p-2.5 space-y-1.5">
              <div class="flex items-center justify-between text-xs">
                <span class="font-bold text-amber-300">📸 下の画像を右クリック「画像をコピー」またはスマホ長押しで保存・コピーできます</span>
                <button onclick="document.getElementById('copyPreviewModal').classList.add('hidden')" class="text-slate-400 hover:text-white font-bold">✕ 閉じる</button>
              </div>
              <img id="copyPreviewImg" src="" alt="生成画像プレビュー" class="w-full rounded border border-slate-700" />
            </div>

            <!-- 1着決まり手＆2パターン確率バーチャート -->
            <div class="pt-2 border-t border-slate-800 space-y-2">
              <div class="flex items-center justify-between">
                <span class="text-[11px] font-bold text-slate-300">1マーク決まり手 予測バランス（差し・展開待ち対応）</span>
                <span id="kimariteTopTag" class="text-[10px] font-bold text-sky-400">解析中</span>
              </div>
              <div id="kimariteBarsBox" class="grid grid-cols-2 sm:grid-cols-3 gap-2 text-[11px]"></div>
            </div>
          </div>

          <!-- 📈 全データ一本化・6艇総合評価＆予想勝率テーブル -->
          <div class="bg-slate-900 border border-amber-500/40 rounded-xl p-3">
            <div class="flex flex-wrap items-center justify-between gap-1 mb-1.5">
              <div>
                <h2 class="text-xs font-bold text-amber-400">📈 全データ一本化・6艇総合評価（実力×G1×複合機力×ST優位×水面×他艇戦術連動）</h2>
                <span class="text-[10px] text-slate-400">バラバラだった全データを1つの統合指数に集約し、各艇の「統合1着率%」「統合3連対率%」を算出</span>
              </div>
              <span id="scoreModeBadge" class="text-[10px] bg-amber-950 text-amber-300 border border-amber-700/50 px-1.5 py-0.5 rounded">全データ統合</span>
            </div>
            <table class="w-full text-xs text-left">
              <thead class="text-[10px] text-slate-400 border-b border-slate-800">
                <tr>
                  <th class="py-1">進入</th>
                  <th class="py-1">艇・選手名</th>
                  <th class="py-1 text-center">攻め / 道中</th>
                  <th class="py-1 text-right">節・展→想定ST(±ブレ)</th>
                  <th class="py-1 text-right">1着率</th>
                  <th class="py-1 text-right">3連対率</th>
                  <th class="py-1 text-center">1M役割</th>
                </tr>
              </thead>
              <tbody id="scoreTableBody" class="divide-y divide-slate-800/60"></tbody>
            </table>
          </div>

          <!-- 長文・詳細版 1マーク展開＆2パターン徹底診断レポート -->
          <details class="bg-slate-900 border border-slate-800 rounded-xl px-3 py-2">
            <summary class="cursor-pointer text-xs font-bold text-slate-200 hover:text-white select-none flex items-center justify-between">
              <span>📄 詳細な展開解説レポートを開く</span>
              <span class="text-[10px] text-slate-400">詳しい展開根拠を読む</span>
            </summary>
            <div class="mt-2.5">
              <div class="bg-slate-900 border border-slate-800 rounded-xl p-3 space-y-2">
            <div class="flex items-center justify-between">
              <h2 class="text-xs font-bold text-purple-400">🧠 プロ展開予想 詳細長文レポート（イン逃げ vs イン逃げ以外 2パターン診断）</h2>
              <span id="scenarioTag" class="text-[10px] font-bold bg-purple-950 text-purple-300 border border-purple-700/50 px-2 py-0.5 rounded">解析中</span>
            </div>
            <div id="aiNarrativeBox" class="text-xs leading-relaxed text-slate-200 bg-slate-950/90 border border-slate-800 rounded-lg p-3 space-y-2.5 max-h-[420px] overflow-y-auto"></div>
          </div>
            </div>
          </details>

          <!-- 推奨3連単＆EVチェッカー（4点〜最大24点＆自由点数指定・2パターン対応） -->
          <div class="bg-slate-900 border border-slate-800 rounded-xl p-3 space-y-2.5">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 class="text-xs font-bold text-sky-400">🎯 全データ一本化・推奨3連単買い目（確率・期待値EV）</h2>
                <span class="text-[10px] text-slate-400">実力・G1・機力・展示・ST・風波潮・他艇戦術(絞りまくり/絞らないまくり/差し/展開待ち)を完全統合して算出</span>
              </div>
              <div class="flex flex-wrap items-center gap-1.5 text-xs">
                <select id="patternFilterSelect" onchange="runSimulation()" class="font-bold text-amber-300 border-amber-500/50">
                  <option value="unified" selected>🌟 全データ一本化(総合推奨順)</option>
                  <option value="both">🔄 2パターン併記(イン＋非イン)</option>
                  <option value="in_only">🟦 イン逃げ目のみ抽出</option>
                  <option value="non_in_only">🟥 非イン逆転目のみ抽出</option>
                </select>
                <select id="ticketCountSelect" onchange="runSimulation()" class="font-bold text-amber-300">
                  <option value="4">厳選 4点</option>
                  <option value="6" selected>推奨 6点</option>
                  <option value="8">標準 8点</option>
                  <option value="10">中穴 10点</option>
                  <option value="12">充実 12点</option>
                  <option value="14">広め 14点</option>
                  <option value="16">網羅 16点</option>
                  <option value="18">多点 18点</option>
                  <option value="20">フォーメーション 20点</option>
                  <option value="24">フルカバー 24点</option>
                </select>
<button onclick="document.getElementById('oddsPasteBox').classList.toggle('hidden')" class="bg-slate-800 hover:bg-slate-700 text-amber-300 border border-amber-500/40 px-2 py-1 rounded text-[11px]" title="公式オッズ表をコピペして一括更新">
                  📋 オッズ貼付
                </button>
                <button onclick="copyBetsList()" class="bg-sky-600 hover:bg-sky-500 text-white font-bold px-2 py-1 rounded text-[11px]">買い目コピー</button>
              </div>
            </div>
            <div id="oddsUpdateStatus" class="hidden text-[11px] text-amber-300 bg-amber-950/60 border border-amber-600/40 rounded px-2.5 py-1"></div>
            <div id="oddsPasteBox" class="hidden bg-slate-950 border border-amber-500/40 rounded-lg p-2 space-y-1.5 text-xs">
              <div class="flex items-center justify-between">
                <span class="font-bold text-amber-300 text-[11px]">📋 公式3連単オッズ表 または「1-2-3 6.8」形式のコピペ一括更新</span>
                <button onclick="document.getElementById('oddsPasteBox').classList.add('hidden')" class="text-slate-400 hover:text-white">✕</button>
              </div>
              <textarea id="rawOddsPasteInput" rows="3" placeholder="BOAT RACE公式の「3連単オッズ」ページを全選択コピーして貼り付けるか、『1-2-4 8.5, 3-4-5 32.0』のように入力してください。" class="w-full bg-slate-900 border border-slate-700 rounded p-1.5 text-xs font-mono text-white"></textarea>
              <div class="flex justify-end">
                <button onclick="applyPastedOdds()" class="bg-amber-400 hover:bg-amber-300 text-slate-950 font-black px-3 py-1 rounded text-[11px]">⚡ オッズを一括反映してEV・配分を再計算</button>
              </div>
            </div>
            <div id="copyBetsToast" class="hidden text-[11px] text-emerald-300 bg-emerald-950/70 border border-emerald-700/50 rounded px-2 py-1">
              推奨買い目をコピーしました！
            </div>
            <div id="userMarksBar" class="bg-slate-950/95 border border-amber-500/50 rounded-xl px-2.5 py-2 space-y-2 mb-2">
              <div class="flex flex-wrap items-center justify-between gap-1.5">
                <span class="text-[11px] font-black text-amber-300">🎯 自分の予想印（◎○▲△×）を中心に予想＆買い目を再構成</span>
                <div class="flex items-center gap-1.5">
                  <select id="userMarkModeSelect" onchange="runSimulation()" class="text-[10px] font-bold text-amber-200 bg-slate-900 border border-amber-500/40 rounded px-1.5 py-0.5">
                    <option value="mark_center" selected>🎯 印中心（◎軸・相手優先）</option>
                    <option value="honmei_1st">🔒 ◎アタマ固定（1着固定）</option>
                    <option value="honmei_12">🤝 ◎1・2着軸流し</option>
                  </select>
                  <button type="button" id="btnResetMarks" onclick="resetUserMarks()" class="text-[10px] bg-slate-800 hover:bg-slate-700 text-slate-300 px-2 py-0.5 rounded border border-slate-700">🔄 印リセット</button>
                </div>
              </div>
              <div class="grid grid-cols-3 sm:grid-cols-6 gap-1.5 text-[11px]">
                <div class="flex items-center justify-between gap-1 px-1.5 py-1 rounded border border-slate-700 bg-slate-900"><span class="boat-1 w-4 h-4 rounded text-[10px] font-black flex items-center justify-center shrink-0">1</span><select id="userMark_1" onchange="onUserMarkChange()" class="w-full text-[11px] font-bold bg-slate-950 text-white border border-slate-700 rounded px-1 py-0.5"><option value="">—</option><option value="honmei">◎本命</option><option value="taikou">○対抗</option><option value="tana">▲単穴</option><option value="renka">△連下</option><option value="elim">×消し</option><option value="absent">🚫欠場</option></select></div>
                <div class="flex items-center justify-between gap-1 px-1.5 py-1 rounded border border-slate-700 bg-slate-900"><span class="boat-2 w-4 h-4 rounded text-[10px] font-black flex items-center justify-center shrink-0">2</span><select id="userMark_2" onchange="onUserMarkChange()" class="w-full text-[11px] font-bold bg-slate-950 text-white border border-slate-700 rounded px-1 py-0.5"><option value="">—</option><option value="honmei">◎本命</option><option value="taikou">○対抗</option><option value="tana">▲単穴</option><option value="renka">△連下</option><option value="elim">×消し</option><option value="absent">🚫欠場</option></select></div>
                <div class="flex items-center justify-between gap-1 px-1.5 py-1 rounded border border-slate-700 bg-slate-900"><span class="boat-3 w-4 h-4 rounded text-[10px] font-black flex items-center justify-center shrink-0">3</span><select id="userMark_3" onchange="onUserMarkChange()" class="w-full text-[11px] font-bold bg-slate-950 text-white border border-slate-700 rounded px-1 py-0.5"><option value="">—</option><option value="honmei">◎本命</option><option value="taikou">○対抗</option><option value="tana">▲単穴</option><option value="renka">△連下</option><option value="elim">×消し</option><option value="absent">🚫欠場</option></select></div>
                <div class="flex items-center justify-between gap-1 px-1.5 py-1 rounded border border-slate-700 bg-slate-900"><span class="boat-4 w-4 h-4 rounded text-[10px] font-black flex items-center justify-center shrink-0">4</span><select id="userMark_4" onchange="onUserMarkChange()" class="w-full text-[11px] font-bold bg-slate-950 text-white border border-slate-700 rounded px-1 py-0.5"><option value="">—</option><option value="honmei">◎本命</option><option value="taikou">○対抗</option><option value="tana">▲単穴</option><option value="renka">△連下</option><option value="elim">×消し</option><option value="absent">🚫欠場</option></select></div>
                <div class="flex items-center justify-between gap-1 px-1.5 py-1 rounded border border-slate-700 bg-slate-900"><span class="boat-5 w-4 h-4 rounded text-[10px] font-black flex items-center justify-center shrink-0">5</span><select id="userMark_5" onchange="onUserMarkChange()" class="w-full text-[11px] font-bold bg-slate-950 text-white border border-slate-700 rounded px-1 py-0.5"><option value="">—</option><option value="honmei">◎本命</option><option value="taikou">○対抗</option><option value="tana">▲単穴</option><option value="renka">△連下</option><option value="elim">×消し</option><option value="absent">🚫欠場</option></select></div>
                <div class="flex items-center justify-between gap-1 px-1.5 py-1 rounded border border-slate-700 bg-slate-900"><span class="boat-6 w-4 h-4 rounded text-[10px] font-black flex items-center justify-center shrink-0">6</span><select id="userMark_6" onchange="onUserMarkChange()" class="w-full text-[11px] font-bold bg-slate-950 text-white border border-slate-700 rounded px-1 py-0.5"><option value="">—</option><option value="honmei">◎本命</option><option value="taikou">○対抗</option><option value="tana">▲単穴</option><option value="renka">△連下</option><option value="elim">×消し</option><option value="absent">🚫欠場</option></select></div>
              </div>
              <div id="elimStatusText" class="text-[10px] text-slate-400"></div>
            </div>
            <div id="recommendationsContainer" class="space-y-2 max-h-[460px] overflow-y-auto pr-1"></div>
            <!-- 💰 オッズ3レンジ別 買い目提案（本命・中穴・万舟） -->
            <div id="oddsRangeBetsCard" class="mt-3 pt-2.5 border-t border-slate-800 space-y-2">
              <div class="flex flex-wrap items-center justify-between gap-1">
                <div class="flex items-center gap-1.5">
                  <span class="text-xs font-black text-amber-300">💰 オッズ3レンジ別 推奨買い目（本命・中穴・万舟）</span>
                </div>
                <div class="flex flex-wrap items-center gap-1.5">
                  <select id="rangeTicketCountSelect" onchange="runSimulation()" class="text-[10px] font-bold text-amber-200 bg-slate-900 border border-amber-500/40 rounded px-1.5 py-0.5">
                    <option value="2">各 2点</option>
                    <option value="3">各 3点</option>
                    <option value="4">各 4点</option>
                    <option value="6" selected>各 6点</option>
                    <option value="8">各 8点</option>
                    <option value="10">各 10点</option>
                    <option value="12">各 12点</option>
                  </select>
                  <span id="oddsRangeSourceBadge" class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">解析中</span>
                </div>
              </div>
              <div id="oddsRangeBetsGrid" class="grid grid-cols-1 gap-2 text-xs"></div>
            </div>
          </div>

          <!-- 🧐 新機能：自分の予想を入力してAIが採点・スジ評価するチェッカー -->
          <details class="bg-slate-900 border border-slate-800 rounded-xl px-3 py-2">
            <summary class="cursor-pointer text-xs font-bold text-slate-200 hover:text-white select-none flex items-center justify-between">
              <span>🧐 My予想AI採点＆スジ評価チェッカーを開く</span>
              <span class="text-[10px] text-slate-400">自分の買い目を100点採点</span>
            </summary>
            <div class="mt-2.5">
              <div class="bg-slate-900 border-2 border-pink-500/50 rounded-xl p-3 space-y-2.5">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-1.5">
              <div>
                <h2 class="text-xs font-bold text-pink-300">🧐 あなたの予想・買い目 AI採点＆スジ評価チェッカー（My予想ジャッジ）</h2>
                <span class="text-[10px] text-slate-400">自分の買い目（単発 `1-2-3` やフォーメーション `1-23-2345`、`3-4-全`）を入力すると、100点満点スコア・スジ整合性・抜け目（死角）を診断します</span>
              </div>
              <div class="flex gap-1 text-[11px]">
                <button onclick="loadAiBetsToUserInput()" class="bg-slate-800 hover:bg-slate-700 text-sky-300 border border-sky-600/40 px-2 py-0.5 rounded">🔄 AI上位目を入力</button>
                <button onclick="clearUserBetsInput()" class="bg-slate-800 hover:bg-slate-700 text-slate-300 px-2 py-0.5 rounded">クリア</button>
              </div>
            </div>

            <!-- クイックフォーメーション追加＆テキスト入力 -->
            <div class="bg-slate-950/80 border border-slate-800 rounded-lg p-2 space-y-2 text-xs">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-1.5">
                  <span class="text-[11px] text-slate-300 font-bold">あなたの想定展開:</span>
                  <select id="userScenarioSelect" onchange="evaluateUserPredictions()" class="text-[11px] font-bold text-pink-200">
                    <option value="auto" selected>🤖 買い目から自動逆算</option>
                    <option value="in_nige">🛡️ 1コース逃げ本線</option>
                    <option value="c2_sashi">📐 2コース差し逆転</option>
                    <option value="c2_makuri">🔥 2コースまくり(ジカまくり)</option>
                    <option value="c3_attack">⚡ 3コースまくり/まくり差し</option>
                    <option value="c4_kado">🔥 4カドまくり/まくり差し</option>
                    <option value="out_wait">⏳ 5・6コース展開待ち高配当</option>
                  </select>
                </div>
                <div class="flex flex-wrap gap-1 text-[10px]">
                  <button onclick="addPresetUserFormation('1-23-2345')" class="bg-slate-800 hover:bg-slate-700 text-sky-300 px-1.5 py-0.5 rounded">例: 1-23-2345</button>
                  <button onclick="addPresetUserFormation('2-1-345, 3-14-145')" class="bg-slate-800 hover:bg-slate-700 text-emerald-300 px-1.5 py-0.5 rounded">例: 2差＆3攻め</button>
                  <button onclick="addPresetUserFormation('4-51-1256')" class="bg-slate-800 hover:bg-slate-700 text-rose-300 px-1.5 py-0.5 rounded">例: 4カド連動</button>
                </div>
              </div>

              <div>
                <label class="block text-[10px] text-slate-400 mb-0.5">① あなたの3連単買い目入力（単発 `1-2-3` / フォーメーション `1-23-2345` / `3-4-全` 対応）</label>
                <textarea id="userBetsInput" rows="2" oninput="evaluateUserPredictions()" placeholder="例: 1-2-3, 1-2-4, 3-4-5 またはフォーメーション表記 1-23-2345 / 3-4-全" class="w-full bg-slate-900 border border-pink-500/40 rounded p-2 text-xs font-mono text-white focus:outline-none">1-2-4, 1-4-2, 4-5-1, 4-1-5</textarea>
              </div>

              <div class="pt-1 border-t border-slate-800 space-y-1">
                <div class="flex flex-wrap items-center justify-between gap-1">
                  <label class="text-[11px] font-bold text-pink-300">✍️ ② この買い目の展開シナリオ・根拠を書く（AI整合性チェック＆note/X出力連動）</label>
                  <div class="flex flex-wrap gap-1 text-[10px]">
                    <button onclick="insertScenarioTemplate('in_escape')" class="bg-slate-800 hover:bg-slate-700 text-sky-300 px-1.5 py-0.5 rounded">+イン先マイ定型</button>
                    <button onclick="insertScenarioTemplate('kado_makuri')" class="bg-slate-800 hover:bg-slate-700 text-rose-300 px-1.5 py-0.5 rounded">+カド捲り連動定型</button>
                    <button onclick="insertScenarioTemplate('sashi_wait')" class="bg-slate-800 hover:bg-slate-700 text-emerald-300 px-1.5 py-0.5 rounded">+差し＆展開待ち定型</button>
                    <button onclick="applyUserScenarioToReport()" class="bg-amber-400 hover:bg-amber-300 text-slate-950 font-black px-2 py-0.5 rounded shadow">📝 このシナリオ＆買い目をnote/Xレポートに反映</button>
                  </div>
                </div>
                <textarea id="userScenarioMemo" rows="3" oninput="evaluateUserPredictions()" placeholder="あなたが考えた1マークの展開ストーリーや狙い目の根拠を自由に書いてください（例：4カド大峯がスリット覗いてまくり仕掛け。外の5号艇がまくり差し連動し、展開待ちの1号艇が残る4-5-1を勝負目に指定！）" class="w-full bg-slate-900 border border-pink-500/40 rounded p-2 text-xs text-slate-100 leading-relaxed focus:outline-none">1コース白井の先マイ本線（1-24）を押さえつつ、カド4号艇大峯がスリット踏み込んでまくり仕掛けた際に外5号艇篠崎が連動する「4-5-1」「4-1-5」を逆転勝負目として狙う。</textarea>
              </div>
            </div>

            <!-- 評価結果表示ボックス -->
            <div id="userEvalResultBox" class="space-y-2"></div>
          </div>
            </div>
          </details>

          <!-- 🚀 最強 X・note 発信スタジオ PRO -->
          <details id="publishStudioDetails" class="bg-slate-900 border-2 border-amber-500/50 rounded-xl px-3 py-2.5 shadow-lg shadow-amber-950/20">
            <summary class="cursor-pointer text-xs font-black text-amber-300 hover:text-amber-200 select-none flex flex-wrap items-center justify-between gap-2">
              <span>🚀 X・note 発信スタジオ PRO（7種テンプレ・3連ツリー・タイトル案・16:9予想カード画像）</span>
              <span class="text-[10px] font-normal text-slate-300 bg-amber-500/15 border border-amber-500/40 px-2 py-0.5 rounded-full">1タップ投稿＆画像生成対応</span>
            </summary>
            <div class="mt-3 space-y-3">
              <!-- 上段コントロールバー -->
              <div class="bg-slate-950/80 border border-amber-500/30 rounded-xl p-3 space-y-2.5">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 class="text-xs font-black text-amber-300">✍️ テキスト発信ジェネレーター（全買い目・印・オッズ3レンジ・フォーメーション完全同期）</h2>
                    <span class="text-[10px] text-slate-400">用途とトーンを選ぶだけで即戦力コピーを自動生成。直接編集＆X 140字チェック＆1タップ投稿に対応</span>
                  </div>
                  <div class="flex flex-wrap items-center gap-1.5 text-xs">
                    <select id="reportFormatSelect" onchange="onPublishSettingChange()" class="font-bold text-amber-200 border-amber-500/50 bg-slate-900 rounded px-2 py-1 text-[11px]">
                      <option value="note_paywall" selected>💰 note有料販売用（無料＋🔒有料分割）</option>
                      <option value="x_promo">📣 X note誘導・集客ポスト（140字）</option>
                      <option value="x_free">⚡ X 無料先出し・買い目公開（140字）</option>
                      <option value="x_thread">🧵 X 3連ツリー投稿（1/3・2/3・3/3）</option>
                      <option value="x_range_hit">💎 X オッズ3レンジ別フォーメーション</option>
                      <option value="x_closing">⏰ X 締切直前・高EV追いリプ速報</option>
                      <option value="full_report">📝 全文一括レポート（サロン/保存用）</option>
                    </select>
                    <select id="reportToneSelect" onchange="onPublishSettingChange()" class="font-bold text-sky-200 border-sky-500/50 bg-slate-900 rounded px-2 py-1 text-[11px]" title="文章のトーンを切替">
                      <option value="student" selected>🎓 ぼーとだいがくせい（親しみ＋データ）</option>
                      <option value="hype">🔥 勝負師・アツめ（Xインプ特化）</option>
                      <option value="analyst">🔬 ガチ統計・ロジカル（note玄人向け）</option>
                    </select>
                  </div>
                </div>

                <!-- ワンタップ操作ボタン行 -->
                <div class="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-2">
                  <div class="flex flex-wrap items-center gap-1.5">
                    <button onclick="copyNotePart('free')" class="bg-slate-800 hover:bg-slate-700 text-sky-300 border border-sky-600/40 font-bold px-2 py-1 rounded text-[11px]" title="無料公開パートのみコピー">
                      無料部コピー
                    </button>
                    <button onclick="copyNotePart('paid')" class="bg-slate-800 hover:bg-slate-700 text-rose-300 border border-rose-600/40 font-bold px-2 py-1 rounded text-[11px]" title="有料パートのみコピー">
                      🔒有料部コピー
                    </button>
                    <button onclick="copyNoteReport()" class="bg-amber-500 hover:bg-amber-400 text-slate-950 font-black px-2.5 py-1 rounded text-[11px] shadow">
                      📋 全文コピー
                    </button>
                    <button onclick="openXIntent()" class="bg-slate-950 hover:bg-slate-800 text-white border border-slate-500 font-black px-2.5 py-1 rounded text-[11px] shadow" title="現在のテキストをXの投稿画面へ直接渡します">
                      𝕏 Xで今すぐ投稿
                    </button>
                    <button onclick="regeneratePublishReport()" class="bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 font-bold px-2 py-1 rounded text-[11px]" title="手動編集をリセットして最新解析から再生成">
                      🔄 再生成
                    </button>
                  </div>
                  <div class="flex items-center gap-2">
                    <span id="xCharCounterBadge" class="text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-emerald-950/80 text-emerald-300 border border-emerald-600/40">
                      X換算: 0 / 140字
                    </span>
                  </div>
                </div>

                <div id="copyNoteToast" class="hidden text-[11px] text-emerald-300 bg-emerald-950/70 border border-emerald-700/50 rounded px-2 py-1">
                  レポートをクリップボードにコピーしました！
                </div>

                <!-- note キャッチータイトル案3選 -->
                <div class="bg-slate-900/90 border border-slate-800 rounded-lg p-2 space-y-1.5">
                  <div class="flex items-center justify-between">
                    <span class="text-[10px] font-bold text-emerald-300">🏷️ note記事キャッチータイトル案（ワンタップコピー）</span>
                    <span class="text-[9px] text-slate-400">自信度・波乱度・注目艇から自動最適化</span>
                  </div>
                  <div id="noteTitleSuggestions" class="grid grid-cols-1 md:grid-cols-3 gap-1.5 text-[10px]"></div>
                </div>

                <!-- X 3連ツリー個別投稿パネル（x_thread選択時に表示） -->
                <div id="xThreadPanel" class="hidden bg-sky-950/30 border border-sky-500/40 rounded-lg p-2.5 space-y-2">
                  <div class="flex items-center justify-between">
                    <span class="text-[11px] font-black text-sky-300">🧵 X 3連ツリー個別投稿パネル（1/3 → 2/3 → 3/3 を順番にリプ繋ぎ）</span>
                    <span class="text-[10px] text-slate-400">各ポスト140字以内に自動分割済</span>
                  </div>
                  <div id="xThreadCards" class="grid grid-cols-1 md:grid-cols-3 gap-2"></div>
                </div>

                <!-- 編集可能テキストエリア -->
                <textarea id="noteReportTextarea" rows="16" oninput="updateXCharCounter()" class="w-full bg-slate-950 border border-slate-700 focus:border-amber-400 rounded-lg p-2.5 text-[11px] font-mono text-slate-100 leading-relaxed focus:outline-none"></textarea>

                <!-- 自動ハッシュタグバー -->
                <div class="flex flex-wrap items-center justify-between gap-2 bg-slate-900/80 border border-slate-800 rounded-lg px-2.5 py-1.5">
                  <div class="text-[10px] text-sky-300 font-mono truncate" id="autoHashtagBar">#ぼーとだいがくせい #ボートレース #競艇予想</div>
                  <button onclick="copyAutoHashtags()" class="shrink-0 bg-slate-800 hover:bg-slate-700 text-sky-300 border border-sky-600/40 font-bold px-2 py-0.5 rounded text-[10px]">
                    # タグコピー
                  </button>
                </div>
              </div>

              <!-- 下段：SNS映え 16:9 予想サマリーカード画像（PNG）自動生成スタジオ -->
              <div class="bg-slate-950/80 border border-sky-500/40 rounded-xl p-3 space-y-2.5">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 class="text-xs font-black text-sky-300">🎨 SNS映え「16:9 予想サマリーカード画像（PNG）」自動生成</h2>
                    <span class="text-[10px] text-slate-400">Xタイムライン・note見出し画像に最適な1200×675高画質カード。有料集客用の「買い目ロック版」も1クリック切替！</span>
                  </div>
                  <div class="flex flex-wrap items-center gap-1.5">
                    <select id="snsCardModeSelect" onchange="drawSnsSummaryCard()" class="font-bold text-sky-200 border-sky-500/50 bg-slate-900 rounded px-2 py-1 text-[11px]">
                      <option value="paid_mask" selected>🔒 有料集客カード（買い目マスク・X誘導用）</option>
                      <option value="free_open">📢 無料公開カード（買い目＆フォーメーション全表示）</option>
                      <option value="range_card">💎 オッズ3レンジカード（本命/中穴/万舟）</option>
                    </select>
                    <button onclick="copySnsSummaryCard()" class="bg-sky-500 hover:bg-sky-400 text-slate-950 font-black px-2.5 py-1 rounded text-[11px] shadow">
                      📋 カード画像をコピー
                    </button>
                    <button onclick="downloadSnsSummaryCard()" class="bg-slate-800 hover:bg-slate-700 text-emerald-300 border border-emerald-600/40 font-bold px-2 py-1 rounded text-[11px]">
                      💾 PNG保存
                    </button>
                  </div>
                </div>
                <div class="w-full overflow-x-auto bg-slate-900/70 border border-slate-800 rounded-lg p-2 flex justify-center">
                  <canvas id="snsCardCanvas" width="1200" height="675" class="w-full max-w-[780px] h-auto rounded-lg shadow-xl border border-slate-700"></canvas>
                </div>
              </div>
            </div>
          </details>
        </section>
      </div>
    </main>

    <script>
      // =========================================================
      // BOAT RACE 展開予想シミュレーター PHASE 3 PRO Complete v2.5
      // BUNDLED PREDICTION & LEARNING MODULES
      // =========================================================

      const VENUE_MASTER = {
  "01": { id: "01", code: "kiryu", name: "桐生", water: "淡水", tide: false, inNige: 52.8, desc: "標高高く気圧低い・ダッシュまくりが決まりやすいナイター水面", inMod: -2, makuriMod: 4, sashiMod: 0 },
  "02": { id: "02", code: "toda", name: "戸田", water: "淡水", tide: false, inNige: 44.5, desc: "日本一狭い1M水面・カドまくり・まくり差し超多発の激戦水面", inMod: -8, makuriMod: 9, sashiMod: 1 },
  "03": { id: "03", code: "edogawa", name: "江戸川", water: "汽水", tide: true, inNige: 46.2, desc: "唯一の河川水面・強風高波と上げ潮下げ潮で波乱必至の超難水面", inMod: -6, makuriMod: 7, sashiMod: 5 },
  "04": { id: "04", code: "heiwajima", name: "平和島", water: "海水", tide: true, inNige: 45.8, desc: "東のメッカ・狭い水面と強烈なビル風で差し・抜き逆転が多発", inMod: -7, makuriMod: 5, sashiMod: 8 },
  "05": { id: "05", code: "tamagawa", name: "多摩川", water: "淡水", tide: false, inNige: 54.2, desc: "日本一の静水面・旋回スピードがフルに生きる全速まくり差し水面", inMod: 1, makuriMod: 3, sashiMod: 2 },
  "06": { id: "06", code: "hamanako", name: "浜名湖", water: "汽水", tide: true, inNige: 53.5, desc: "広大な水面・風の影響が大きくスピード戦と差しがバランス良く決まる", inMod: 0, makuriMod: 2, sashiMod: 2 },
  "07": { id: "07", code: "gamagori", name: "蒲郡", water: "海水", tide: true, inNige: 56.4, desc: "ナイター専用・穏やかな海水面でイン信頼度高め・スピード旋回戦", inMod: 3, makuriMod: 0, sashiMod: -1 },
  "08": { id: "08", code: "tokoname", name: "常滑", water: "海水", tide: true, inNige: 54.0, desc: "伊勢湾の風の影響・基本はイン優勢だが風次第でセンター強襲あり", inMod: 1, makuriMod: 1, sashiMod: 0 },
  "09": { id: "09", code: "tsu", name: "津", water: "海水", tide: true, inNige: 55.2, desc: "鈴鹿おろしの強い向かい風・風速によってダッシュまくり急浮上", inMod: 2, makuriMod: 2, sashiMod: 1 },
  "10": { id: "10", code: "mikuni", name: "三国", water: "淡水", tide: false, inNige: 55.8, desc: "広大な1M・追い風ならイン盤石、向かい風ならカドまくり炸裂", inMod: 2, makuriMod: 1, sashiMod: 0 },
  "11": { id: "11", code: "biwako", name: "びわこ", water: "淡水", tide: false, inNige: 51.5, desc: "1M対岸が狭くインがターン膨らみやすい・2C差し・3Cまくり差し名所", inMod: -3, makuriMod: 3, sashiMod: 4 },
  "12": { id: "12", code: "suminoe", name: "住之江", water: "淡水", tide: false, inNige: 58.5, desc: "ボートレースの聖地・硬い淡水でイン逃げ本線・2コース差しが強い", inMod: 5, makuriMod: -2, sashiMod: 2 },
  "13": { id: "13", code: "amagasaki", name: "尼崎", water: "淡水", tide: false, inNige: 57.2, desc: "センターポール水面・静水面でインが回りやすく逃げ信頼度高い", inMod: 4, makuriMod: -1, sashiMod: 0 },
  "14": { id: "14", code: "naruto", name: "鳴門", water: "海水", tide: true, inNige: 50.8, desc: "狭い水路水面・激しい潮流と風・まくりやまくり差しがよく決まる", inMod: -4, makuriMod: 5, sashiMod: 3 },
  "15": { id: "15", code: "marugame", name: "丸亀", water: "海水", tide: true, inNige: 55.5, desc: "ナイター海水面・潮位差で満潮時はイン有利、干潮時は握りマイ優勢", inMod: 2, makuriMod: 1, sashiMod: 1 },
  "16": { id: "16", code: "kojima", name: "児島", water: "海水", tide: true, inNige: 56.0, desc: "瀬戸内海の潮位差大・満潮はイン先マイ独壇場・干潮はまくり浮上", inMod: 3, makuriMod: 0, sashiMod: 0 },
  "17": { id: "17", code: "miyajima", name: "宮島", water: "海水", tide: true, inNige: 57.0, desc: "日本屈指の干満差・満潮時はイン鉄板、干潮時は2C差し＆カド強襲", inMod: 4, makuriMod: -1, sashiMod: 2 },
  "18": { id: "18", code: "tokuyama", name: "徳山", water: "海水", tide: true, inNige: 64.5, desc: "全国屈指のイン逃げ天国・静かな太華湾で本線1着率ダントツ", inMod: 10, makuriMod: -6, sashiMod: -2 },
  "19": { id: "19", code: "shimonoseki", name: "下関", water: "海水", tide: true, inNige: 60.5, desc: "ナイター海水面・イン逃げ実績高く手堅いレースが多い", inMod: 7, makuriMod: -3, sashiMod: 0 },
  "20": { id: "20", code: "wakamatsu", name: "若松", water: "海水", tide: true, inNige: 56.8, desc: "洞海湾の潮位・ナイター水面でイン逃げ基本、風で差し浮上", inMod: 3, makuriMod: 0, sashiMod: 1 },
  "21": { id: "21", code: "ashiya", name: "芦屋", water: "淡水", tide: false, inNige: 65.2, desc: "全国最強のモーニングイン天国・1枠優遇番組と静水面で逃げ鉄板", inMod: 11, makuriMod: -7, sashiMod: -2 },
  "22": { id: "22", code: "fukuoka", name: "福岡", water: "汽水", tide: true, inNige: 52.0, desc: "独特のうねり・1Mスタンド側が狭くインが張りづらい・2C差し聖地", inMod: -3, makuriMod: 1, sashiMod: 7 },
  "23": { id: "23", code: "karatsu", name: "唐津", water: "淡水", tide: false, inNige: 54.5, desc: "日本一広大なピット〜1M・助走距離長くダッシュ勢の伸びが生きる", inMod: 1, makuriMod: 3, sashiMod: 1 },
  "24": { id: "24", code: "omura", name: "大村", water: "海水", tide: true, inNige: 67.5, desc: "発祥の地・イン天国日本一・1コース1着率約70%の絶対王者水面", inMod: 13, makuriMod: -8, sashiMod: -3 }
};

// ボートレース公式6色カラー
const BOAT_COLORS = {
  1: { body: "#ffffff", border: "#94a3b8", innerBorder: "#94a3b8", tip: "#e2e8f0", text: "#0f172a", numText: "#0f172a", line: "#ffffff", name: "白" },
  2: { body: "#111827", border: "#ffffff", innerBorder: "#0f172a", tip: "#ffffff", text: "#ffffff", numText: "#0f172a", line: "#111827", name: "黒" },
  3: { body: "#ef4444", border: "#ffffff", innerBorder: "#b91c1c", tip: "#ffffff", text: "#ffffff", numText: "#dc2626", line: "#ef4444", name: "赤" },
  4: { body: "#2563eb", border: "#ffffff", innerBorder: "#1d4ed8", tip: "#ffffff", text: "#ffffff", numText: "#1d4ed8", line: "#2563eb", name: "青" },
  5: { body: "#facc15", border: "#ffffff", innerBorder: "#ca8a04", tip: "#ffffff", text: "#0f172a", numText: "#a16207", line: "#facc15", name: "黄" },
  6: { body: "#16a34a", border: "#ffffff", innerBorder: "#15803d", tip: "#ffffff", text: "#ffffff", numText: "#15803d", line: "#16a34a", name: "緑" }
};

// 展開タイプ分類マスター
const RACE_TYPE_DEFINITIONS = {
  nige_heavy: { key: "nige_heavy", label: "🛡 イン逃げ濃厚戦", icon: "🛡", badgeClass: "bg-sky-500/20 text-sky-300 border-sky-500/50", desc: "イン艇の実績・ST・壁が盤石。1号艇先マイ押し切りが最有力。" },
  sashi_alert: { key: "sashi_alert", label: "📐 差し警戒戦", icon: "📐", badgeClass: "bg-emerald-500/20 text-emerald-300 border-emerald-500/50", desc: "2コースまたは3コースの差し技量・回り足が強力、またはイン旋回が膨らみやすい水面。" },
  kado_makuri: { key: "kado_makuri", label: "🔥 カドまくり警戒戦", icon: "🔥", badgeClass: "bg-rose-500/20 text-rose-300 border-rose-500/50", desc: "4カドがST優勢で3Cカド受けが凹み気味。カド一撃まくり強襲に厳重警戒。" },
  center_makuri: { key: "center_makuri", label: "🔥 センターまくり戦", icon: "🔥", badgeClass: "bg-orange-500/20 text-orange-300 border-orange-500/50", desc: "3コースが握って攻める展開。イン抵抗により1Mが外へもつれやすい。" },
  makurisashi_strike: { key: "makurisashi_strike", label: "⚡ まくり差し強襲戦", icon: "⚡", badgeClass: "bg-amber-500/20 text-amber-300 border-amber-500/50", desc: "センター〜外枠が鋭いスピード旋回でインの懐を割って突き抜ける展開。" },
  chaotic_battle: { key: "chaotic_battle", label: "🌀 混戦・もつれ戦", icon: "🌀", badgeClass: "bg-purple-500/20 text-purple-300 border-purple-500/50", desc: "各艇の機力・STが拮抗。1マーク旋回の僅かな差で着順が大きく入れ替わる。" },
  extreme_upset: { key: "extreme_upset", label: "💥 大荒れ波乱警戒戦", icon: "💥", badgeClass: "bg-red-600/30 text-red-200 border-red-500 animate-pulse", desc: "イン脆い・F持ち・悪天候・機力下剋上が重複。万舟券・高配当チャンス大！" }
};

// 荒れ指数 (Upset Index 0~100) 水準
const UPSET_LEVELS = [
  { max: 35, label: "堅い", color: "text-sky-400", bg: "bg-sky-500/20", desc: "イン信頼度高く波乱要素極小。本線中心推奨。" },
  { max: 65, label: "中穴", color: "text-amber-400", bg: "bg-amber-500/20", desc: "センター仕掛けや差し逆転の余地あり。中穴ヒモ荒れ警戒。" },
  { max: 100, label: "大荒れ警戒", color: "text-rose-400 font-black", bg: "bg-rose-500/20", desc: "イン崩壊・高配当期待値急上昇。穴目積極狙い推奨。" }
];

// オッズ期待値判定基準
const EV_LEVELS = {
  super: { min: 1.50, label: "🔥 超期待値", badge: "bg-rose-600 text-white font-black", desc: "出現率に対してオッズが非常に甘く、長期回収率向上の最優先買い目" },
  good: { min: 1.10, label: "✅ 期待値あり", badge: "bg-emerald-600 text-white font-bold", desc: "回収率110%超えが狙える適正以上のバリュー目" },
  fair: { min: 0.85, label: "⚖️ 適正水準", badge: "bg-slate-700 text-slate-200", desc: "出現率とオッズのバランスが取れた標準目" },
  overpopular: { max: 0.85, label: "⚠ 過剰人気", badge: "bg-amber-900/60 text-amber-300 border border-amber-600/50", desc: "的中率はあるがオッズが低すぎて期待値がマイナスの目" }
};

// 初期ボートデータ（毒島・馬場・峰・菊地・池田・茅原）
const DEFAULT_BOATS_DATA = {
  1: { id: 1, name: "毒島 誠", branch: "群馬", rank: "A1", winRate: 7.82, localWin: 7.95, g1Win: 7.74, g1CourseWin: 76.5, courseWin: 74.2, courseTri: 88.5, avgSt: 0.12, seriesSt: 0.11, seriesScore: 8.5, fCount: 0, weight: 51.5, motorNo: 42, motorBi: 46.8, exTime: 6.71, oriExTime: 6.64, visSlit: 4, visTurn: 4, partsReplace: "none", tilt: -0.5, sashiRate: 8.0, makuriRate: 74.2, makurisashiRate: 0.0, waitRentaiRate: 91.0, nigashi: 52.0, nigashiTri: 72.0, manualTactic: "auto" },
  2: { id: 2, name: "馬場 貴也", branch: "滋賀", rank: "A1", winRate: 7.98, localWin: 8.10, g1Win: 7.88, g1CourseWin: 24.5, courseWin: 26.8, courseTri: 78.4, avgSt: 0.13, seriesSt: 0.14, seriesScore: 7.8, fCount: 0, weight: 51.0, motorNo: 15, motorBi: 41.2, exTime: 6.74, oriExTime: 6.68, visSlit: 3, visTurn: 5, partsReplace: "none", tilt: -0.5, sashiRate: 24.5, makuriRate: 6.2, makurisashiRate: 0.0, waitRentaiRate: 78.0, nigashi: 62.5, nigashiTri: 84.0, manualTactic: "auto" },
  3: { id: 3, name: "峰 竜太", branch: "佐賀", rank: "A1", winRate: 8.45, localWin: 8.60, g1Win: 8.32, g1CourseWin: 28.0, courseWin: 29.5, courseTri: 82.0, avgSt: 0.11, seriesSt: 0.12, seriesScore: 9.1, fCount: 0, weight: 51.2, motorNo: 63, motorBi: 48.5, exTime: 6.69, oriExTime: 6.61, visSlit: 4, visTurn: 5, partsReplace: "ring2", tilt: -0.5, sashiRate: 10.5, makuriRate: 15.2, makurisashiRate: 22.8, waitRentaiRate: 82.0, nigashi: 48.0, nigashiTri: 68.0, manualTactic: "auto" },
  4: { id: 4, name: "菊地 孝平", branch: "静岡", rank: "A1", winRate: 7.55, localWin: 7.62, g1Win: 7.42, g1CourseWin: 22.0, courseWin: 24.0, courseTri: 72.5, avgSt: 0.09, seriesSt: 0.08, seriesScore: 7.2, fCount: 0, weight: 52.0, motorNo: 28, motorBi: 43.0, exTime: 6.72, oriExTime: 6.66, visSlit: 5, visTurn: 3, partsReplace: "carrier", tilt: 0.0, sashiRate: 6.0, makuriRate: 24.5, makurisashiRate: 16.5, waitRentaiRate: 72.0, nigashi: 45.0, nigashiTri: 65.0, manualTactic: "auto" },
  5: { id: 5, name: "池田 浩二", branch: "愛知", rank: "A1", winRate: 7.76, localWin: 7.85, g1Win: 7.68, g1CourseWin: 12.5, courseWin: 14.2, courseTri: 68.0, avgSt: 0.14, seriesSt: 0.13, seriesScore: 7.5, fCount: 0, weight: 52.5, motorNo: 51, motorBi: 39.5, exTime: 6.75, oriExTime: 6.70, visSlit: 3, visTurn: 4, partsReplace: "none", tilt: -0.5, sashiRate: 5.5, makuriRate: 4.0, makurisashiRate: 16.0, waitRentaiRate: 68.0, nigashi: 50.0, nigashiTri: 70.0, manualTactic: "auto" },
  6: { id: 6, name: "茅原 悠紀", branch: "岡山", rank: "A1", winRate: 7.88, localWin: 7.92, g1Win: 7.75, g1CourseWin: 6.8, courseWin: 8.5, courseTri: 62.0, avgSt: 0.13, seriesSt: 0.15, seriesScore: 8.0, fCount: 0, weight: 51.8, motorNo: 34, motorBi: 42.8, exTime: 6.77, oriExTime: 6.71, visSlit: 3, visTurn: 5, partsReplace: "piston2", tilt: -0.5, sashiRate: 4.0, makuriRate: 3.5, makurisashiRate: 8.0, waitRentaiRate: 62.0, nigashi: 46.0, nigashiTri: 66.0, manualTactic: "auto" }
};

const STORAGE_KEYS = {
  VENUE_LEARNING_PREFIX: "BOATRACE_VENUE_DB_",
  LEARNED_PARAMS: "BOATRACE_LEARNED_PARAMS",
  REVIEW_LOGS: "BOATRACE_REVIEW_LOGS",
  UI_MODE: "BOATRACE_UI_MODE",
  USER_BETS: "BOATRACE_USER_BETS",
  SIM_SETTINGS: "BOATRACE_SIM_SETTINGS"
};

const StorageManager = {
  get(key, defaultValue = null) {
    try {
      const item = localStorage.getItem(key);
      if (item === null || item === undefined) return defaultValue;
      return JSON.parse(item);
    } catch (e) {
      console.warn(`[StorageManager] Failed to read ${key}:`, e);
      return defaultValue;
    }
  },
  set(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (e) {
      console.warn(`[StorageManager] Failed to write ${key}:`, e);
      return false;
    }
  },
  remove(key) {
    try {
      localStorage.removeItem(key);
      return true;
    } catch (e) {
      return false;
    }
  },
  getVenueStats(venueCode) {
    const key = `${STORAGE_KEYS.VENUE_LEARNING_PREFIX}${venueCode}`;
    const defaultStats = {
      venueCode, sampleCount: 0, nigeCount: 0, sashiCount: 0, makuriCount: 0,
      makurisashiCount: 0, nukiCount: 0, dochuCount: 0, nigeRate: 0, sashiRate: 0,
      makuriRate: 0, makurisashiRate: 0, nukiRate: 0, dochuRate: 0, updatedAt: null
    };
    return this.get(key, defaultStats);
  },
  saveVenueStats(venueCode, stats) {
    const key = `${STORAGE_KEYS.VENUE_LEARNING_PREFIX}${venueCode}`;
    stats.updatedAt = new Date().toISOString();
    return this.set(key, stats);
  },
  recordVenueRaceResult(venueCode, kimarite, dochuType = "none") {
    const stats = this.getVenueStats(venueCode);
    stats.sampleCount += 1;
    if (kimarite === "nige") stats.nigeCount += 1;
    else if (kimarite === "sashi") stats.sashiCount += 1;
    else if (kimarite === "makuri") stats.makuriCount += 1;
    else if (kimarite === "makurisashi") stats.makurisashiCount += 1;
    else if (kimarite === "nuki") stats.nukiCount += 1;
    if (dochuType && dochuType !== "none") stats.dochuCount += 1;
    stats.nigeRate = Math.round((stats.nigeCount / stats.sampleCount) * 1000) / 10;
    stats.sashiRate = Math.round((stats.sashiCount / stats.sampleCount) * 1000) / 10;
    stats.makuriRate = Math.round((stats.makuriCount / stats.sampleCount) * 1000) / 10;
    stats.makurisashiRate = Math.round((stats.makurisashiCount / stats.sampleCount) * 1000) / 10;
    stats.nukiRate = Math.round((stats.nukiCount / stats.sampleCount) * 1000) / 10;
    stats.dochuRate = Math.round((stats.dochuCount / stats.sampleCount) * 1000) / 10;
    this.saveVenueStats(venueCode, stats);
    return stats;
  },
  getReviewLogs() { return this.get(STORAGE_KEYS.REVIEW_LOGS, []); },
  saveReviewLogs(logs) { return this.set(STORAGE_KEYS.REVIEW_LOGS, logs); },
  appendReviewLog(entry) {
    const logs = this.getReviewLogs();
    logs.unshift(entry);
    this.saveReviewLogs(logs);
    return logs;
  },
  getLearnedParams() { return this.get(STORAGE_KEYS.LEARNED_PARAMS, null); },
  saveLearnedParams(params) { return this.set(STORAGE_KEYS.LEARNED_PARAMS, params); },
  getUIMode() { return this.get(STORAGE_KEYS.UI_MODE, "pro"); },
  setUIMode(mode) { return this.set(STORAGE_KEYS.UI_MODE, mode); }
};

const RaceAnalyzer = {
  calculateSTAdvantage(courseEval) {
    const arr = Object.values(courseEval);
    const avgST = arr.reduce((acc, c) => acc + c.expectedSt, 0) / arr.length;
    const result = {};
    for (let c = 1; c <= 6; c++) {
      const cur = courseEval[c];
      const diffFromAvg = Math.round((avgST - cur.expectedSt) * 1000) / 1000;
      let innerStepAdvantage = 0;
      if (c >= 2) {
        innerStepAdvantage = Math.round((courseEval[c - 1].expectedSt - cur.expectedSt) * 1000) / 1000;
      }
      const stScore = Math.round(diffFromAvg * 300 + (c >= 2 ? innerStepAdvantage * 180 : 0));
      result[c] = {
        courseNo: c, boatId: cur.boatId, expectedSt: cur.expectedSt,
        diffFromAvg, innerStepAdvantage, stScore, isFastest: false,
        label: diffFromAvg >= 0.04 ? "🚀 超抜ST" : diffFromAvg >= 0.02 ? "⚡ 好ST優勢" : diffFromAvg <= -0.03 ? "⚠️ ST遅れ凹み" : "並ST"
      };
    }
    let fastestC = 1, minST = 999;
    for (let c = 1; c <= 6; c++) {
      if (result[c].expectedSt < minST) { minST = result[c].expectedSt; fastestC = c; }
    }
    result[fastestC].isFastest = true;
    return { avgST: Math.round(avgST * 1000) / 1000, details: result };
  },

  calculateCompositeMotorIndex(b, exRank = 3, avgExTime = 6.74) {
    let score = 50.0;
    const mBi = b.motorBi || 35.0;
    score += (mBi - 35.0) * 1.15;
    const rankBonus = [10, 6, 2, -2, -5, -8][exRank - 1] ?? 0;
    score += rankBonus;
    const exTime = b.exTime || 6.74;
    score += (avgExTime - exTime) * 140;
    score += ((b.visSlit || 3) - 3) * 3.8;
    score += ((b.visTurn || 3) - 3) * 4.2;
    if (b.partsReplace === "ring2") score += 2.5;
    else if (b.partsReplace === "piston2") score += 2.0;
    else if (b.partsReplace === "carrier") score += 3.5;
    else if (b.partsReplace === "electric") score += 1.5;
    if ((b.tilt || -0.5) >= 0.5) score += 2.5;
    score = Math.max(25.0, Math.min(98.0, Math.round(score * 10) / 10));
    let grade = "C", color = "text-slate-300", bg = "bg-slate-700/60";
    if (score >= 80.0) { grade = "S"; color = "text-amber-300 font-black"; bg = "bg-amber-500/20 border-amber-400/50"; }
    else if (score >= 68.0) { grade = "A"; color = "text-rose-300 font-bold"; bg = "bg-rose-500/20 border-rose-400/50"; }
    else if (score >= 54.0) { grade = "B"; color = "text-sky-300 font-bold"; bg = "bg-sky-500/20 border-sky-400/50"; }
    else if (score >= 42.0) { grade = "C"; color = "text-emerald-300"; bg = "bg-emerald-500/20 border-emerald-400/50"; }
    else { grade = "D"; color = "text-slate-400"; bg = "bg-slate-800 border-slate-700"; }
    return { score, grade, color, bg };
  },

  calculateUpsetIndex(courseEval, venue, windSpeed, wave, deepIn) {
    let upsetScore = 30.0;
    const c1 = courseEval[1], c2 = courseEval[2];
    const inWin = c1.effCourseWin || 50.0;
    if (inWin < 45.0) upsetScore += (45.0 - inWin) * 0.9;
    if (inWin > 65.0) upsetScore -= (inWin - 65.0) * 0.7;
    if (c1.b.fCount >= 1) upsetScore += c1.b.fCount * 12.0;
    if (deepIn === "deep") upsetScore += 16.0;
    else if (deepIn === "semi") upsetScore += 8.0;
    const sts = Object.values(courseEval).map(x => x.expectedSt);
    const mean = sts.reduce((a, b) => a + b, 0) / sts.length;
    const variance = sts.reduce((a, b) => a + Math.pow(b - mean, 2), 0) / sts.length;
    upsetScore += Math.sqrt(variance) * 350;
    const inMotor = c1.b.motorBi || 35.0;
    const outerBestMotor = Math.max(courseEval[4].b.motorBi, courseEval[5].b.motorBi, courseEval[6].b.motorBi);
    if (outerBestMotor - inMotor >= 10.0) upsetScore += (outerBestMotor - inMotor) * 0.8;
    if (c2.b.nigashi < 46.0) upsetScore += 6.0;
    if (c2.b.fCount >= 1) upsetScore += 7.0;
    if (windSpeed >= 5) upsetScore += windSpeed * 2.0;
    if (wave >= 5) upsetScore += wave * 1.5;
    if (["02", "03", "04", "14"].includes(venue.id)) upsetScore += 6.0;
    if (["18", "21", "24"].includes(venue.id)) upsetScore -= 8.0;
    upsetScore = Math.max(5, Math.min(99, Math.round(upsetScore)));
    let levelObj = UPSET_LEVELS[0];
    for (const lvl of UPSET_LEVELS) {
      if (upsetScore <= lvl.max) { levelObj = lvl; break; }
    }
    return { score: upsetScore, ...levelObj };
  },

  classifyRaceType(courseEval, upsetIndex, kadoCourse, windDir, windSpeed) {
    const c1 = courseEval[1], c2 = courseEval[2], c3 = courseEval[3], c4 = courseEval[4];
    const kadoObj = courseEval[kadoCourse] || c4;
    if (upsetIndex.score >= 68) {
      return { ...RACE_TYPE_DEFINITIONS.extreme_upset, rationale: `荒れ指数${upsetIndex.score}点の波乱レース。インの信頼度低下・F持ちまたは荒天による壁崩壊で外枠の突き抜け・万舟券警戒。` };
    }
    if (kadoObj.attackType === "makuri" || (kadoObj.expectedSt <= courseEval[Math.max(1, kadoCourse - 1)].expectedSt - 0.03 && kadoObj.effMakuriRate >= 16.0)) {
      return { ...RACE_TYPE_DEFINITIONS.kado_makuri, rationale: `${kadoCourse}カド（${kadoObj.b.name}）がST優勢で内隣が凹み気味。ダッシュの利を生かしたカド一撃まくり強襲に最大警戒。` };
    }
    if (c3.attackType === "makuri" || (c3.expectedSt <= c2.expectedSt - 0.03 && c3.effMakuriRate >= 18.0)) {
      return { ...RACE_TYPE_DEFINITIONS.center_makuri, rationale: `3コース（${c3.b.name}）が2コースよりST踏み込み優勢。ツケマイ・ジカまくりでインとやり合う展開。` };
    }
    if (c3.attackType === "makurisashi" || courseEval[5].attackType === "makurisashi" || (windDir === "head" && windSpeed >= 3 && c3.effMsRate >= 18.0)) {
      const msBoat = c3.effMsRate >= courseEval[5].effMsRate ? c3 : courseEval[5];
      return { ...RACE_TYPE_DEFINITIONS.makurisashi_strike, rationale: `${msBoat.courseNo}コース（${msBoat.b.name}）の鋭い回り足と向かい風が合致。1マークでインの懐を突き抜けるスピードまくり差し戦。` };
    }
    if (c2.attackType === "sashi" && (c2.effSashiRate >= 22.0 || windDir === "tail" || c1.effCourseWin <= 52.0)) {
      return { ...RACE_TYPE_DEFINITIONS.sashi_alert, rationale: `2コース（${c2.b.name}）の差し成功率が高く、インのターン膨らみをブイ際スレスレで捕らえる差し逆転警戒。` };
    }
    if (c1.effCourseWin >= 60.0 && c2.b.nigashi >= 50.0 && c1.b.fCount === 0) {
      return { ...RACE_TYPE_DEFINITIONS.nige_heavy, rationale: `1コース（${c1.b.name}）の実績・STが安定し、2コースの壁も厚い。1マーク先マイ押し切りが本線濃厚。` };
    }
    return { ...RACE_TYPE_DEFINITIONS.chaotic_battle, rationale: `各艇の機力・STが接近しており、1マークの初動ひとつで着順が激しく入れ替わるもつれ戦。` };
  },

  findSimilarRaces(venue, grade, windSpeed, c1WinRate, venueStats = null) {
    const baseIn = venueStats && venueStats.sampleCount >= 5 ? venueStats.nigeRate : venue.inNige;
    const baseSashi = venueStats && venueStats.sampleCount >= 5 ? venueStats.sashiRate : (15 + venue.sashiMod);
    const baseMakuri = venueStats && venueStats.sampleCount >= 5 ? venueStats.makuriRate : (14 + venue.makuriMod);
    const baseMs = venueStats && venueStats.sampleCount >= 5 ? venueStats.makurisashiRate : 11.5;
    const sampleSize = Math.max(28, (venueStats ? venueStats.sampleCount * 4 : 0) + 72 + Math.floor(Math.random() * 24));
    const adjIn = Math.min(88, Math.max(30, Math.round((baseIn + (c1WinRate - 7.0) * 3.5 - (windSpeed >= 4 ? 4 : 0)) * 10) / 10));
    const adjMakuri = Math.min(45, Math.max(6, Math.round((baseMakuri + (windSpeed >= 4 ? 4.5 : 0)) * 10) / 10));
    const adjSashi = Math.min(40, Math.max(8, Math.round(baseSashi * 10) / 10));
    const adjMs = Math.min(35, Math.max(6, Math.round(baseMs * 10) / 10));
    return { matchCount: sampleSize, nigeRate: adjIn, makuriRate: adjMakuri, sashiRate: adjSashi, makurisashiRate: adjMs };
  }
};

function randn() {
  let u = 0, v = 0;
  while (u === 0) u = Math.random();
  while (v === 0) v = Math.random();
  return Math.sqrt(-2.0 * Math.log(u)) * Math.cos(2.0 * Math.PI * v);
}

const LearningEngine = {
  getVenueEmpiricalBias(venueCode) {
    const stats = StorageManager.getVenueStats(venueCode);
    if (!stats || stats.sampleCount < 3) {
      const defaultVenue = VENUE_MASTER[venueCode] || VENUE_MASTER["04"];
      return { sampleCount: 0, inMod: defaultVenue.inMod, makuriMod: defaultVenue.makuriMod, sashiMod: defaultVenue.sashiMod, waitBonus: 0, isCustomLearned: false };
    }
    const inMod = Math.round((stats.nigeRate - 54.0) * 0.45);
    const makuriMod = Math.round((stats.makuriRate - 15.0) * 0.55);
    const sashiMod = Math.round((stats.sashiRate - 14.0) * 0.50);
    const waitBonus = Math.max(0, Math.min(25, Math.round((stats.dochuRate - 15.0) * 0.65)));
    return { sampleCount: stats.sampleCount, inMod, makuriMod, sashiMod, waitBonus, nigeRate: stats.nigeRate, makuriRate: stats.makuriRate, sashiRate: stats.sashiRate, msRate: stats.makurisashiRate, isCustomLearned: true };
  },
  optimizeWeightsFromLogs() {
    const logs = StorageManager.getReviewLogs();
    if (!Array.isArray(logs) || logs.length === 0) {
      return { w_course: 100, w_exhibit: 100, w_motor: 100, w_slit: 100, sampleCount: 0, hitRate: 0, dochuRate: 0, notes: "蓄積データがまだありません。初期標準値(100%)で動作します。" };
    }
    const total = logs.length;
    const hitCount = logs.filter(x => x.isHit).length;
    const dochuCount = logs.filter(x => x.dochuType && x.dochuType !== "none").length;
    const makuriCount = logs.filter(x => x.kimarite === "makuri" || x.firstMarkPat === "center_makuri_atk" || x.firstMarkPat === "c2_makuri_atk").length;
    const sashiCount = logs.filter(x => x.kimarite === "sashi" || x.kimarite === "makurisashi").length;
    const turnReasonCount = logs.filter(x => x.dochuReason === "turn_power" || x.dochuReason === "racer_skill").length;
    const hitRate = Math.round((hitCount / total) * 1000) / 10;
    const dochuRatio = dochuCount / total;
    const makuriRatio = makuriCount / total;
    const sashiRatio = sashiCount / total;
    const w_course = Math.min(180, Math.max(70, Math.round((100 + (sashiRatio - 0.22) * 90 + (hitRate >= 50 ? 10 : -10)) / 5) * 5));
    const w_exhibit = Math.min(195, Math.max(75, Math.round((105 + dochuRatio * 75 + (turnReasonCount / total) * 50) / 5) * 5));
    const w_motor = Math.min(190, Math.max(75, Math.round((100 + dochuRatio * 65 + sashiRatio * 35) / 5) * 5));
    const w_slit = Math.min(195, Math.max(75, Math.round((100 + (makuriRatio - 0.18) * 140) / 5) * 5));
    const optimized = { w_course, w_exhibit, w_motor, w_slit, sampleCount: total, hitRate, dochuRate: Math.round(dochuRatio * 1000) / 10, notes: `全${total}レース分析完了（的中率${hitRate}%・道中逆転率${Math.round(dochuRatio * 100)}%）。各重み付けを自動最適化しました。` };
    StorageManager.saveLearnedParams(optimized);
    return optimized;
  }
};

const UIManager = {
  renderRaceTypeHeader(raceType, upsetIndex, containerId = "raceTypeBadgeContainer") {
    const el = document.getElementById(containerId);
    if (!el) return;
    el.innerHTML = `
      <div class="flex flex-wrap items-center justify-between gap-2 bg-slate-900 border border-slate-700/80 rounded-xl p-3 shadow-lg">
        <div class="flex items-center gap-3">
          <span class="text-2xl">${raceType.icon}</span>
          <div>
            <div class="flex items-center gap-2">
              <span class="text-xs font-bold text-slate-400">AI展開タイプ判定:</span>
              <span class="px-2.5 py-0.5 rounded-full text-xs font-black border ${raceType.badgeClass}">${raceType.label}</span>
            </div>
            <p class="text-[11px] text-slate-300 mt-0.5">${raceType.rationale}</p>
          </div>
        </div>
        <div class="flex items-center gap-3 bg-slate-950/70 border border-slate-800 rounded-lg px-3 py-1.5">
          <div class="text-right">
            <div class="text-[10px] text-slate-400 font-bold">荒れ指数 (0〜100)</div>
            <div class="text-xs font-bold ${upsetIndex.color}">
              <span class="text-lg font-black font-mono">${upsetIndex.score}</span> / 100 [${upsetIndex.label}]
            </div>
          </div>
          <div class="w-16 bg-slate-800 h-2.5 rounded-full overflow-hidden border border-slate-700">
            <div class="h-full ${upsetIndex.score >= 66 ? "bg-rose-500" : upsetIndex.score >= 35 ? "bg-amber-500" : "bg-sky-500"}" style="width: ${upsetIndex.score}%"></div>
          </div>
        </div>
      </div>
    `;
  },
  applyUIMode(mode = "pro") {
    const proElements = document.querySelectorAll(".ui-mode-pro-only");
    const beginnerElements = document.querySelectorAll(".ui-mode-beginner-only");
    if (mode === "beginner") {
      proElements.forEach(el => el.classList.add("hidden"));
      beginnerElements.forEach(el => el.classList.remove("hidden"));
    } else {
      proElements.forEach(el => el.classList.remove("hidden"));
      beginnerElements.forEach(el => el.classList.add("hidden"));
    }
    StorageManager.setUIMode(mode);
  }
};

      window.VENUE_MASTER = VENUE_MASTER;
      window.BOAT_COLORS = BOAT_COLORS;
      window.StorageManager = StorageManager;
      window.RaceAnalyzer = RaceAnalyzer;
      window.LearningEngine = LearningEngine;
      window.UIManager = UIManager;

      const INITIAL_SERVER_DATA = __INJECTED_SERVER_DATA__;

      let boatsData = (typeof DEFAULT_BOATS_DATA !== 'undefined' && DEFAULT_BOATS_DATA) ? JSON.parse(JSON.stringify(DEFAULT_BOATS_DATA)) : {};
      let liveOddsMap = {};
      let settledPayoutInfo = null;
      let learnedBias = { inModAdj: 0, makuriModAdj: 0, sashiModAdj: 0, makurisashiModAdj: 0, waitBonusAdj: 0, sampleCount: 0 };
      const INJECTED_SERVER_LOGS = []; // __INJECTED_SERVER_LOGS_MARKER__
      let inMemoryReviewLogs = [];

      function safeGetStorage(key) {
        try { const v = window.localStorage.getItem(key); if (v !== null) return v; } catch (e) {}
        try { if (window.parent && window.parent !== window && window.parent.localStorage) { const v = window.parent.localStorage.getItem(key); if (v !== null) return v; } } catch (e) {}
        try { const v = window.sessionStorage.getItem(key); if (v !== null) return v; } catch (e) {}
        try { if (window.parent && window.parent.__BOATRACE_MEM_STORE__ && key in window.parent.__BOATRACE_MEM_STORE__) return window.parent.__BOATRACE_MEM_STORE__[key]; } catch (e) {}
        try { if (window.__BOATRACE_MEM_STORE__ && key in window.__BOATRACE_MEM_STORE__) return window.__BOATRACE_MEM_STORE__[key]; } catch (e) {}
        return null;
      }

      function safeSetStorage(key, val) {
        try { window.localStorage.setItem(key, val); } catch (e) {}
        try { if (window.parent && window.parent !== window && window.parent.localStorage) window.parent.localStorage.setItem(key, val); } catch (e) {}
        try { window.sessionStorage.setItem(key, val); } catch (e) {}
        try {
          if (window.parent) {
            window.parent.__BOATRACE_MEM_STORE__ = window.parent.__BOATRACE_MEM_STORE__ || {};
            window.parent.__BOATRACE_MEM_STORE__[key] = val;
          }
        } catch (e) {}
        window.__BOATRACE_MEM_STORE__ = window.__BOATRACE_MEM_STORE__ || {};
        window.__BOATRACE_MEM_STORE__[key] = val;
      }

      function loadMergedReviewLogs() {
        let logs = [];
        try {
          const raw = safeGetStorage("BOATRACE_REVIEW_LOGS");
          if (raw) {
            const parsed = JSON.parse(raw);
            if (Array.isArray(parsed)) logs = parsed;
          }
        } catch (e) {}
        if (inMemoryReviewLogs.length > 0) {
          const sig = (x) => `${x.raceDate || ""}_${x.venue}_${x.raceNo}_${x.actualCombo}_${x.seriesName || ""}`;
          const seen = new Set(logs.map(sig));
          inMemoryReviewLogs.forEach(item => {
            if (!seen.has(sig(item))) { logs.unshift(item); seen.add(sig(item)); }
          });
        }
        if (Array.isArray(INJECTED_SERVER_LOGS) && INJECTED_SERVER_LOGS.length > 0) {
          const sig = (x) => `${x.raceDate || ""}_${x.venue}_${x.raceNo}_${x.actualCombo}_${x.seriesName || ""}`;
          const seen = new Set(logs.map(sig));
          INJECTED_SERVER_LOGS.forEach(item => {
            if (!seen.has(sig(item))) { logs.push(item); seen.add(sig(item)); }
          });
        }
        inMemoryReviewLogs = logs;
        return logs;
      }
      let allDetailsOpen = false;
      let latestReportParts = { free: "", paid: "", full: "" };
      let latestSimContext = null;

      function isG1ModeActive() {
        const grade = document.getElementById("raceGradeSelect")?.value || "ippan";
        const g1RuleChk = document.getElementById("f_g1OnlyRule")?.checked ?? true;
        return g1RuleChk && ["G1", "PG1", "SG"].includes(grade);
      }

      function computeEstimatedG1Fields(b, id) {
        const winRate = Number(b.winRate || 5.5);
        const localWin = Number(b.localWin || winRate);
        const triRate = Number(b.triRate || 50.0);
        const avgSt = Number(b.avgSt || 0.16);
        const grade = b.grade || "A1";
        const gf = grade === "A1" ? 0.92 : grade === "A2" ? 0.80 : 0.70;
        let g1Win = 5.0;
        if (winRate >= 7.5) g1Win = Math.max(5.2, (winRate - 7.0) * 1.15 + 6.45) * (grade === "A1" ? 1.0 : 0.88);
        else if (winRate >= 6.5) g1Win = Math.max(4.6, (winRate - 6.5) * 1.10 + 5.35) * (gf / 0.92);
        else g1Win = Math.max(3.8, winRate * 0.78 * gf);
        g1Win = Math.round(g1Win * 100) / 100;
        const g1Local = Math.round(Math.max(3.8, g1Win + (localWin - winRate) * 0.75) * 100) / 100;
        const ratio = Math.max(0.45, Math.min(1.45, g1Win / 6.3));
        const map1st = { 1: 62.0, 2: 16.5, 3: 15.0, 4: 13.5, 5: 7.5, 6: 3.5 };
        const g1CWin = Math.round(Math.min(88.0, Math.max(1.5, (map1st[id] || 10) * ratio)) * 10) / 10;
        const g1CTri = Math.round(Math.min(90.0, Math.max(15.0, triRate * 0.86 + (4 - id) * 4.2)) * 10) / 10;
        const g1St = Math.round(Math.max(0.09, Math.min(0.22, avgSt - (grade === "A1" ? 0.01 : 0.0))) * 100) / 100;

        const skill = Math.max(0.55, Math.min(1.45, winRate / 6.1));
        const stBoost = Math.max(0.75, Math.min(1.35, (0.17 - avgSt) * 8.0 + 1.0));
        const baseSashi = { 1: 3.5, 2: 14.2, 3: 3.8, 4: 3.2, 5: 1.6, 6: 1.0 }[id] || 3.0;
        const baseMakuri = { 1: 68.0, 2: 5.4, 3: 8.2, 4: 7.8, 5: 2.4, 6: 1.0 }[id] || 4.0;
        const baseMs = { 1: 0.5, 2: 1.2, 3: 7.2, 4: 6.4, 5: 6.8, 6: 2.6 }[id] || 3.0;
        const baseWait = { 1: 18.0, 2: 46.0, 3: 44.0, 4: 45.0, 5: 42.0, 6: 31.0 }[id] || 35.0;

        const sashiRate = Math.round(Math.min(45.0, Math.max(0.5, baseSashi * skill)) * 10) / 10;
        const makuriRate = Math.round(Math.min(id === 1 ? 92.0 : 38.0, Math.max(0.5, baseMakuri * skill * (id === 1 ? 1.0 : stBoost))) * 10) / 10;
        const makurisashiRate = Math.round(Math.min(38.0, Math.max(0.5, baseMs * skill * stBoost)) * 10) / 10;
        const waitRentaiRate = Math.round(Math.min(85.0, Math.max(12.0, baseWait * (0.65 + triRate / 140.0))) * 10) / 10;

        return {
          g1WinRate: g1Win, g1LocalWin: g1Local, g1CourseWin: g1CWin, g1CourseTri: g1CTri, g1AvgSt: g1St,
          sashiRate: b.sashiRate ?? sashiRate,
          makuriRate: b.makuriRate ?? makuriRate,
          makurisashiRate: b.makurisashiRate ?? makurisashiRate,
          waitRentaiRate: b.waitRentaiRate ?? waitRentaiRate
        };
      }

      function getActiveFactors() {
        return {
          winRate: true, localWin: true, g1OnlyRule: true,
          ladiesRule: true, seriesScore: true, weight: true,
          courseWin: true, courseTri: true, courseKimarite: true,
          nigashi: true, nigashiTri: true, motorBi: true,
          exTimeRank: true, oriTimeRank: true, vis: true,
          partsTilt: true, avgSt: true, seriesSt: true,
          fCount: true, env: true
        };
      }

      function getCategoryWeights() {
        return { wc: 1.0, we: 1.0, wm: 1.0, ws: 1.0 };
      }

      function calcSimLearnedPack(list) {
        const total = list.length;
        const nigeCnt = list.filter(x => x.kimarite === "nige").length;
        const m1MakuriAtkCnt = list.filter(x => ["center_makuri_atk", "center_nosqueeze_atk", "c2_makuri_atk", "clash_wait"].includes(x.firstMarkPat) || x.kimarite === "makuri").length;
        const sashiCnt = list.filter(x => x.kimarite === "sashi").length;
        const makurisashiCnt = list.filter(x => x.kimarite === "makurisashi" || ["center_ms_atk", "outer_ms_atk"].includes(x.firstMarkPat)).length;
        const dochuOvertakeCnt = list.filter(x => x.dochuType && x.dochuType !== "none" && x.dochuType !== "accident_freeze").length;
        const turnPowerCnt = list.filter(x => x.dochuReason === "turn_power" || x.dochuReason === "racer_skill").length;
        const clashWaitCnt = list.filter(x => x.firstMarkPat === "clash_wait").length;
        const thirdMissCnt = list.filter(x => x.missedThirdOnly).length;

        const nigeRatio = nigeCnt / total;
        const makuriRatio = m1MakuriAtkCnt / total;
        const sashiRatio = sashiCnt / total;
        const makurisashiRatio = makurisashiCnt / total;
        const dochuRatio = dochuOvertakeCnt / total;

        const w_course = Math.min(180, Math.max(70, Math.round((100 + (sashiRatio + makurisashiRatio - 0.25) * 85 + (nigeRatio - 0.50) * 35) / 5) * 5));
        const w_exhibit = Math.min(190, Math.max(80, Math.round((105 + dochuRatio * 55 + (turnPowerCnt / total) * 45) / 5) * 5));
        const w_motor = Math.min(190, Math.max(80, Math.round((100 + dochuRatio * 60 + (sashiRatio + makurisashiRatio) * 35) / 5) * 5));
        const w_slit = Math.min(190, Math.max(80, Math.round((100 + (makuriRatio - 0.20) * 130 + makurisashiRatio * 35) / 5) * 5));

        return {
          count: total,
          hitRate: Math.round((list.filter(x => x.isHit).length / total) * 100),
          dochuRate: Math.round(dochuRatio * 100),
          weights: { w_course, w_exhibit, w_motor, w_slit },
          inModAdj: Math.round((nigeRatio - 0.52) * 24),
          makuriModAdj: Math.round((makuriRatio - 0.22) * 28),
          sashiModAdj: Math.round((sashiRatio - 0.16) * 26),
          makurisashiModAdj: Math.round((makurisashiRatio - 0.14) * 30),
          waitBonusAdj: Math.min(22, thirdMissCnt * 5 + clashWaitCnt * 6 + dochuOvertakeCnt * 3)
        };
      }

      function rebuildLearnedParamsFromLogs(logs) {
        if (!Array.isArray(logs) || logs.length === 0) return null;
        const globalPack = calcSimLearnedPack(logs);

        const venueBiases = {};
        const byVenue = {};
        const seriesBiases = {};
        const bySeries = {};

        logs.forEach(item => {
          const v = item.venue || "平和島";
          if (!byVenue[v]) byVenue[v] = [];
          byVenue[v].push(item);

          const sName = (item.seriesName || "").trim() || `${v}節(未指定)`;
          const sKey = item.seriesKey || `${v}｜${sName}`;
          if (!bySeries[sKey]) bySeries[sKey] = { venue: v, seriesName: sName, seriesKey: sKey, list: [] };
          bySeries[sKey].list.push(item);
        });

        Object.keys(byVenue).forEach(v => {
          venueBiases[v] = calcSimLearnedPack(byVenue[v]);
        });
        Object.keys(bySeries).forEach(sKey => {
          const entry = bySeries[sKey];
          seriesBiases[sKey] = {
            venue: entry.venue,
            seriesName: entry.seriesName,
            seriesKey: sKey,
            ...calcSimLearnedPack(entry.list)
          };
        });

        const learnedObj = {
          type: "BOATRACE_LEARNED_PARAMS",
          sampleCount: globalPack.count,
          hitRate: globalPack.hitRate,
          dochuRate: globalPack.dochuRate,
          weights: globalPack.weights,
          bias: {
            inModAdj: globalPack.inModAdj,
            makuriModAdj: globalPack.makuriModAdj,
            sashiModAdj: globalPack.sashiModAdj,
            makurisashiModAdj: globalPack.makurisashiModAdj,
            waitBonusAdj: globalPack.waitBonusAdj
          },
          venueBiases,
          seriesBiases,
          recentLogs: logs.slice(0, 30),
          updatedAt: new Date().toLocaleTimeString()
        };
        safeSetStorage("BOATRACE_LEARNED_PARAMS", JSON.stringify(learnedObj));
        return learnedObj;
      }

      function saveQuickReviewFromSimulator() {
        const vCode = document.getElementById("venueSelect").value;
        const venue = (VENUE_MASTER[vCode] || VENUE_MASTER["04"]).name;
        const raceNo = document.getElementById("raceNoSelect")?.value || "12";
        const grade = document.getElementById("raceGradeSelect")?.value || "G1";
        const now = new Date();
        const ymFallback = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
        const seriesName = (document.getElementById("q_seriesName")?.value || "").trim() || `${ymFallback} ${venue}節`;
        const seriesKey = `${venue}｜${seriesName}`;

        const f1 = Number(document.getElementById("q_fin1").value);
        const f2 = Number(document.getElementById("q_fin2").value);
        const f3 = Number(document.getElementById("q_fin3").value);
        const actualCombo = `${f1}-${f2}-${f3}`;
        const kimarite = document.getElementById("q_kimarite").value;
        const firstMarkPat = document.getElementById("q_m1pat").value;
        const dochuType = document.getElementById("q_dochu").value;
        const dochuReason = document.getElementById("q_reason").value;

        const aiBets = (latestSimContext?.selectedBets || []).map(b => b.combo);
        const isHit = aiBets.includes(actualCombo);
        const has1st2nd = aiBets.some(c => {
          const [a, b] = c.split("-").map(Number);
          return a === f1 && b === f2;
        });

        let logs = loadMergedReviewLogs();
        const kimMap = { nige: "逃げ", sashi: "差し", makuri: "まくり", makurisashi: "まくり差し", nuki: "抜き" };
        logs.unshift({
          venue, seriesName, seriesKey, raceNo, grade, actualCombo, kimarite,
          kimariteName: kimMap[kimarite] || "逃げ",
          firstMarkPat, dochuType, dochuReason,
          payout: 0,
          isHit, missedThirdOnly: !isHit && has1st2nd
        });
        inMemoryReviewLogs = logs;
        safeSetStorage("BOATRACE_REVIEW_LOGS", JSON.stringify(logs));
        const builtLearned = rebuildLearnedParamsFromLogs(logs);
        const serSel = document.getElementById("learnedSeriesSelect");
        if (serSel) {
          serSel.dataset.preferredSeries = seriesKey;
        }
        applyLearnedFeedbackParams(false, builtLearned);
        const qToast = document.getElementById("quickSaveToast");
        if (qToast) {
          qToast.textContent = `✅ 蓄積完了！【${venue} ${raceNo}R（${seriesName}）確定:${actualCombo} / ${kimMap[kimarite] || "逃げ"}】を学習DBに追加し即時反映しました（全${logs.length}R蓄積）`;
          qToast.classList.remove("hidden");
        }
      }

      function resetLearnedFeedback() {
        learnedBias = { inModAdj: 0, makuriModAdj: 0, sashiModAdj: 0, makurisashiModAdj: 0, waitBonusAdj: 0, sampleCount: 0 };
        setWeightPreset(100, 100, 100, 100);
        const badge = document.getElementById("learnedCountBadge");
        if (badge) badge.textContent = "蓄積補正: オフ (初期値)";
        const bar = document.getElementById("learningDetailBar");
        if (bar) bar.innerHTML = "現在は振り返り学習補正をオフ（初期値100%）にしています。「🔄 蓄積データを再読込・適用」を押すと再度反映されます。";
        runSimulation();
      }

      function applyLearnedFeedbackParams(promptIfMissing = false, directParsed = null) {
        let parsed = directParsed;
        if (!parsed) {
          try {
            const logsArr = loadMergedReviewLogs();
            if (Array.isArray(logsArr) && logsArr.length > 0) {
              parsed = rebuildLearnedParamsFromLogs(logsArr);
            }
            if (!parsed) {
              const saved = safeGetStorage("BOATRACE_LEARNED_PARAMS");
              if (saved) parsed = JSON.parse(saved);
            }
          } catch (e) {}
        }

        if ((!parsed || parsed.type !== "BOATRACE_LEARNED_PARAMS") && promptIfMissing) {
          const raw = prompt("振り返りサイトの「🧠 蓄積データから学習パラメータを生成・コピー」でコピーした学習データ(JSON)を貼り付けてください：");
          if (raw) {
            try {
              parsed = JSON.parse(raw.trim());
              safeSetStorage("BOATRACE_LEARNED_PARAMS", JSON.stringify(parsed));
            } catch (e) {}
          }
        }

        if (parsed && parsed.weights) {
          const vCode = document.getElementById("venueSelect").value;
          const vName = (VENUE_MASTER[vCode] || VENUE_MASTER["04"]).name;
          const vSpecific = parsed.venueBiases && parsed.venueBiases[vName];
          const seriesMap = parsed.seriesBiases || {};
          const seriesKeys = Object.keys(seriesMap);

          const serSel = document.getElementById("learnedSeriesSelect");
          let selectedSeriesKey = "";
          if (serSel) {
            const prevVal = serSel.dataset.preferredSeries || serSel.value;
            delete serSel.dataset.preferredSeries;
            if (seriesKeys.length === 0) {
              serSel.innerHTML = `<option value="">（蓄積された節なし）</option>`;
            } else {
              serSel.innerHTML = seriesKeys.map(k => {
                const s = seriesMap[k];
                return `<option value="${k}">🏆 ${s.venue}｜${s.seriesName} (${s.count}R)</option>`;
              }).join("");
              const qSerVal = (document.getElementById("q_seriesName")?.value || "").trim();
              const curRaceSeriesKey = qSerVal ? `${vName}｜${qSerVal}` : "";
              if (prevVal && seriesMap[prevVal]) {
                serSel.value = prevVal;
              } else if (curRaceSeriesKey && seriesMap[curRaceSeriesKey]) {
                serSel.value = curRaceSeriesKey;
              } else {
                const sameVenueKey = seriesKeys.find(k => seriesMap[k].venue === vName);
                serSel.value = sameVenueKey || seriesKeys[0];
              }
            }
            selectedSeriesKey = serSel.value || "";
          }
          const sSpecific = selectedSeriesKey ? seriesMap[selectedSeriesKey] : null;
          const gBias = parsed.bias || { inModAdj: 0, makuriModAdj: 0, sashiModAdj: 0, makurisashiModAdj: 0, waitBonusAdj: 0 };
          const gWeights = parsed.weights || { w_course: 100, w_exhibit: 100, w_motor: 100, w_slit: 100 };

          const scopeMode = document.getElementById("learnedScopeMode")?.value || "blend";
          let activeBias = { ...gBias };
          let activeWeights = { ...gWeights };
          let activeScopeLabel = "🌐 全体適用";

          const blendField = (f, parts) => {
            let num = 0, den = 0;
            parts.forEach(([obj, wt]) => {
              if (obj && Number.isFinite(Number(obj[f]))) {
                num += Number(obj[f]) * wt;
                den += wt;
              }
            });
            return den > 0 ? Math.round(num / den) : 0;
          };

          if (scopeMode === "series") {
            if (sSpecific) {
              activeBias = {
                inModAdj: sSpecific.inModAdj || 0,
                makuriModAdj: sSpecific.makuriModAdj || 0,
                sashiModAdj: sSpecific.sashiModAdj || 0,
                makurisashiModAdj: sSpecific.makurisashiModAdj || 0,
                waitBonusAdj: sSpecific.waitBonusAdj || 0
              };
              activeWeights = sSpecific.weights || gWeights;
              activeScopeLabel = `🏆 節ごと適用（${sSpecific.venue}｜${sSpecific.seriesName}：${sSpecific.count}R）`;
            } else if (vSpecific) {
              activeBias = { ...vSpecific };
              activeWeights = vSpecific.weights || gWeights;
              activeScopeLabel = `🏟️ ${vName}適用（選択節なしのため場別へフォールバック）`;
            }
          } else if (scopeMode === "venue") {
            if (vSpecific) {
              activeBias = {
                inModAdj: vSpecific.inModAdj || 0,
                makuriModAdj: vSpecific.makuriModAdj || 0,
                sashiModAdj: vSpecific.sashiModAdj || 0,
                makurisashiModAdj: vSpecific.makurisashiModAdj || 0,
                waitBonusAdj: vSpecific.waitBonusAdj || 0
              };
              activeWeights = vSpecific.weights || gWeights;
              activeScopeLabel = `🏟️ レース場ごと適用（${vName}：${vSpecific.count}R）`;
            } else {
              activeScopeLabel = `🌐 全体適用（${vName}の蓄積0Rのため全体を使用）`;
            }
          } else if (scopeMode === "global") {
            activeScopeLabel = `🌐 全体適用（全${parsed.sampleCount || 1}R）`;
          } else {
            const biasParts = [];
            const weightParts = [];
            if (sSpecific) { biasParts.push([sSpecific, 0.50]); weightParts.push([sSpecific.weights || gWeights, 0.50]); }
            if (vSpecific) { biasParts.push([vSpecific, 0.30]); weightParts.push([vSpecific.weights || gWeights, 0.30]); }
            biasParts.push([gBias, 0.20]);
            weightParts.push([gWeights, 0.20]);

            activeBias = {
              inModAdj: blendField("inModAdj", biasParts),
              makuriModAdj: blendField("makuriModAdj", biasParts),
              sashiModAdj: blendField("sashiModAdj", biasParts),
              makurisashiModAdj: blendField("makurisashiModAdj", biasParts),
              waitBonusAdj: blendField("waitBonusAdj", biasParts)
            };
            activeWeights = {
              w_course: Math.round(blendField("w_course", weightParts) / 5) * 5,
              w_exhibit: Math.round(blendField("w_exhibit", weightParts) / 5) * 5,
              w_motor: Math.round(blendField("w_motor", weightParts) / 5) * 5,
              w_slit: Math.round(blendField("w_slit", weightParts) / 5) * 5
            };
            activeScopeLabel = `⚖️ 3層ブレンド（${sSpecific ? `節:${sSpecific.count}R` : "節なし"} ＋ ${vSpecific ? `${vName}:${vSpecific.count}R` : `${vName}:0R`} ＋ 全体:${parsed.sampleCount || 1}R）`;
          }

          if (document.getElementById("w_course")) document.getElementById("w_course").value = activeWeights.w_course ?? 100;
          if (document.getElementById("w_exhibit")) document.getElementById("w_exhibit").value = activeWeights.w_exhibit ?? 100;
          if (document.getElementById("w_motor")) document.getElementById("w_motor").value = activeWeights.w_motor ?? 100;
          if (document.getElementById("w_slit")) document.getElementById("w_slit").value = activeWeights.w_slit ?? 100;

          learnedBias = {
            ...activeBias,
            sampleCount: parsed.sampleCount || 1,
            venueCount: vSpecific ? vSpecific.count : 0,
            seriesCount: sSpecific ? sSpecific.count : 0
          };

          const badge = document.getElementById("learnedCountBadge");
          if (badge) {
            badge.textContent = `✅ 蓄積: 全${parsed.sampleCount || 1}R ｜ ${vName}:${learnedBias.venueCount}R ｜ 節:${learnedBias.seriesCount}R`;
          }
          const layerEl = document.getElementById("learnedLayerCounts");
          if (layerEl) {
            layerEl.textContent = `🌐全体:${parsed.sampleCount || 1}R ｜ 🏟️${vName}:${learnedBias.venueCount}R ｜ 🏆選択節:${learnedBias.seriesCount}R`;
          }
          const bar = document.getElementById("learningDetailBar");
          if (bar) {
            bar.innerHTML = `🧠 <strong>${activeScopeLabel}</strong>（道中逆転率 ${parsed.dochuRate || 0}%）<br>` +
              `・適用中の重み付け：<strong>[①コース実績:${activeWeights.w_course}% ／ ②展示気配:${activeWeights.w_exhibit}% ／ ③勝率・機力:${activeWeights.w_motor}% ／ ④スリット連動:${activeWeights.w_slit}%]</strong><br>` +
              `・適用中の展開バイアス補正：<strong>[イン補正 ${learnedBias.inModAdj >= 0 ? "+" : ""}${learnedBias.inModAdj} ／ まくり補正 ${learnedBias.makuriModAdj >= 0 ? "+" : ""}${learnedBias.makuriModAdj} ／ まくり差し補正 ${(learnedBias.makurisashiModAdj || 0) >= 0 ? "+" : ""}${learnedBias.makurisashiModAdj || 0} ／ 差し補正 ${learnedBias.sashiModAdj >= 0 ? "+" : ""}${learnedBias.sashiModAdj} ／ 3着展開待ち・道中浮上 +${learnedBias.waitBonusAdj}]</strong>`;
          }

          const qList = document.getElementById("quickAccumulatedList");
          if (qList && Array.isArray(parsed.recentLogs)) {
            qList.innerHTML = parsed.recentLogs.slice(0, 8).map((item, idx) =>
              `<div class="flex items-center justify-between bg-slate-900 px-2 py-1 rounded border border-slate-800">` +
              `<span>#${parsed.sampleCount - idx} <strong>${item.venue}${item.raceNo}R</strong>${item.seriesName ? ` <span class="text-[10px] text-indigo-300">[${item.seriesName}]</span>` : ""} 確定:<strong class="text-teal-300 font-mono">${item.actualCombo}</strong> (${item.kimariteName})</span>` +
              `<span class="text-[10px] text-amber-300">1M:${item.firstMarkPat || "-"} ／ 道中:${item.dochuType === "none" ? "1M通り" : (item.dochuType === "accident_freeze" ? "🚩転覆・着順固定" : item.dochuType)}</span>` +
              `</div>`
            ).join("");
          }

          runSimulation();
        }
      }

      function setWeightPreset(c, e, m, s) {
        if (document.getElementById("w_course")) document.getElementById("w_course").value = c;
        if (document.getElementById("w_exhibit")) document.getElementById("w_exhibit").value = e;
        if (document.getElementById("w_motor")) document.getElementById("w_motor").value = m;
        if (document.getElementById("w_slit")) document.getElementById("w_slit").value = s;
        runSimulation();
      }

      function setFactorPreset(mode) {
        const ids = [
          "f_winRate", "f_localWin", "f_g1OnlyRule", "f_ladiesRule", "f_seriesScore", "f_weight",
          "f_courseWin", "f_courseTri", "f_courseKimarite", "f_nigashi", "f_nigashiTri",
          "f_motorBi", "f_exTimeRank", "f_oriTimeRank", "f_vis", "f_partsTilt",
          "f_avgSt", "f_seriesSt", "f_fCount", "f_env"
        ];
        ids.forEach(id => {
          const el = document.getElementById(id);
          if (!el) return;
          if (mode === "all") el.checked = true;
          else if (mode === "chokuzen") {
            el.checked = ["f_exTimeRank", "f_oriTimeRank", "f_vis", "f_partsTilt", "f_seriesSt", "f_env", "f_courseWin", "f_courseKimarite", "f_g1OnlyRule"].includes(id);
          } else if (mode === "jizen") {
            el.checked = !["f_exTimeRank", "f_oriTimeRank", "f_vis"].includes(id);
          } else if (mode === "nomotor") {
            el.checked = id !== "f_motorBi";
          }
        });
        runSimulation();
      }

      function toggleAllDetails() {
        allDetailsOpen = !allDetailsOpen;
        for (let b = 1; b <= 6; b++) {
          const el = document.getElementById(`detail_${b}`);
          if (el) {
            if (allDetailsOpen) el.classList.remove("hidden");
            else el.classList.add("hidden");
          }
        }
      }

      function initCourseSelectors() {
        const grid = document.getElementById("courseSelectGrid");
        grid.innerHTML = "";
        for (let c = 1; c <= 6; c++) {
          let opts = "";
          for (let b = 1; b <= 6; b++) {
            opts += `<option value="${b}" ${b === c ? "selected" : ""}>${b}号艇</option>`;
          }
          grid.innerHTML += `
          <div>
            <span class="text-[10px] text-slate-400 block">${c}コース</span>
            <select id="course_${c}" onchange="runSimulation()" class="w-full font-bold text-center">${opts}</select>
          </div>`;
        }
      }

      function loadHeiwajimaPreset() {
        document.getElementById("venueSelect").value = "04";
        document.getElementById("raceGradeSelect").value = "G1";
        document.getElementById("seriesDay").value = "6";
        document.getElementById("windDir").value = "head";
        document.getElementById("windSpeed").value = 4;
        document.getElementById("waveHeight").value = 3;
        document.getElementById("tideLevel").value = "low";

        boatsData = {
          1: { id: 1, name: "白井 英治", grade: "A1", fCount: 0, weight: 52.0, winRate: 8.12, biRate: 64.5, triRate: 78.0, localWin: 8.35, g1WinRate: 7.72, g1LocalWin: 7.90, g1CourseWin: 76.5, g1CourseTri: 88.0, g1AvgSt: 0.11, sashiRate: 4.0, makuriRate: 76.5, makurisashiRate: 1.0, waitRentaiRate: 25.0, inSasareRate: 13.5, inMakurareRate: 7.5, motorBi: 46.2, motorTri: 63.5, motorType: "deashi", avgSt: 0.12, seriesSt: 0.11, seriesScore: 92, courseWin: 82.0, courseTri: 91.0, nigashi: 0, nigashiTri: 0, parts: "none", tilt: -0.5, exTime: 6.75, lapTime: 36.65, turnTime: 5.42, straightTime: 6.71, exTimeRank: 2, oriTimeRank: 1, visSlit: 1, visTurn: 2, manualTactic: "auto" },
          2: { id: 2, name: "瓜生 正義", grade: "A1", fCount: 0, weight: 52.0, winRate: 7.58, biRate: 56.0, triRate: 72.0, localWin: 7.8, g1WinRate: 7.12, g1LocalWin: 7.28, g1CourseWin: 19.5, g1CourseTri: 64.5, g1AvgSt: 0.13, sashiRate: 16.8, makuriRate: 6.2, makurisashiRate: 1.5, waitRentaiRate: 54.0, inSasareRate: 15.0, inMakurareRate: 9.0, motorBi: 41.0, motorTri: 58.0, motorType: "deashi", avgSt: 0.14, seriesSt: 0.14, seriesScore: 84, courseWin: 22.0, courseTri: 68.0, nigashi: 62.5, nigashiTri: 64.0, parts: "none", tilt: -0.5, exTime: 6.79, lapTime: 36.78, turnTime: 5.46, straightTime: 6.76, exTimeRank: 3, oriTimeRank: 2, visSlit: 0, visTurn: 1, manualTactic: "auto" },
          3: { id: 3, name: "澤田 尚也", grade: "A1", fCount: 1, weight: 52.0, winRate: 7.15, biRate: 53.0, triRate: 70.5, localWin: 7.1, g1WinRate: 6.45, g1LocalWin: 6.40, g1CourseWin: 20.0, g1CourseTri: 60.0, g1AvgSt: 0.13, sashiRate: 4.2, makuriRate: 13.5, makurisashiRate: 9.8, waitRentaiRate: 48.0, inSasareRate: 16.0, inMakurareRate: 11.0, motorBi: 44.5, motorTri: 61.0, motorType: "nobi", avgSt: 0.13, seriesSt: 0.13, seriesScore: 82, courseWin: 24.0, courseTri: 65.0, nigashi: 0, nigashiTri: 58.0, parts: "none", tilt: 0.0, exTime: 6.71, lapTime: 36.82, turnTime: 5.51, straightTime: 6.64, exTimeRank: 1, oriTimeRank: 3, visSlit: 2, visTurn: 0, manualTactic: "auto" },
          4: { id: 4, name: "大峯 豊", grade: "A1", fCount: 0, weight: 52.0, winRate: 7.24, biRate: 55.2, triRate: 73.0, localWin: 7.45, g1WinRate: 6.68, g1LocalWin: 6.84, g1CourseWin: 17.5, g1CourseTri: 70.0, g1AvgSt: 0.13, sashiRate: 5.5, makuriRate: 9.2, makurisashiRate: 11.4, waitRentaiRate: 58.0, inSasareRate: 15.5, inMakurareRate: 10.5, motorBi: 48.0, motorTri: 66.0, motorType: "ace", avgSt: 0.14, seriesSt: 0.13, seriesScore: 89, courseWin: 19.5, courseTri: 74.0, nigashi: 0, nigashiTri: 79.2, parts: "ring", tilt: -0.5, exTime: 6.75, lapTime: 36.60, turnTime: 5.39, straightTime: 6.68, exTimeRank: 2, oriTimeRank: 1, visSlit: 1, visTurn: 2, manualTactic: "auto" },
          5: { id: 5, name: "篠崎 仁志", grade: "A1", fCount: 0, weight: 52.0, winRate: 7.4, biRate: 54.0, triRate: 69.0, localWin: 7.3, g1WinRate: 6.90, g1LocalWin: 6.82, g1CourseWin: 10.5, g1CourseTri: 55.0, g1AvgSt: 0.13, sashiRate: 2.8, makuriRate: 3.2, makurisashiRate: 8.6, waitRentaiRate: 52.0, inSasareRate: 15.0, inMakurareRate: 10.0, motorBi: 39.5, motorTri: 55.0, motorType: "balance", avgSt: 0.14, seriesSt: 0.15, seriesScore: 78, courseWin: 12.0, courseTri: 58.0, nigashi: 0, nigashiTri: 56.0, parts: "none", tilt: -0.5, exTime: 6.80, lapTime: 36.88, turnTime: 5.49, straightTime: 6.77, exTimeRank: 3, oriTimeRank: 3, visSlit: 0, visTurn: 1, manualTactic: "auto" },
          6: { id: 6, name: "吉田 裕平", grade: "A1", fCount: 0, weight: 52.0, winRate: 7.05, biRate: 51.5, triRate: 67.0, localWin: 6.95, g1WinRate: 6.32, g1LocalWin: 6.24, g1CourseWin: 5.0, g1CourseTri: 42.0, g1AvgSt: 0.13, sashiRate: 1.8, makuriRate: 1.2, makurisashiRate: 3.4, waitRentaiRate: 41.0, inSasareRate: 16.5, inMakurareRate: 11.5, motorBi: 38.0, motorTri: 54.0, motorType: "balance", avgSt: 0.13, seriesSt: 0.14, seriesScore: 76, courseWin: 6.0, courseTri: 46.0, nigashi: 0, nigashiTri: 45.0, parts: "none", tilt: -0.5, exTime: 6.82, lapTime: 36.95, turnTime: 5.54, straightTime: 6.79, exTimeRank: 3, oriTimeRank: 3, visSlit: 0, visTurn: 0, manualTactic: "auto" }
        };

        setCoursePreset([1, 2, 3, 4, 5, 6], 4, "normal");
        onVenueChange();
        renderBoatCards();
        runSimulation();
      }

      function applyServerData(data) {
        if (!data || data.status !== "ok" || !data.boats) return false;
        if (data.meta?.jcd && document.getElementById("venueSelect")) document.getElementById("venueSelect").value = data.meta.jcd;
        if (data.meta?.rno && document.getElementById("raceNoSelect")) document.getElementById("raceNoSelect").value = String(data.meta.rno);
        if (data.meta?.raceGrade && document.getElementById("raceGradeSelect")) {
          const gVal = ["SG", "PG1", "G1", "G2", "G3"].includes(data.meta.raceGrade) ? data.meta.raceGrade : "ippan";
          document.getElementById("raceGradeSelect").value = gVal;
        }
        if (data.meta?.raceDay) {
          const sdEl = document.getElementById("seriesDay");
          if (sdEl) sdEl.value = String(Math.min(7, Math.max(1, Number(data.meta.raceDay))));
        }
        for (let b = 1; b <= 6; b++) {
          const incoming = data.boats[String(b)] || data.boats[b];
          if (incoming) {
            const estG1 = computeEstimatedG1Fields(incoming, b);
            boatsData[b] = {
              ...(boatsData[b] || {}),
              ...estG1,
              ...incoming,
              id: b,
              exTime: incoming.exTime || 6.80,
              tilt: incoming.tilt !== null && incoming.tilt !== undefined ? incoming.tilt : -0.5,
              exTimeRank: incoming.exTimeRank || 3,
              oriTimeRank: incoming.oriTimeRank || 0,
              visSlit: incoming.visSlit || 0,
              visTurn: incoming.visTurn || 0,
              isAbsent: !!incoming.isAbsent,
              manualTactic: incoming.manualTactic || "auto"
            };
            const mkEl = document.getElementById(`userMark_${b}`);
            if (mkEl) {
              if (incoming.isAbsent) mkEl.value = "absent";
              else if (mkEl.value === "absent") mkEl.value = "";
            }
          }
        }
        if (Array.isArray(data.courseOrder) && data.courseOrder.length === 6) {
          for (let c = 1; c <= 6; c++) {
            const sel = document.getElementById(`course_${c}`);
            if (sel) sel.value = data.courseOrder[c - 1];
          }
        }
        if (Number.isFinite(data.env?.windSpeed)) document.getElementById("windSpeed").value = data.env.windSpeed;
        if (Number.isFinite(data.env?.wave)) document.getElementById("waveHeight").value = data.env.wave;
        if (document.getElementById("stabilizerPlate") && typeof data.env?.stabilizer === "boolean") document.getElementById("stabilizerPlate").checked = data.env.stabilizer;
        if (document.getElementById("shortenedLaps") && typeof data.env?.shortenedLaps === "boolean") document.getElementById("shortenedLaps").checked = data.env.shortenedLaps;
        if (data.odds3t && Object.keys(data.odds3t).length > 0) {
          liveOddsMap = data.odds3t;
        }
        if (data.settledResult) {
          settledPayoutInfo = data.settledResult;
        }
        const oddsCount = Object.keys(liveOddsMap).length;
        const payStr = settledPayoutInfo?.payout3t ? ` ｜ 確定3連単配当: ${settledPayoutInfo.payout3t.toLocaleString()}円` : (oddsCount > 0 ? ` ｜ 3連単オッズ${oddsCount}通り自動取得済` : "");
        const names = [1,2,3,4,5,6].map(i => `${i}.${boatsData[i].name}`).join(" / ");
        const gLabel = data.meta?.raceGrade ? `[${data.meta.raceGrade}] ` : "";
        const absList = [1,2,3,4,5,6].filter(i => boatsData[i]?.isAbsent);
        const absStr = absList.length > 0 ? ` ｜ 🚫欠場:${absList.map(i => i + "号艇").join("・")}(${6 - absList.length}艇立て自動調整)` : "";
        if (document.getElementById("fetchStatus")) document.getElementById("fetchStatus").textContent = `✅ 公式反映済 ${gLabel}：${names}${absStr}${payStr}`;
        onVenueChange();
        renderBoatCards();
        runSimulation();
        return true;
      }

      function recalculateExRanksFromTime() {
        const sorted = Object.values(boatsData).slice().sort((a, b) => (a.exTime || 6.80) - (b.exTime || 6.80));
        sorted.forEach((b, idx) => {
          const r = idx + 1;
          boatsData[b.id].exTimeRank = r === 1 ? 1 : r === 2 ? 2 : r <= 4 ? 3 : 5;
        });
      }

      function resetAllTactics() {
        const msEl = document.getElementById("manualSlitFormation");
        if (msEl) msEl.value = "auto";
        const scEl = document.getElementById("manual1MScenario");
        if (scEl) scEl.value = "auto";
        for (let b = 1; b <= 6; b++) {
          boatsData[b].manualTactic = "auto";
        }
        renderBoatCards();
        runSimulation();
      }

      function onGradeChange() {
        renderBoatCards();
        runSimulation();
      }

      function onVenueChange() {
        const vCode = document.getElementById("venueSelect").value;
        const v = VENUE_MASTER[vCode] || VENUE_MASTER["04"];
        document.getElementById("venueTraitBadge").textContent = `${v.name}：${v.desc}`;
        if (learnedBias.sampleCount > 0) { applyLearnedFeedbackParams(false); return; }
        runSimulation();
      }

      function setCoursePreset(orderArr, kadoCourseVal, deepInVal) {
        for (let c = 1; c <= 6; c++) {
          document.getElementById(`course_${c}`).value = orderArr[c - 1];
        }
        document.getElementById("kadoCourse").value = kadoCourseVal;
        document.getElementById("deepInLevel").value = deepInVal;
        runSimulation();
      }

      function renderBoatCards() {
        const container = document.getElementById("boatCardsContainer");
        const g1Active = isG1ModeActive();
        const expandedDetails = new Set(
          Array.from(container.querySelectorAll('[id^="detail_"]'))
            .filter((detail) => !detail.classList.contains("hidden"))
            .map((detail) => detail.id)
        );
        container.innerHTML = "";
        for (let b = 1; b <= 6; b++) {
          const d = boatsData[b];
          const exRankLabel = d.exTimeRank === 1 ? "🥇展1位" : d.exTimeRank === 2 ? "🥈展2位" : d.exTimeRank === 5 ? "展劣" : "展中";
          const exBadgeCls = d.exTimeRank === 1 ? "bg-amber-500/20 text-amber-300 border border-amber-500/40 font-bold" : "bg-slate-800 text-slate-300";
          const activeWinDisp = g1Active ? `🏆G1勝率 ${(d.g1WinRate || 6.0).toFixed(2)}` : `全国 ${(d.winRate || 5.5).toFixed(2)}`;
          const attackSummary = b === 1
            ? `逃${(d.makuriRate || d.courseWin || 70).toFixed(0)}%`
            : b === 2
              ? `差${(d.sashiRate || 14).toFixed(1)}% / 捲${(d.makuriRate || 5).toFixed(1)}%`
              : `捲${(d.makuriRate || 7).toFixed(1)}% / 捲差${(d.makurisashiRate || 6).toFixed(1)}% / 差${(d.sashiRate || 3).toFixed(1)}%`;

          const card = document.createElement("div");
          const isCardAbsent = !!b.isAbsent || (document.getElementById(`userMark_${b.id}`)?.value === "absent");
          card.className = isCardAbsent ? "bg-rose-950/25 border border-rose-500/60 rounded-xl p-2.5 space-y-1.5 opacity-60" : "bg-slate-900 border border-slate-800 rounded-xl overflow-hidden";
          card.innerHTML = `
          <div class="p-2.5 flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="boat-${b} w-6 h-6 rounded font-black text-xs flex items-center justify-center">${b}</span>
              <input type="text" value="${d.name}" onchange="updateBoat(${b},'name',this.value)" class="bg-slate-950 px-1.5 py-0.5 rounded border border-slate-700 font-bold text-xs text-white w-28 focus:outline-none" />
              <select onchange="updateBoat(${b},'grade',this.value)" class="text-[11px] font-bold">
                <option value="A1" ${d.grade === "A1" ? "selected" : ""}>A1</option><option value="A2" ${d.grade === "A2" ? "selected" : ""}>A2</option>
                <option value="B1" ${d.grade === "B1" ? "selected" : ""}>B1</option><option value="B2" ${d.grade === "B2" ? "selected" : ""}>B2</option>
              </select>
              <select onchange="updateBoat(${b},'fCount',Number(this.value))" class="text-[11px] ${d.fCount > 0 ? "text-rose-400 font-bold" : ""}">
                <option value="0" ${d.fCount === 0 ? "selected" : ""}>F0</option><option value="1" ${d.fCount === 1 ? "selected" : ""}>F1</option><option value="2" ${d.fCount === 2 ? "selected" : ""}>F2</option>
              </select>
              <select onchange="updateBoat(${b},'isLady',this.value==='true')" class="text-[11px] ${(d.isLady || d.weight <= 49.0) ? "text-pink-300 font-bold border-pink-500/50" : "text-slate-400"}" title="男子選手 / 女子選手">
                <option value="false" ${!(d.isLady || d.weight <= 49.0) ? "selected" : ""}>♂男</option>
                <option value="true" ${(d.isLady || d.weight <= 49.0) ? "selected" : ""}>💃女</option>
              </select>
              <span class="text-[10px] font-mono px-1.5 py-0.5 rounded ${g1Active ? "bg-amber-950 text-amber-300 border border-amber-600/40 font-bold" : "bg-slate-800 text-sky-300"}">${activeWinDisp}</span>
              <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-emerald-950/70 text-emerald-300 border border-emerald-700/40">${attackSummary}</span>
              <span class="text-[10px] font-mono px-1.5 py-0.5 rounded ${exBadgeCls}">${(d.exTime || 6.80).toFixed(2)}s (${exRankLabel})</span>
            </div>
            <div class="flex flex-wrap items-center gap-1 text-[11px]">
              <span class="text-pink-400 font-bold">🎯1M攻め</span>
              <select onchange="updateBoat(${b},'manualTactic',this.value)" class="${d.manualTactic !== "auto" ? "tactic-select" : ""}">
                <option value="auto" ${d.manualTactic === "auto" ? "selected" : ""}>🤖AI自動判定</option>
                <option value="nige" ${d.manualTactic === "nige" ? "selected" : ""}>🛡️逃げ(先マイ)</option>
                <option value="sashi" ${d.manualTactic === "sashi" ? "selected" : ""}>📐差し(1M差し)</option>
                <option value="makuri" ${d.manualTactic === "makuri" ? "selected" : ""}>🔥まくり(絞り攻め)</option>
                <option value="makuri_nosqueeze" ${d.manualTactic === "makuri_nosqueeze" ? "selected" : ""}>🌊ツケマイ・外マイ(絞らない捲)</option>
                <option value="makurisashi" ${d.manualTactic === "makurisashi" ? "selected" : ""}>⚡まくり差し</option>
                <option value="tenkaimachi" ${d.manualTactic === "tenkaimachi" ? "selected" : ""}>🎯二番差し・最内差し</option>
                                <option value="hekomi" ${d.manualTactic === "hekomi" ? "selected" : ""}>⚠️スタート後手(壁不安)</option>
              </select>
              <span class="text-slate-400 ml-1">チルト</span>
              <select onchange="updateBoat(${b},'tilt',parseFloat(this.value))">
                <option value="-0.5" ${d.tilt === -0.5 ? "selected" : ""}>-0.5</option><option value="0" ${d.tilt === 0 ? "selected" : ""}>0.0</option>
                <option value="0.5" ${d.tilt === 0.5 ? "selected" : ""}>+0.5</option><option value="1.5" ${d.tilt === 1.5 ? "selected" : ""}>+1.5</option><option value="3.0" ${d.tilt === 3.0 ? "selected" : ""}>+3.0</option>
              </select>
              <span class="text-amber-300 font-bold" title="モーター脚質（伸び型＝まくり・カド有利 ／ 出足型＝イン・差し・展開待ち・道中逆転有利）">脚質</span>
              <select onchange="updateBoat(${b},'motorType',this.value)" class="font-bold ${d.motorType === 'ace' ? 'text-amber-300 border-amber-500' : d.motorType === 'nobi' ? 'text-rose-300 border-rose-500/60' : d.motorType === 'deashi' ? 'text-emerald-300 border-emerald-500/60' : 'text-slate-300'}">
                <option value="balance" ${(d.motorType || "balance") === "balance" ? "selected" : ""}>⚖️バランス</option>
                <option value="deashi" ${d.motorType === "deashi" ? "selected" : ""}>🔄出足・回足型</option>
                <option value="nobi" ${d.motorType === "nobi" ? "selected" : ""}>🚀伸び・直線型</option>
                <option value="ace" ${d.motorType === "ace" ? "selected" : ""}>⭐超抜(節一級)</option>
                <option value="weak" ${d.motorType === "weak" ? "selected" : ""}>▲劣勢・重め</option>
              </select>
              <span class="text-slate-400">気配</span>
              <select onchange="updateBoat(${b},'visTurn',Number(this.value))">
                <option value="2" ${d.visTurn === 2 ? "selected" : ""}>★超抜</option><option value="1" ${d.visTurn === 1 ? "selected" : ""}>◎良</option>
                <option value="0" ${d.visTurn === 0 ? "selected" : ""}>□普通</option><option value="-1" ${d.visTurn === -1 ? "selected" : ""}>▲重め</option>
              </select>
              <button onclick="document.getElementById('detail_${b}').classList.toggle('hidden')" class="bg-slate-800 hover:bg-slate-700 text-slate-300 px-2 py-0.5 rounded">詳細▼</button>
            </div>
          </div>
          <div id="detail_${b}" class="${expandedDetails.has(`detail_${b}`) || allDetailsOpen ? "" : "hidden"} border-t border-slate-800 bg-slate-950/60 p-2.5 grid grid-cols-2 sm:grid-cols-3 gap-2 text-[11px]">
            <div><span class="text-slate-400 block">通算 全国勝率 / 当地勝率</span><div class="flex gap-1 mt-0.5"><input type="number" step="0.01" value="${d.winRate}" onchange="updateBoat(${b},'winRate',parseFloat(this.value))" class="w-1/2"/><input type="number" step="0.01" value="${d.localWin}" onchange="updateBoat(${b},'localWin',parseFloat(this.value))" class="w-1/2"/></div></div>
            <div class="bg-amber-950/30 p-1 rounded border border-amber-600/30"><span class="text-amber-300 font-bold block">🏆G1限定 勝率 / 当地</span><div class="flex gap-1 mt-0.5"><input type="number" step="0.01" value="${d.g1WinRate || 6.0}" onchange="updateBoat(${b},'g1WinRate',parseFloat(this.value))" class="w-1/2 text-amber-200 font-bold"/><input type="number" step="0.01" value="${d.g1LocalWin || 6.0}" onchange="updateBoat(${b},'g1LocalWin',parseFloat(this.value))" class="w-1/2 text-amber-200 font-bold"/></div></div>
            <div><span class="text-slate-400 block">通算 コース1着/3連率(%)</span><div class="flex gap-1 mt-0.5"><input type="number" step="0.1" value="${d.courseWin}" onchange="updateBoat(${b},'courseWin',parseFloat(this.value))" class="w-1/2"/><input type="number" step="0.1" value="${d.courseTri}" onchange="updateBoat(${b},'courseTri',parseFloat(this.value))" class="w-1/2"/></div></div>
            <div class="bg-amber-950/30 p-1 rounded border border-amber-600/30"><span class="text-amber-300 font-bold block">🏆G1コース1着/3連率(%)</span><div class="flex gap-1 mt-0.5"><input type="number" step="0.1" value="${d.g1CourseWin || d.courseWin}" onchange="updateBoat(${b},'g1CourseWin',parseFloat(this.value))" class="w-1/2 text-amber-200 font-bold"/><input type="number" step="0.1" value="${d.g1CourseTri || d.courseTri}" onchange="updateBoat(${b},'g1CourseTri',parseFloat(this.value))" class="w-1/2 text-amber-200 font-bold"/></div></div>
            <div class="bg-emerald-950/30 p-1 rounded border border-emerald-600/30 col-span-2 sm:col-span-2">
              <span class="text-emerald-300 font-bold block">⚔️ コース別 攻め成功率(%) [📐差し率 / 🔥まくり率 / ⚡まくり差し率 / ⏳展開待ち連対率]</span>
              <div class="grid grid-cols-4 gap-1 mt-0.5">
                <input type="number" step="0.1" value="${d.sashiRate ?? 10.0}" onchange="updateBoat(${b},'sashiRate',parseFloat(this.value))" class="text-emerald-200 font-bold" title="差し率(%)" />
                <input type="number" step="0.1" value="${d.makuriRate ?? 8.0}" onchange="updateBoat(${b},'makuriRate',parseFloat(this.value))" class="text-rose-200 font-bold" title="まくり率(%)" />
                <input type="number" step="0.1" value="${d.makurisashiRate ?? 6.0}" onchange="updateBoat(${b},'makurisashiRate',parseFloat(this.value))" class="text-amber-200 font-bold" title="まくり差し率(%)" />
                <input type="number" step="0.1" value="${d.waitRentaiRate ?? 45.0}" onchange="updateBoat(${b},'waitRentaiRate',parseFloat(this.value))" class="text-purple-200 font-bold" title="展開待ち連対率(%)" />
              </div>
            </div>
            <div><span class="text-slate-400 block">モーター2連/3連(%)</span><div class="flex gap-1 mt-0.5"><input type="number" step="0.1" value="${d.motorBi}" onchange="updateBoat(${b},'motorBi',parseFloat(this.value))" class="w-1/2"/><input type="number" step="0.1" value="${d.motorTri}" onchange="updateBoat(${b},'motorTri',parseFloat(this.value))" class="w-1/2"/></div></div>
            <div><span class="text-slate-400 block">通算ST / G1限定ST / 展ST</span><div class="flex gap-1 mt-0.5"><input type="number" step="0.01" value="${d.avgSt}" onchange="updateBoat(${b},'avgSt',parseFloat(this.value))" class="w-1/3" title="通算ST"/><input type="number" step="0.01" value="${d.g1AvgSt || d.avgSt}" onchange="updateBoat(${b},'g1AvgSt',parseFloat(this.value))" class="w-1/3 text-amber-200 font-bold" title="G1限定ST"/><input type="number" step="0.01" value="${d.seriesSt}" onchange="updateBoat(${b},'seriesSt',parseFloat(this.value))" class="w-1/3" title="今節/展示ST"/></div></div>
            <div><span class="text-slate-400 block">節間点/体重/2C逃がし率</span><div class="flex gap-1 mt-0.5"><input type="number" value="${d.seriesScore}" onchange="updateBoat(${b},'seriesScore',parseFloat(this.value))" class="w-1/3"/><input type="number" step="0.5" value="${d.weight}" onchange="updateBoat(${b},'weight',parseFloat(this.value))" class="w-1/3"/><input type="number" step="0.1" value="${d.nigashi}" onchange="updateBoat(${b},'nigashi',parseFloat(this.value))" class="w-1/3" title="2C逃がし率"/></div></div>
            <div class="col-span-2 sm:col-span-3"><span class="text-slate-400 block">展示時計(秒) / 展示順位 / オリ展順位 / スリット伸気配 / 部品交換</span><div class="grid grid-cols-5 gap-1 mt-0.5">
              <input type="number" step="0.01" value="${(d.exTime || 6.80).toFixed(2)}" onchange="updateBoat(${b},'exTime',parseFloat(this.value))" class="font-mono text-amber-300" />
              <select onchange="updateBoat(${b},'exTimeRank',Number(this.value))"><option value="1" ${d.exTimeRank === 1 ? "selected" : ""}>展1位</option><option value="2" ${d.exTimeRank === 2 ? "selected" : ""}>展2位</option><option value="3" ${d.exTimeRank === 3 ? "selected" : ""}>展普</option><option value="5" ${d.exTimeRank === 5 ? "selected" : ""}>展劣</option></select>
              <select onchange="updateBoat(${b},'oriTimeRank',Number(this.value))"><option value="0" ${d.oriTimeRank === 0 ? "selected" : ""}>オ未</option><option value="1" ${d.oriTimeRank === 1 ? "selected" : ""}>オ1位</option><option value="2" ${d.oriTimeRank === 2 ? "selected" : ""}>オ上</option><option value="3" ${d.oriTimeRank === 3 ? "selected" : ""}>オ普</option><option value="5" ${d.oriTimeRank === 5 ? "selected" : ""}>オ劣</option></select>
              <select onchange="updateBoat(${b},'visSlit',Number(this.value))"><option value="2" ${d.visSlit === 2 ? "selected" : ""}>★伸◎</option><option value="1" ${d.visSlit === 1 ? "selected" : ""}>◎良</option><option value="0" ${d.visSlit === 0 ? "selected" : ""}>□普</option><option value="-1" ${d.visSlit === -1 ? "selected" : ""}>▲劣</option></select>
              <select onchange="updateBoat(${b},'parts',this.value)"><option value="none" ${d.parts === "none" ? "selected" : ""}>部品無</option><option value="ring" ${d.parts === "ring" ? "selected" : ""}>リング◎</option><option value="elec" ${d.parts === "elec" ? "selected" : ""}>電気</option><option value="body" ${d.parts === "body" ? "selected" : ""}>ボデー</option><option value="shaft" ${d.parts === "shaft" ? "selected" : ""}>シャフト×</option></select>
            </div></div>
            <div class="bg-sky-950/30 p-1.5 rounded border border-sky-600/30 col-span-2 sm:col-span-2">
              <span class="text-sky-300 font-bold block">⏱️ オリジナル展示3分割時計(秒) [①一周タイム(道中/総合) ／ ②まわり足タイム(差し/旋回) ／ ③直線タイム(スリット伸び/まくり)]</span>
              <div class="grid grid-cols-3 gap-1 mt-0.5">
                <input type="number" step="0.01" value="${(d.lapTime || 36.80).toFixed(2)}" onchange="updateBoat(${b},'lapTime',parseFloat(this.value))" class="font-mono text-sky-200 font-bold" title="一周タイム(秒)" placeholder="一周 36.80" />
                <input type="number" step="0.01" value="${(d.turnTime || 5.48).toFixed(2)}" onchange="updateBoat(${b},'turnTime',parseFloat(this.value))" class="font-mono text-emerald-200 font-bold" title="まわり足タイム(秒)" placeholder="回足 5.48" />
                <input type="number" step="0.01" value="${(d.straightTime || 6.74).toFixed(2)}" onchange="updateBoat(${b},'straightTime',parseFloat(this.value))" class="font-mono text-rose-200 font-bold" title="直線タイム(秒)" placeholder="直線 6.74" />
              </div>
            </div>
            <div class="bg-rose-950/30 p-1.5 rounded border border-rose-600/30 col-span-2 sm:col-span-1">
              <span class="text-rose-300 font-bold block">🛡️ 1コース時 負け方率(%) [📐差され率 / 🔥まくられ率]</span>
              <div class="grid grid-cols-2 gap-1 mt-0.5">
                <input type="number" step="0.5" value="${d.inSasareRate ?? 14.0}" onchange="updateBoat(${b},'inSasareRate',parseFloat(this.value))" class="font-mono text-emerald-200 font-bold" title="1C差され率(%)" />
                <input type="number" step="0.5" value="${d.inMakurareRate ?? 9.0}" onchange="updateBoat(${b},'inMakurareRate',parseFloat(this.value))" class="font-mono text-rose-200 font-bold" title="1Cまくられ率(%)" />
              </div>
            </div>
          </div>`;
          container.appendChild(card);
        }
      }

      function updateBoat(b, key, val) {
        boatsData[b][key] = val;
        if (key === "exTime") recalculateExRanksFromTime();
        if (["manualTactic", "motorType", "exTime", "lapTime", "turnTime", "straightTime", "exTimeRank", "g1WinRate", "winRate", "grade", "sashiRate", "makuriRate", "makurisashiRate", "inSasareRate", "inMakurareRate"].includes(key)) {
          renderBoatCards();
        }
        runSimulation();
      }

      function analyzeProgramAndOriTimes(courseEval) {
        const arr = Object.values(courseEval);
        const byLap = [...arr].sort((a, b) => (a.b.lapTime || 36.85) - (b.b.lapTime || 36.85));
        const byTurn = [...arr].sort((a, b) => (a.b.turnTime || 5.50) - (b.b.turnTime || 5.50));
        const byStraight = [...arr].sort((a, b) => (a.b.straightTime || 6.75) - (b.b.straightTime || 6.75));

        arr.forEach(obj => {
          const b = obj.b;
          obj.lapRank = byLap.findIndex(x => x.boatId === obj.boatId) + 1;
          obj.turnRank = byTurn.findIndex(x => x.boatId === obj.boatId) + 1;
          obj.straightRank = byStraight.findIndex(x => x.boatId === obj.boatId) + 1;

          if (obj.straightRank === 1) {
            obj.slitPower += 6.5;
            obj.effMakuriRate = Math.min(92.0, obj.effMakuriRate + 3.8);
            obj.firstScore += 7.0;
          } else if (obj.straightRank === 2) {
            obj.slitPower += 3.5;
            obj.effMakuriRate = Math.min(92.0, obj.effMakuriRate + 2.0);
            obj.firstScore += 3.5;
          }
          if (obj.turnRank === 1 || obj.lapRank === 1) {
            obj.effSashiRate = Math.min(64.0, obj.effSashiRate + 4.2);
            obj.effMsRate = Math.min(60.0, obj.effMsRate + 4.0);
            obj.effWaitRate = Math.min(94.0, obj.effWaitRate + 6.5);
            obj.firstScore += 6.5;
            obj.placeScore += 11.5;
          } else if (obj.turnRank === 2 || obj.lapRank === 2) {
            obj.effSashiRate = Math.min(64.0, obj.effSashiRate + 2.2);
            obj.effMsRate = Math.min(60.0, obj.effMsRate + 2.2);
            obj.effWaitRate = Math.min(94.0, obj.effWaitRate + 3.5);
            obj.placeScore += 6.0;
          }

          const mType = b.motorType || "balance";
          if (mType === "nobi") {
            obj.slitPower += 8.0;
            obj.expectedSt = Math.max(0.04, obj.expectedSt - 0.007);
            if (obj.courseNo >= 2) obj.effMakuriRate = Math.min(75.0, obj.effMakuriRate + 5.5);
            obj.firstScore += obj.courseNo >= 3 ? 10.5 : 5.0;
            obj.motorTypeBadge = "🚀伸び型";
          } else if (mType === "deashi") {
            if (obj.courseNo === 1) obj.effMakuriRate = Math.min(94.0, obj.effMakuriRate + 4.5);
            obj.effSashiRate = Math.min(65.0, obj.effSashiRate + 4.5);
            obj.effMsRate = Math.min(62.0, obj.effMsRate + 4.0);
            obj.effWaitRate = Math.min(95.0, obj.effWaitRate + 6.5);
            obj.firstScore += 6.0;
            obj.placeScore += 10.5;
            obj.motorTypeBadge = "🔄出足型";
          } else if (mType === "ace") {
            obj.slitPower += 7.5;
            obj.expectedSt = Math.max(0.04, obj.expectedSt - 0.006);
            obj.effMakuriRate = Math.min(94.0, obj.effMakuriRate + 5.5);
            obj.effSashiRate = Math.min(65.0, obj.effSashiRate + 4.5);
            obj.effMsRate = Math.min(62.0, obj.effMsRate + 5.0);
            obj.effWaitRate = Math.min(96.0, obj.effWaitRate + 8.0);
            obj.firstScore += 14.0;
            obj.placeScore += 14.0;
            obj.motorTypeBadge = "⭐超抜節一";
          } else if (mType === "weak") {
            obj.slitPower -= 5.0;
            obj.firstScore -= 10.0;
            obj.placeScore -= 10.0;
            obj.motorTypeBadge = "▲劣勢";
          } else {
            obj.motorTypeBadge = "⚖️標準";
          }
        });

        const c1 = courseEval[1];
        const wins = arr.map(x => x.effWinRate || 6.0);
        const meanWin = wins.reduce((a, b) => a + b, 0) / 6;
        const winVariance = wins.reduce((a, b) => a + Math.pow(b - meanWin, 2), 0) / 6;
        const winStdDev = Math.sqrt(winVariance);
        const otherMeanWin = arr.filter(x => x.courseNo !== 1).reduce((a, b) => a + (b.effWinRate || 5.5), 0) / 5;
        const inGap = (c1.effWinRate || 6.5) - otherMeanWin;
        const a1Count = arr.filter(x => x.b.grade === "A1").length;

        let programType = {
          key: "standard",
          label: "⚖️ 標準バランス番組",
          desc: `6艇平均勝率${meanWin.toFixed(2)}（標準偏差${winStdDev.toFixed(2)} / A1:${a1Count}名）の標準編成。`
        };

        if (inGap >= 1.35 && c1.b.grade === "A1" && a1Count <= 2) {
          c1.effMakuriRate = Math.min(95.0, c1.effMakuriRate + 7.5);
          c1.firstScore += 14.0;
          programType = {
            key: "in_dominant",
            label: "🎯 1号艇A1格上・本命企画番組",
            desc: `1コース(${c1.b.name})が他艇平均より勝率+${inGap.toFixed(2)}格上の本命番組。イン逃げ信頼度を+7.5%上方補正。`
          };
        } else if (a1Count >= 5 && winStdDev <= 0.55) {
          arr.forEach(x => {
            x.firstScore += ((x.motorComposite?.score || 55) - 55) * 0.35;
            x.placeScore += ((x.motorComposite?.score || 55) - 55) * 0.35;
          });
          programType = {
            key: "elite_tight",
            label: "👑 A1集結・実力拮抗番組(機力&ST勝負)",
            desc: `A1級${a1Count}名・勝率標準偏差${winStdDev.toFixed(2)}の超接近戦。勝率差が小さいため複合機力・オリ展・ST段差の比重を自動強化。`
          };
        } else if (inGap <= -0.75 || (c1.b.grade !== "A1" && a1Count >= 2)) {
          c1.effMakuriRate = Math.max(18.0, c1.effMakuriRate - 9.5);
          c1.firstScore -= 12.0;
          programType = {
            key: "underdog_in",
            label: "💥 イン格下・外枠主力の下剋上番組",
            desc: `1コース(${c1.b.name})に対しセンター・外枠の主力勝率が上回る波乱編成。イン逃げ率を-9.5%引き下げ、逆転スジを強化。`
          };
        }

        const inSasare = Number(c1.b.inSasareRate ?? 14.0);
        const inMakurare = Number(c1.b.inMakurareRate ?? 9.0);
        if (inSasare >= 14.5) {
          const sBoost = Math.min(10.0, Math.round((inSasare - 13.0) * 0.85 * 10) / 10);
          courseEval[2].effSashiRate = Math.min(65.0, courseEval[2].effSashiRate + sBoost);
          courseEval[3].effMsRate = Math.min(62.0, courseEval[3].effMsRate + sBoost * 0.8);
          courseEval[2].firstScore += sBoost * 1.1;
          courseEval[3].firstScore += sBoost * 0.9;
        }
        if (inMakurare >= 10.0) {
          const mBoost = Math.min(11.0, Math.round((inMakurare - 8.5) * 0.95 * 10) / 10);
          courseEval[3].effMakuriRate = Math.min(72.0, courseEval[3].effMakuriRate + mBoost);
          courseEval[4].effMakuriRate = Math.min(72.0, courseEval[4].effMakuriRate + mBoost);
          courseEval[3].firstScore += mBoost * 1.1;
          courseEval[4].firstScore += mBoost * 1.1;
        }

        return { programType, byLap, byTurn, byStraight };
      }

      function exportLearningDBToJson() {
        const payload = {
          version: "PHASE2_PRO_COMPLETE_V3",
          exportedAt: new Date().toISOString(),
          reviewLogs: StorageManager.getReviewLogs(),
          learnedParams: StorageManager.getLearnedParams(),
          venueDB: {}
        };
        Object.keys(VENUE_MASTER).forEach(vCode => {
          const vObj = VENUE_MASTER[vCode];
          const st = StorageManager.getVenueStats(vObj.code || vCode);
          if (st && st.sampleCount > 0) payload.venueDB[vObj.code || vCode] = st;
        });

        const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        const dStr = new Date().toISOString().slice(0, 10).replace(/-/g, "");
        a.href = url;
        a.download = `boatrace_learning_db_${dStr}.json`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        showImageToast("📤 蓄積した学習データベース(JSONファイル)を保存しました！スマホや別PCへいつでも引き継げます。");
      }

      function importLearningDBFromFile(event) {
        const file = event?.target?.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = (e) => {
          try {
            const data = JSON.parse(e.target.result);
            if (Array.isArray(data.reviewLogs)) {
              StorageManager.saveReviewLogs(data.reviewLogs);
              rebuildLearnedParamsFromLogs(data.reviewLogs);
            } else if (data.type === "BOATRACE_LEARNED_PARAMS") {
              StorageManager.saveLearnedParams(data);
            }
            if (data.venueDB && typeof data.venueDB === "object") {
              Object.keys(data.venueDB).forEach(k => {
                StorageManager.saveVenueStats(k, data.venueDB[k]);
              });
            }
            applyLearnedFeedbackParams(false);
            showImageToast(`📥 学習DBファイル（全${(data.reviewLogs || []).length}レース分）を読み込み、予想ロジックに即時反映しました！`);
          } catch (err) {
            alert("JSONファイルの形式が正しくありません。");
          }
        };
        reader.readAsText(file);
        event.target.value = "";
      }

      function applyInterBoatCoupling(courseEval, kadoCourse, deepIn, windDir, windSpeed, vSashiMod, vMakuriMod, cw) {
        const couplingNotes = [];
        const c1 = courseEval[1], c2 = courseEval[2], c3 = courseEval[3], c4 = courseEval[4];
        for (let c = 1; c <= 6; c++) courseEval[c].couplingReason = "";

        for (let c = 2; c <= 6; c++) {
          const cur = courseEval[c];
          const inner = courseEval[c - 1];
          const stDiff = Math.round((inner.expectedSt - cur.expectedSt) * 100) / 100;
          if (stDiff >= 0.02) {
            const makuriBoost = Math.min(22.0, Math.round(stDiff * 280 * 10) / 10);
            const msBoost = Math.min(15.0, Math.round(stDiff * 180 * 10) / 10);
            cur.effMakuriRate = Math.min(68.0, cur.effMakuriRate + makuriBoost);
            cur.effMsRate = Math.min(55.0, cur.effMsRate + msBoost);
            cur.couplingReason = `⚠️${c-1}C凹み(ST差+${stDiff.toFixed(2)}s)で壁崩壊 ➔ 絞りまくり率+${makuriBoost}%／捲差+${msBoost}%`;
            couplingNotes.push(`${c}コース: ${cur.couplingReason}`);
          } else if (stDiff <= -0.02) {
            const wallPenalty = Math.min(18.0, Math.round(Math.abs(stDiff) * 200 * 10) / 10);
            cur.effMakuriRate = Math.max(1.0, cur.effMakuriRate - wallPenalty);
            cur.couplingReason = `🛡️${c-1}C壁厚くST先行 ➔ 絞りまくり不可(-${wallPenalty}% / 絞らないツケマイor差しへ)`;
            couplingNotes.push(`${c}コース: ${cur.couplingReason}`);
          }
        }

        if (c2.b.manualTactic === "makuri" || c2.b.manualTactic === "makuri_nosqueeze" || (c2.b.manualTactic === "auto" && (c2.effMakuriRate >= c2.effSashiRate + 2.0 || c2.slitPower - c1.slitPower >= 10))) {
          c1.effMakuriRate = Math.max(12.0, c1.effMakuriRate - 18.0);
          c3.effSashiRate = Math.min(65.0, c3.effSashiRate + 18.0);
          c3.couplingReason = (c3.couplingReason ? c3.couplingReason + " ／ " : "") + "🔥2Cまくり競り合い ➔ 3C最内差し場急拡大(+18%)";
          courseEval[5].effWaitRate = Math.min(90.0, courseEval[5].effWaitRate + 14.0);
          courseEval[6].effWaitRate = Math.min(92.0, courseEval[6].effWaitRate + 16.0);
          couplingNotes.push("2コース: まくり攻め予測 ➔ イン逃げ率急落＆3C連動差し・外枠展開待ちが急浮上");
        } else if (c2.b.nigashi >= 54.0) {
          c1.effMakuriRate = Math.min(92.0, c1.effMakuriRate + 4.5);
          c1.couplingReason = "🛡️2C壁厚く逃がし率高(+4.5%)";
        }

        if (kadoCourse === 4) {
          const kadoStDiff = Math.round((c3.expectedSt - c4.expectedSt) * 100) / 100;
          if (kadoStDiff >= 0.02) {
            c4.effMakuriRate = Math.min(70.0, c4.effMakuriRate + 14.0);
            c4.couplingReason = (c4.couplingReason ? c4.couplingReason + " ／ " : "") + "🔥3Cカド受け凹み ➔ カド絞りまくり率+14%";
            couplingNotes.push("4カド: 3Cカド受け崩壊によりカド絞りまくり成功率が急上昇");
          } else if (kadoStDiff <= -0.02) {
            c4.effMakuriRate = Math.max(2.0, c4.effMakuriRate - 12.0);
            c4.effMsRate = Math.min(55.0, c4.effMsRate + 6.0);
            c4.couplingReason = (c4.couplingReason ? c4.couplingReason + " ／ " : "") + "🛡️3Cカド受け強固 ➔ 絞りまくり封じ(捲差・絞らない外マイへ)";
            couplingNotes.push("4カド: 3Cがカド受けの壁となり、絞りまくり封じ");
          }
        }

        let squeezeMakuriCourse = null;
        let noSqueezeMakuriCourse = null;
        for (let c = 3; c <= 5; c++) {
          const obj = courseEval[c];
          const innerObj = courseEval[c - 1];
          if (obj.b.manualTactic === "makuri") squeezeMakuriCourse = c;
          else if (obj.b.manualTactic === "makuri_nosqueeze") noSqueezeMakuriCourse = c;
          else if (obj.b.manualTactic === "auto" && obj.effMakuriRate >= 22.0) {
            if (innerObj.expectedSt - obj.expectedSt >= 0.02) squeezeMakuriCourse = c;
            else noSqueezeMakuriCourse = c;
          }
        }

        if (squeezeMakuriCourse) {
          const nextC = squeezeMakuriCourse + 1;
          if (courseEval[nextC]) {
            const msBoost = 15.0;
            courseEval[nextC].effMsRate = Math.min(60.0, courseEval[nextC].effMsRate + msBoost);
            courseEval[nextC].couplingReason = (courseEval[nextC].couplingReason ? courseEval[nextC].couplingReason + " ／ " : "") + `⚡${squeezeMakuriCourse}C絞りまくり連動 ➔ 外隣まくり差し場発生(+${msBoost}%)`;
          }
          for (let c = Math.max(5, nextC); c <= 6; c++) {
            const waitBoost = c === 5 ? 16.0 : 22.0;
            courseEval[c].effWaitRate = Math.min(94.0, courseEval[c].effWaitRate + waitBoost);
            courseEval[c].couplingReason = (courseEval[c].couplingReason ? courseEval[c].couplingReason + " ／ " : "") + `⏳${squeezeMakuriCourse}C絞りまくりもつれ ➔ 展開待ち連対率+${waitBoost}%`;
          }
          couplingNotes.push(`${squeezeMakuriCourse}コースの【絞りまくり】予測 ➔ 内枠(2〜${squeezeMakuriCourse-1}C)が潰され、外隣(${squeezeMakuriCourse+1}C)のまくり差し・外連動が急浮上`);
        }

        if (noSqueezeMakuriCourse) {
          c1.effMakuriRate = Math.max(15.0, c1.effMakuriRate - 15.0);
          c1.couplingReason = (c1.couplingReason ? c1.couplingReason + " ／ " : "") + `🌊${noSqueezeMakuriCourse}C絞らないまくり(ツケマイ)被弾警戒(-15%)`;
          c2.effSashiRate = Math.min(64.0, c2.effSashiRate + 16.0);
          c2.couplingReason = (c2.couplingReason ? c2.couplingReason + " ／ " : "") + `🌊${noSqueezeMakuriCourse}Cが絞らずツケマイ ➔ 2Cは潰されず最内差し場が全開(+16%)`;
          if (noSqueezeMakuriCourse >= 4 && c3) {
            c3.effSashiRate = Math.min(58.0, c3.effSashiRate + 12.0);
            c3.couplingReason = (c3.couplingReason ? c3.couplingReason + " ／ " : "") + `🌊${noSqueezeMakuriCourse}C絞らないまくり ➔ 3Cも潰されず内差し連動(+12%)`;
          }
          couplingNotes.push(`${noSqueezeMakuriCourse}コースの【絞らないまくり(ツケマイ)】予測 ➔ 内枠(2C${noSqueezeMakuriCourse >= 4 ? "・3C" : ""})がスリットで潰されず、1Mで1号艇がツケマイを浴びた内側の差し場が全開(${noSqueezeMakuriCourse}-2 / 2-${noSqueezeMakuriCourse}スジ急浮上)`);
        }

        if (c1.effMakuriRate >= 68.0) {
          for (let c = 2; c <= 6; c++) courseEval[c].effMakuriRate = Math.max(1.0, courseEval[c].effMakuriRate - 5.0);
        } else if (c1.effMakuriRate <= 42.0 || deepIn === "deep") {
          c2.effSashiRate = Math.min(60.0, c2.effSashiRate + 9.0);
          c3.effMsRate = Math.min(58.0, c3.effMsRate + 9.0);
          c1.couplingReason = (c1.couplingReason ? c1.couplingReason + " ／ " : "") + "⚠️イン逃げ脆弱(逃げ率42%未満/深イン)";
          c2.couplingReason = (c2.couplingReason ? c2.couplingReason + " ／ " : "") + "📐インターン流れ予測 ➔ 2C差し率+9%";
          c3.couplingReason = (c3.couplingReason ? c3.couplingReason + " ／ " : "") + "⚡インターン流れ予測 ➔ 3Cまくり差し率+9%";
          couplingNotes.push("1コース: イン信頼度低下 ➔ 2C差し・3Cまくり差し成功率が連動上昇(+9%)");
        }

        for (let c = 1; c <= 6; c++) {
          const obj = courseEval[c];
          obj.effSashiRate = Math.max(0.5, Math.min(64.0, obj.effSashiRate));
          obj.effMakuriRate = Math.max(0.5, Math.min(94.0, obj.effMakuriRate));
          obj.effMsRate = Math.max(0.5, Math.min(60.0, obj.effMsRate));
          obj.effWaitRate = Math.max(5.0, Math.min(94.0, obj.effWaitRate));
          if (!obj.couplingReason) obj.couplingReason = "標準水準(同体並走)";
        }
        return couplingNotes;
      }

      function runSimulation() {
        if (!boatsData[1]) return;
        const af = getActiveFactors();
        const cw = getCategoryWeights();
        const vCode = document.getElementById("venueSelect").value;
        const venue = VENUE_MASTER[vCode] || VENUE_MASTER["04"];
        const raceNo = document.getElementById("raceNoSelect")?.value || "12";
        const raceGrade = document.getElementById("raceGradeSelect")?.value || "ippan";
        const g1Active = isG1ModeActive();

        const g1HeaderBadge = document.getElementById("g1ActiveHeaderBadge");
        const g1NoticeBar = document.getElementById("g1RuleNoticeBar");
        const scoreModeBadge = document.getElementById("scoreModeBadge");
        if (g1Active) {
          g1HeaderBadge?.classList.remove("hidden");
          g1NoticeBar?.classList.remove("hidden");
          if (scoreModeBadge) {
            scoreModeBadge.textContent = `🌟 全データ一本化（🏆${raceGrade}限定成績＋機力＋ST＋戦術連動）`;
            scoreModeBadge.className = "text-[10px] bg-amber-500 text-slate-950 font-black px-2 py-0.5 rounded";
          }
        } else {
          g1HeaderBadge?.classList.add("hidden");
          g1NoticeBar?.classList.add("hidden");
          if (scoreModeBadge) {
            scoreModeBadge.textContent = `🌟 全データ一本化（${raceGrade === "ippan" ? "一般/G3" : raceGrade}通算＋機力＋ST＋戦術連動）`;
            scoreModeBadge.className = "text-[10px] bg-sky-500 text-slate-950 font-black px-2 py-0.5 rounded";
          }
        }

        const day = Number(document.getElementById("seriesDay").value);
        const windDir = document.getElementById("windDir").value;
        const windSpeed = Number(document.getElementById("windSpeed").value);
        const wave = Number(document.getElementById("waveHeight").value);
        const tide = document.getElementById("tideLevel").value;
        const kadoCourse = Number(document.getElementById("kadoCourse").value);
        const deepIn = document.getElementById("deepInLevel").value;

        const rawWSeries = { 1: 0.0, 2: 0.3, 3: 0.55, 4: 0.65, 5: 0.75, 6: 0.82, 7: 0.88 }[day] ?? 0.5;
        const wSeries = af.seriesScore ? rawWSeries : 0.0;
        const wBase = 1.0 - wSeries;

        const courseOrder = [];
        for (let c = 1; c <= 6; c++) courseOrder.push(Number(document.getElementById(`course_${c}`).value));

        const vEmpirical = (typeof LearningEngine !== "undefined" && LearningEngine.getVenueEmpiricalBias)
          ? LearningEngine.getVenueEmpiricalBias(venue.code || vCode)
          : { inMod: venue.inMod, makuriMod: venue.makuriMod, sashiMod: venue.sashiMod, waitBonus: 0 };

        const vInMod = (af.env ? venue.inMod : 0) + (learnedBias.inModAdj || 0) + (vEmpirical.isCustomLearned ? vEmpirical.inMod * 0.4 : 0);
        const vMakuriMod = (af.env ? venue.makuriMod : 0) + (learnedBias.makuriModAdj || 0) + (vEmpirical.isCustomLearned ? vEmpirical.makuriMod * 0.4 : 0);
        const vSashiMod = (af.env ? venue.sashiMod : 0) + (learnedBias.sashiModAdj || 0) + (vEmpirical.isCustomLearned ? vEmpirical.sashiMod * 0.4 : 0);

        const allExTimes = Object.values(boatsData).map(b => Number(b.exTime || 6.75));
        const avgExTimeAll = allExTimes.reduce((a, b) => a + b, 0) / (allExTimes.length || 6);
        const exSortedIds = Object.values(boatsData).slice().sort((a, b) => (a.exTime || 6.80) - (b.exTime || 6.80)).map(b => b.id);

        const courseEval = {};
        courseOrder.forEach((boatId, idx) => {
          const courseNo = idx + 1;
          const b = boatsData[boatId];
          const isDash = courseNo >= kadoCourse;
          const isKado = courseNo === kadoCourse;

          const ladiesMode = document.getElementById("ladiesModeSelect")?.value || "exclude";
          const isFemaleRacer = Boolean(b.isLady || b.weight <= 49.0);
          const useLadiesData = af.ladiesRule && ladiesMode === "include";
          const excludeLadiesInflation = !af.ladiesRule || ladiesMode === "exclude";

          let effWinRate = g1Active ? (b.g1WinRate ?? b.winRate) : b.winRate;
          let effLocalWin = g1Active ? (b.g1LocalWin ?? b.localWin) : b.localWin;
          let effCourseWin = g1Active ? (b.g1CourseWin ?? b.courseWin) : b.courseWin;
          let effCourseTri = g1Active ? (b.g1CourseTri ?? b.courseTri) : b.courseTri;
          let effAvgSt = g1Active ? (b.g1AvgSt ?? b.avgSt) : b.avgSt;

          if (excludeLadiesInflation && isFemaleRacer) {
            effWinRate = Math.max(3.5, effWinRate - 0.55);
            effLocalWin = Math.max(3.5, effLocalWin - 0.50);
            effCourseWin = Math.max(2.0, effCourseWin * 0.86);
            effCourseTri = Math.max(15.0, effCourseTri * 0.90);
          } else if (useLadiesData) {
            if (courseNo >= 2 && courseNo <= 4) effCourseWin = Math.min(85.0, effCourseWin * 1.12);
          }

          const winTerm = af.winRate ? (effWinRate * 8.5 * cw.wm) : 50.0;
          const localTerm = af.localWin ? ((effLocalWin - effWinRate) * 14.0 * cw.wm) : 0.0;
          const motorTerm = af.motorBi ? (b.motorBi * 0.65 * cw.wm) : 22.0;
          const baseSkill = winTerm + localTerm + motorTerm;

          const adjSeries = af.partsTilt && b.parts === "ring" && b.seriesScore < 75 ? 78 : b.seriesScore;
          const blendedPower = baseSkill * wBase + adjSeries * wSeries;
          const weightBonus = af.weight ? ((52.0 - b.weight) * 3.2 * cw.wm) : 0.0;
          const partsBonus = af.partsTilt
            ? ((b.parts === "ring" ? 5 : b.parts === "elec" ? 4 : b.parts === "body" ? 3 : b.parts === "shaft" ? -15 : 0) * cw.we)
            : 0;

          const exRankOrder = exSortedIds.indexOf(boatId) + 1;
          const motorComposite = (typeof RaceAnalyzer !== "undefined" && RaceAnalyzer.calculateCompositeMotorIndex)
            ? RaceAnalyzer.calculateCompositeMotorIndex(b, exRankOrder, avgExTimeAll)
            : { score: 55.0, grade: "B", color: "text-sky-300", bg: "bg-slate-800" };

          const exRankScore = af.exTimeRank ? ((b.exTimeRank === 1 ? 8 : b.exTimeRank === 2 ? 4 : b.exTimeRank === 5 ? -6 : 0) * cw.we) : 0;
          const oriRankScore = af.oriTimeRank ? ((b.oriTimeRank === 1 ? 11 : b.oriTimeRank === 2 ? 6 : b.oriTimeRank === 5 ? -7 : 0) * cw.we) : 0;
          const visScore = af.vis ? ((b.visSlit * 5.5 + b.visTurn * 6.5) * cw.we) : 0;
          const compositeMotorBonus = ((motorComposite.score - 50.0) * 0.45) * ((cw.wm + cw.we) * 0.5);
          const totalExBonus = exRankScore + oriRankScore + visScore + compositeMotorBonus;

          // 高度ST予測モデル（通算/G1平均ST + 今節平均ST + 展示STアジャスト回帰 + コース別傾向 + F持ち + 風向風速 + 開催日目/グレード心理 + 伸び足）
          const hasSeriesSt = Number.isFinite(b.seriesSt) && (b.seriesStCount === undefined || b.seriesStCount > 0);
          const seriesAvgSt = hasSeriesSt ? b.seriesSt : effAvgSt;
          const hasExSt = Number.isFinite(b.exSt);
          const rawExSt = hasExSt ? b.exSt : seriesAvgSt;
          let adjExSt = rawExSt;
          if (rawExSt < 0.08) adjExSt = effAvgSt * 0.55 + (rawExSt + 0.05) * 0.45;
          else if (rawExSt > 0.21) adjExSt = effAvgSt * 0.65 + rawExSt * 0.35;

          const sDayForSt = Number(document.getElementById("seriesDay")?.value || 4);
          let baseSt = 0.15;
          if (af.avgSt && af.seriesSt) {
            if (hasExSt && hasSeriesSt && sDayForSt >= 2) {
              const wSer = sDayForSt >= 4 ? 0.46 : 0.34;
              const wEx = 0.22;
              const wAvg = 1.0 - wSer - wEx;
              baseSt = effAvgSt * wAvg + seriesAvgSt * wSer + adjExSt * wEx;
            } else if (hasExSt) {
              baseSt = effAvgSt * 0.70 + adjExSt * 0.30;
            } else if (hasSeriesSt && sDayForSt >= 2) {
              const wSer = Math.min(0.60, wSeries);
              baseSt = effAvgSt * (1.0 - wSer) + seriesAvgSt * wSer;
            } else {
              baseSt = effAvgSt;
            }
          } else if (af.seriesSt) {
            baseSt = hasExSt ? (seriesAvgSt * 0.65 + adjExSt * 0.35) : seriesAvgSt;
          } else if (af.avgSt) {
            baseSt = effAvgSt;
          }

          const courseStOffset = [0, -0.008, 0.001, -0.005, -0.006, 0.004, 0.011][courseNo] || 0;
          baseSt += courseStOffset;

          if (af.fCount) {
            if (b.fCount === 1) baseSt += 0.024 + (windDir === "tail" && windSpeed >= 3 ? 0.008 : 0);
            if (b.fCount >= 2) baseSt += 0.052;
            if (courseNo === 1 && deepIn === "semi") baseSt += 0.014;
            if (courseNo === 1 && deepIn === "deep") baseSt += 0.030;
          }
          if (isKado && b.fCount === 0) baseSt -= 0.012;

          const sDayNum = Number(document.getElementById("seriesDay")?.value || 4);
          if (sDayNum === 1) baseSt += 0.007;
          else if (sDayNum >= 5 && b.fCount === 0) baseSt -= 0.006;
          if (g1Active && b.fCount === 0) baseSt -= 0.005;

          if (af.env) {
            if (windDir === "head" && windSpeed >= 4) baseSt += (isDash ? 0.002 : 0.008) * Math.min(3, windSpeed - 3) * 0.5;
            if (windDir === "tail" && windSpeed >= 4 && b.fCount === 0) baseSt -= 0.005;
          }
          if (af.vis && Number.isFinite(b.visSlit)) baseSt -= b.visSlit * 0.004;

          if (b.manualTactic === "makuri") baseSt -= 0.024;
          if (b.manualTactic === "makuri_nosqueeze") baseSt -= 0.015;
          if (b.manualTactic === "makurisashi") baseSt -= 0.014;
          if (b.manualTactic === "sashi") baseSt -= 0.004;
          if (b.manualTactic === "tenkaimachi") baseSt += 0.004;
          if (b.manualTactic === "hekomi") baseSt += 0.042;

          baseSt = Math.max(0.08, Math.min(0.28, Number(baseSt.toFixed(3))));

          let slitPower =
            50 +
            (0.17 - baseSt) * 380 * cw.ws +
            (af.vis ? b.visSlit * 7 * cw.we : 0) +
            (af.partsTilt && b.tilt >= 0.0 ? (b.tilt + 0.5) * 8 * cw.we : 0);
          if (isDash) slitPower += 6;
          if (isKado) slitPower += 8;
          if (af.env && windDir === "head" && windSpeed >= 3) {
            slitPower += isDash ? windSpeed * 1.6 : -windSpeed * 1.2;
          }

          const envSashiAdj = (windDir === "tail" ? windSpeed * 0.8 : 0) + (tide === "high" ? 1.5 : 0) + vSashiMod * 0.4 + (b.visTurn * 1.5);
          const envMakuriAdj = (windDir === "head" ? windSpeed * 0.9 : 0) + (tide === "low" ? 1.8 : 0) + vMakuriMod * 0.45 + (isKado ? 3.5 : 0) + (b.visSlit * 1.8);
          const envMsAdj = (isKado ? 2.5 : 0) + (b.visTurn * 1.4) + (b.visSlit * 1.2) + vSashiMod * 0.2 + (learnedBias.makurisashiModAdj || 0) * 0.45;

          const effSashiRate = Math.max(0.5, Math.min(55.0, (b.sashiRate ?? 10.0) + envSashiAdj));
          const effMakuriRate = courseNo === 1
            ? Math.max(25.0, Math.min(92.0, effCourseWin + vInMod - (deepIn === "deep" ? 12 : deepIn === "semi" ? 5 : 0)))
            : Math.max(0.5, Math.min(48.0, (b.makuriRate ?? 6.0) + envMakuriAdj));
          const effMsRate = Math.max(0.5, Math.min(45.0, (b.makurisashiRate ?? 5.0) + envMsAdj));
          const effWaitRate = Math.max(10.0, Math.min(88.0, (b.waitRentaiRate ?? 42.0) + (b.visTurn * 3.5) + (courseNo >= 4 ? (learnedBias.waitBonusAdj || 0) : 0)));

          const kimariteFirstBonus = af.courseKimarite
            ? (courseNo === 1 ? effMakuriRate * 0.18 : (effSashiRate * 0.42 + effMakuriRate * 0.52 + effMsRate * 0.48)) * cw.wc
            : 0;
          const kimaritePlaceBonus = af.courseKimarite
            ? (effWaitRate * 0.25 + effSashiRate * 0.22 + effMsRate * 0.25) * cw.wc
            : 0;

          const cWinBonus = af.courseWin ? (effCourseWin * 0.40 * cw.wc) : ([65, 18, 15, 13, 7, 3][courseNo - 1] * 0.40);
          const cTriBonus = af.courseTri ? (effCourseTri * 0.50 * cw.wc) : ([75, 55, 52, 48, 38, 25][courseNo - 1] * 0.50);

          courseEval[courseNo] = {
            courseNo, boatId, b, effWinRate, effLocalWin, effCourseWin, effCourseTri, effAvgSt,
            effSashiRate, effMakuriRate, effMsRate, effWaitRate, motorComposite, isDash, isKado,
            expectedSt: Math.max(0.04, Math.min(0.28, baseSt)),
            slitPower,
            firstScore: blendedPower + weightBonus + partsBonus + totalExBonus + cWinBonus + kimariteFirstBonus,
            placeScore: blendedPower + weightBonus + partsBonus + totalExBonus + cTriBonus + kimaritePlaceBonus + (af.vis ? b.visTurn * 5 * cw.we : 0),
            roleText: "標準", attackType: "auto"
          };
        });

        const progAndOri = analyzeProgramAndOriTimes(courseEval);

        const stAdvData = (typeof RaceAnalyzer !== "undefined" && RaceAnalyzer.calculateSTAdvantage)
          ? RaceAnalyzer.calculateSTAdvantage(courseEval)
          : { avgST: 0.14, details: {} };
        for (let c = 1; c <= 6; c++) {
          const stInfo = stAdvData.details[c] || { diffFromAvg: 0, innerStepAdvantage: 0, stScore: 0, label: "並ST" };
          courseEval[c].stInfo = stInfo;
          courseEval[c].firstScore += stInfo.stScore * 0.35 * cw.ws;
          courseEval[c].placeScore += stInfo.stScore * 0.20 * cw.ws;
        }

        const couplingNotes = applyInterBoatCoupling(courseEval, kadoCourse, deepIn, windDir, windSpeed, vSashiMod, vMakuriMod, cw);
        if (progAndOri?.programType) {
          couplingNotes.unshift(`【番組編成診断】${progAndOri.programType.label}：${progAndOri.programType.desc}`);
        }
        const c1InSasare = Number(courseEval[1].b.inSasareRate ?? 14.0);
        const c1InMakurare = Number(courseEval[1].b.inMakurareRate ?? 9.0);
        couplingNotes.push(`【1C負け方傾向】1号艇(${courseEval[1].b.name})のイン敗戦内訳は「差され率${c1InSasare.toFixed(1)}% vs まくられ率${c1InMakurare.toFixed(1)}%」➔ ${c1InSasare >= c1InMakurare + 3 ? "ターン膨らみによる2C差し・3Cまくり差し逆転に重点配分" : "スリット後手・ツケマイ被弾によるセンターまくり逆転に重点配分"}`);
        if (progAndOri?.byTurn?.[0] && progAndOri?.byStraight?.[0]) {
          couplingNotes.push(`【オリジナル展示3分割】直線最速:${progAndOri.byStraight[0].boatId}号艇(${progAndOri.byStraight[0].b.name} ${(progAndOri.byStraight[0].b.straightTime||6.70).toFixed(2)}s) ／ まわり足最速:${progAndOri.byTurn[0].boatId}号艇(${progAndOri.byTurn[0].b.name} ${(progAndOri.byTurn[0].b.turnTime||5.45).toFixed(2)}s) ／ 一周最速:${progAndOri.byLap[0].boatId}号艇(${progAndOri.byLap[0].b.name} ${(progAndOri.byLap[0].b.lapTime||36.70).toFixed(2)}s)`);
        }

        courseEval[1].firstScore += (g1Active ? 23 : 28) + vInMod;
        if (af.fCount) {
          if (deepIn === "semi") courseEval[1].firstScore -= 8;
          if (deepIn === "deep") courseEval[1].firstScore -= 18;
        }
        if (af.env) {
          if (tide === "high") courseEval[1].firstScore += 5;
          if (tide === "low") courseEval[1].firstScore -= 4;
          if (windDir === "tail" && windSpeed >= 3) {
            courseEval[2].firstScore += (5 + vSashiMod) * cw.ws;
            courseEval[2].placeScore += 6 * cw.ws;
          }
        }

        const c2Boat = courseEval[2].b;
        if (af.nigashi) {
          courseEval[1].firstScore += (c2Boat.nigashi - 52.0) * 0.45 * cw.wc - (af.fCount ? c2Boat.fCount * 9 : 0);
        }

        if (courseEval[2].b.manualTactic === "auto") {
          if (courseEval[2].effMakuriRate >= courseEval[2].effSashiRate + 2.0 || (courseEval[2].slitPower - courseEval[1].slitPower >= 10 && courseEval[2].effMakuriRate >= 8.0)) {
            courseEval[2].firstScore += (12 + vMakuriMod) * cw.ws;
            courseEval[2].roleText = `🔥2Cまくり(${courseEval[2].effMakuriRate.toFixed(1)}%)`;
            courseEval[2].attackType = "makuri";
            courseEval[1].firstScore -= 10 * cw.ws;
            if (courseEval[3].b.manualTactic === "auto") {
              courseEval[3].firstScore += (10 + vSashiMod) * cw.ws;
              courseEval[3].placeScore += 18 * cw.ws;
              courseEval[3].roleText = "📐2C捲り連動差";
              courseEval[3].attackType = "sashi";
            }
          }
        }

        let kadoMakuriTrigger = false;
        if (kadoCourse >= 3 && kadoCourse <= 6) {
          const kadoObj = courseEval[kadoCourse];
          const receiverObj = courseEval[kadoCourse - 1];
          if ((kadoObj.slitPower - receiverObj.slitPower >= 11 || kadoObj.effMakuriRate >= 14.0) && kadoObj.b.manualTactic === "auto") {
            kadoMakuriTrigger = true;
            const fPen = (af.fCount && kadoObj.b.fCount > 0) ? 0.55 : 1.0;
            kadoObj.firstScore += (16 + vMakuriMod) * fPen * cw.ws;
            if (kadoObj.effMsRate > kadoObj.effMakuriRate + 2.0) {
              kadoObj.roleText = `⚡カド捲差(${kadoObj.effMsRate.toFixed(1)}%)`;
              kadoObj.attackType = "makurisashi";
            } else if (receiverObj.expectedSt - kadoObj.expectedSt < 0.018) {
              kadoObj.roleText = `🌊カド絞らない捲(${kadoObj.effMakuriRate.toFixed(1)}%)`;
              kadoObj.attackType = "makuri_nosqueeze";
              courseEval[1].firstScore -= 12 * cw.ws;
              if (courseEval[2].b.manualTactic === "auto") {
                courseEval[2].firstScore += (12 + vSashiMod) * cw.ws;
                courseEval[2].placeScore += 20 * cw.ws;
                courseEval[2].roleText = "📐ツケマイ連動差";
                courseEval[2].attackType = "sashi";
              }
            } else {
              kadoObj.roleText = kadoObj.b.fCount > 0 ? "🔥カド攻(F持)" : `🔥カド絞り捲(${kadoObj.effMakuriRate.toFixed(1)}%)`;
              kadoObj.attackType = "makuri";
              receiverObj.firstScore -= 12 * cw.ws;
              receiverObj.placeScore -= 10 * cw.ws;
              receiverObj.roleText = "⚠️壁崩壊・被弾";
              receiverObj.attackType = "hekomi";
            }

            if (kadoObj.attackType === "makuri") {
              if (courseEval[kadoCourse + 1]) {
                const outerObj = courseEval[kadoCourse + 1];
                outerObj.firstScore += (12 + vSashiMod) * cw.ws;
                outerObj.placeScore += (22 + (af.nigashiTri ? outerObj.b.nigashiTri * 0.22 : 10) + (af.vis ? outerObj.b.visTurn * 6 : 0)) * cw.ws;
                outerObj.roleText = "⚡まくり差し連動";
                outerObj.attackType = "makurisashi";
              }
              if (courseEval[kadoCourse + 2]) {
                const waitObj = courseEval[kadoCourse + 2];
                waitObj.firstScore += (7 + vSashiMod * 0.6) * cw.ws;
                waitObj.placeScore += 18 * cw.ws;
                waitObj.roleText = "⏳展開待ち浮上";
                waitObj.attackType = "tenkaimachi";
              }
            }
          }
        }

        const manualNotes = [];
        let hasActiveMakuri = kadoMakuriTrigger;
        for (let c = 1; c <= 6; c++) {
          if (["makuri", "makuri_nosqueeze", "hekomi"].includes(courseEval[c].b.manualTactic)) hasActiveMakuri = true;
        }

        for (let c = 1; c <= 6; c++) {
          const obj = courseEval[c];
          const tac = obj.b.manualTactic;
          if (tac === "auto") continue;
          obj.attackType = tac;

          if (tac === "nige") {
            obj.firstScore += 32 * cw.ws;
            obj.placeScore += 15 * cw.ws;
            obj.roleText = "🎯指定:逃げ";
            manualNotes.push(`${c}コース(${obj.boatId}号艇・${obj.b.name})の【逃げ(先マイ)】を指定`);
          } else if (tac === "sashi") {
            obj.firstScore += (22 + vSashiMod) * cw.ws;
            obj.placeScore += 28 * cw.ws;
            obj.roleText = `🎯指定:差し(${obj.effSashiRate.toFixed(1)}%)`;
            manualNotes.push(`${c}コース(${obj.boatId}号艇・${obj.b.name})の【1M差し】を指定 → ターンマーク際を鋭く差し抜け`);
            if (courseEval[1] && c >= 2) courseEval[1].placeScore += 12 * cw.ws;
          } else if (tac === "makuri") {
            obj.firstScore += (36 + vMakuriMod) * cw.ws;
            obj.placeScore += 16 * cw.ws;
            obj.roleText = `🎯指定:絞り捲(${obj.effMakuriRate.toFixed(1)}%)`;
            manualNotes.push(`${c}コース(${obj.boatId}号艇・${obj.b.name})の【絞りまくり】を指定 → 内枠を絞って潰し、${c < 6 ? c + 1 + "コース以下が外連動" : "外連動"}`);
            for (let inner = 1; inner < c; inner++) {
              courseEval[inner].firstScore -= (inner === c - 1 ? 22 : 16) * cw.ws;
              courseEval[inner].placeScore -= (inner === c - 1 ? 16 : 10) * cw.ws;
              if (courseEval[inner].b.manualTactic === "auto") {
                courseEval[inner].roleText = "⚠️被弾・引き波";
                courseEval[inner].attackType = "hekomi";
              }
            }
            if (courseEval[c + 1] && courseEval[c + 1].b.manualTactic === "auto") {
              courseEval[c + 1].firstScore += (15 + vSashiMod) * cw.ws;
              courseEval[c + 1].placeScore += 28 * cw.ws;
              courseEval[c + 1].roleText = "⚡まくり差し連動";
              courseEval[c + 1].attackType = "makurisashi";
            }
            if (courseEval[c + 2] && courseEval[c + 2].b.manualTactic === "auto") {
              courseEval[c + 2].firstScore += (8 + vSashiMod) * cw.ws;
              courseEval[c + 2].placeScore += 20 * cw.ws;
              courseEval[c + 2].roleText = "⏳展開待ち浮上";
              courseEval[c + 2].attackType = "tenkaimachi";
            }
          } else if (tac === "makuri_nosqueeze") {
            obj.firstScore += (34 + vMakuriMod) * cw.ws;
            obj.placeScore += 22 * cw.ws;
            obj.roleText = `🎯指定:絞らない捲(${obj.effMakuriRate.toFixed(1)}%)`;
            manualNotes.push(`${c}コース(${obj.boatId}号艇・${obj.b.name})の【絞らないまくり(ツケマイ)】を指定 → 内枠(2C${c >= 4 ? "・3C" : ""})を潰さず1Mで1号艇をツケマイ強襲、内差し勢(${courseEval[2].boatId}号艇等)が連動浮上`);
            courseEval[1].firstScore -= 22 * cw.ws;
            courseEval[1].placeScore -= 14 * cw.ws;
            if (courseEval[1].b.manualTactic === "auto") courseEval[1].roleText = "⚠️ツケマイ被弾";
            if (c >= 3 && courseEval[2].b.manualTactic === "auto") {
              courseEval[2].firstScore += (18 + vSashiMod) * cw.ws;
              courseEval[2].placeScore += 28 * cw.ws;
              courseEval[2].roleText = "📐ツケマイ連動内差";
              courseEval[2].attackType = "sashi";
            }
            if (c >= 4 && courseEval[3].b.manualTactic === "auto") {
              courseEval[3].firstScore += (12 + vSashiMod) * cw.ws;
              courseEval[3].placeScore += 22 * cw.ws;
              courseEval[3].roleText = "📐内残し差し連動";
              courseEval[3].attackType = "sashi";
            }
            if (courseEval[c + 1] && courseEval[c + 1].b.manualTactic === "auto") {
              courseEval[c + 1].placeScore += 15 * cw.ws;
              courseEval[c + 1].roleText = "⏳外追走・展開待";
              courseEval[c + 1].attackType = "tenkaimachi";
            }
          } else if (tac === "makurisashi") {
            obj.firstScore += (28 + vSashiMod) * cw.ws;
            obj.placeScore += 26 * cw.ws;
            obj.roleText = `🎯指定:捲差(${obj.effMsRate.toFixed(1)}%)`;
            manualNotes.push(`${c}コース(${obj.boatId}号艇・${obj.b.name})の【まくり差し】を指定`);
            if (courseEval[c - 1] && c > 2) {
              courseEval[c - 1].firstScore -= 12 * cw.ws;
              courseEval[c - 1].placeScore -= 8 * cw.ws;
            }
            if (courseEval[1] && courseEval[1].b.manualTactic === "auto") courseEval[1].placeScore += 10;
          } else if (tac === "tenkaimachi") {
            const clashBoost = hasActiveMakuri ? 14 : 6;
            obj.firstScore += (12 + vSashiMod + clashBoost) * cw.ws;
            obj.placeScore += (32 + clashBoost * 0.8) * cw.ws;
            obj.roleText = `🎯指定:展開待(${obj.effWaitRate.toFixed(0)}%)`;
            manualNotes.push(`${c}コース(${obj.boatId}号艇・${obj.b.name})の【展開待ち(最内・連動差し)】を指定 → 1Mもつれ・引き波を突いて上位浮上`);
          } else if (tac === "sotomai") {
            obj.firstScore += 8 * cw.ws;
            obj.placeScore += 24 * cw.ws;
            obj.roleText = "🎯指定:外マイ";
            manualNotes.push(`${c}コース(${obj.boatId}号艇・${obj.b.name})の【外マイ追走】を指定`);
          } else if (tac === "hekomi") {
            obj.firstScore -= 30 * cw.ws;
            obj.placeScore -= 25 * cw.ws;
            obj.roleText = "🎯指定:凹み壁崩壊";
            manualNotes.push(`${c}コース(${obj.boatId}号艇・${obj.b.name})の【壁崩壊】を指定 → ${c < 6 ? c + 1 + "コース攻め発動" : ""}`);
            if (courseEval[c + 1] && courseEval[c + 1].b.manualTactic === "auto") {
              courseEval[c + 1].firstScore += (24 + vMakuriMod) * cw.ws;
              courseEval[c + 1].placeScore += 15 * cw.ws;
              courseEval[c + 1].roleText = "🔥壁崩壊まくり";
              courseEval[c + 1].attackType = "makuri";
              if (courseEval[c + 2] && courseEval[c + 2].b.manualTactic === "auto") {
                courseEval[c + 2].placeScore += 22 * cw.ws;
                courseEval[c + 2].roleText = "⏳展開待ち連動";
                courseEval[c + 2].attackType = "tenkaimachi";
              }
            }
          }
        }

        for (let c = 1; c <= 6; c++) {
          const obj = courseEval[c];
          if (c >= 2) {
            if (af.nigashiTri) obj.placeScore += (obj.b.nigashiTri - 50.0) * 0.42 * cw.wc;
            if (af.env && af.partsTilt && (wave >= 5 || tide === "high") && obj.b.tilt >= 0.5) {
              obj.firstScore -= 12;
              obj.placeScore -= 10;
            }
          }
          if (obj.roleText === "標準") {
            if (c === 1) {
              obj.roleText = `🛡️イン先マイ(${obj.effMakuriRate.toFixed(0)}%)`;
              obj.attackType = "nige";
            } else if (c === 2) {
              if (obj.effMakuriRate > obj.effSashiRate) {
                obj.roleText = `🔥2Cまくり(${obj.effMakuriRate.toFixed(1)}%)`;
                obj.attackType = "makuri";
              } else {
                obj.roleText = `📐2C差し(${obj.effSashiRate.toFixed(1)}%)`;
                obj.attackType = "sashi";
              }
            } else if (c === 3 || c === 4) {
              const innerObj = courseEval[c - 1];
              if (obj.effMakuriRate >= obj.effMsRate && obj.effMakuriRate >= obj.effSashiRate) {
                if (innerObj.expectedSt - obj.expectedSt >= 0.018) {
                  obj.roleText = `🔥${c}C絞り捲(${obj.effMakuriRate.toFixed(1)}%)`;
                  obj.attackType = "makuri";
                } else {
                  obj.roleText = `🌊${c}C絞らない捲(${obj.effMakuriRate.toFixed(1)}%)`;
                  obj.attackType = "makuri_nosqueeze";
                }
              } else if (obj.effMsRate >= obj.effSashiRate) {
                obj.roleText = `⚡${c}C捲り差(${obj.effMsRate.toFixed(1)}%)`;
                obj.attackType = "makurisashi";
              } else {
                obj.roleText = `📐${c}C差し(${obj.effSashiRate.toFixed(1)}%)`;
                obj.attackType = "sashi";
              }
            } else if (c === 5) {
              if (obj.effMsRate >= 9.0) {
                obj.roleText = `⚡5Cまくり差(${obj.effMsRate.toFixed(1)}%)`;
                obj.attackType = "makurisashi";
              } else {
                obj.roleText = `⏳5C展開待(${obj.effWaitRate.toFixed(0)}%)`;
                obj.attackType = "tenkaimachi";
              }
            } else if (c === 6) {
              obj.roleText = `⏳6C展開待(${obj.effWaitRate.toFixed(0)}%)`;
              obj.attackType = "tenkaimachi";
            }
          }
        }

        const expWins = {};
        let sumExpWin = 0;
        for (let c = 1; c <= 6; c++) {
          const w = Math.exp((courseEval[c].firstScore - 100) / 22);
          expWins[c] = w;
          sumExpWin += w;
        }
        for (let c = 1; c <= 6; c++) {
          courseEval[c].unifiedWinPct = Math.round((expWins[c] / (sumExpWin || 1)) * 1000) / 10;
          courseEval[c].unifiedTriPct = Math.min(96.0, Math.max(8.0, Math.round((courseEval[c].unifiedWinPct * 1.45 + courseEval[c].placeScore * 0.36) * 10) / 10));
        }

        renderCourseTacticsGrid();
        renderCourseAttackMatrix(courseEval);
        renderSlitMap(courseEval, kadoCourse);
        const slitFormation = analyzeSlitFormation(courseEval, kadoCourse);
        // 103,857レース実測データ（隊形別1着率/連対率＋2C出方別決まり手）を既存スコアへ統合加算
        const BASE_WIN_100K = [0, 56, 13, 12, 10, 6, 3];
        const BASE_REN_100K = [0, 74, 41, 34, 24, 17, 10];
        if (slitFormation && Array.isArray(slitFormation.win1) && Array.isArray(slitFormation.ren2)) {
          const empScale = slitFormation.isManual ? 0.55 : 0.42;
          for (let c = 1; c <= 6; c++) {
            if (!courseEval[c]) continue;
            const dWin = (slitFormation.win1[c] ?? BASE_WIN_100K[c]) - BASE_WIN_100K[c];
            const dRen = (slitFormation.ren2[c] ?? BASE_REN_100K[c]) - BASE_REN_100K[c];
            courseEval[c].firstScore += dWin * empScale;
            courseEval[c].placeScore += dRen * (empScale * 0.78);
          }
        }
        // 2コースの出方別（1CとのST差）実測データを決まり手率・スコアへ統合
        const c2Gap = slitFormation?.c2Gap;
        if (c2Gap && courseEval[2]) {
          if (c2Gap.bucket === "c2_far_ahead") {
            // 0.05秒以上前: 逃げ24%・直まくり20.7%・差し20%・まくり差し15%
            courseEval[1].firstScore -= 14;
            courseEval[2].firstScore += 12;
            courseEval[2].effMakuriRate = Math.min(55, (courseEval[2].effMakuriRate || 8) + 14);
            courseEval[2].effSashiRate = Math.min(55, (courseEval[2].effSashiRate || 12) + 6);
            if (courseEval[3]) courseEval[3].effMsRate = Math.min(45, (courseEval[3].effMsRate || 6) + 4);
          } else if (c2Gap.bucket === "c2_ahead") {
            // 0.02〜0.04秒前: 逃げ47%・差し17%・直まくり3.9%(差しになる)
            courseEval[1].firstScore -= 5;
            courseEval[2].firstScore += 5;
            courseEval[2].effSashiRate = Math.min(55, (courseEval[2].effSashiRate || 12) + 5);
          } else if (c2Gap.bucket === "c2_far_behind") {
            // 0.05秒以上後ろ: 逃げ61%・差し6.5%・直まくり0.4%・まくり差し15%
            courseEval[1].firstScore += 4;
            courseEval[2].effSashiRate = Math.max(2, (courseEval[2].effSashiRate || 12) - 6);
            courseEval[2].effMakuriRate = Math.max(1, (courseEval[2].effMakuriRate || 6) - 4);
            if (courseEval[3]) courseEval[3].effMsRate = Math.min(45, (courseEval[3].effMsRate || 6) + 5);
            if (courseEval[4]) courseEval[4].effMsRate = Math.min(45, (courseEval[4].effMsRate || 6) + 3);
          } else if (c2Gap.bucket === "c2_behind") {
            // 0.02〜0.04秒後ろ: 逃げ61%・差し10%
            courseEval[1].firstScore += 4;
            courseEval[2].effSashiRate = Math.max(3, (courseEval[2].effSashiRate || 12) - 3);
          }
        }
        const m1Scenario = apply1MScenarioAdjustment(courseEval, kadoCourse, slitFormation);
        const currentSeriesName = (document.getElementById("raceSeriesInput")?.value || INITIAL_SERVER_DATA?.meta?.seriesName || "").trim();
        const simV3 = SimulationV3.runBayesianEngine(
          courseEval, venue, kadoCourse,
          {
            windDir, windSpeed, wave, tide, deepIn, kadoCourse,
            stabilizer: !!document.getElementById("stabilizerPlate")?.checked,
            shortenedLaps: !!document.getElementById("shortenedLaps")?.checked,
            userMarks: getUserMarks(),
            seriesKey: currentSeriesName ? `${venue.name}｜${currentSeriesName}` : ""
          },
          slitFormation, m1Scenario
        );
        window.lastSimV3 = simV3;
        renderScenarioRanking(simV3);

        const kimariteStats = renderKimariteBars(courseEval, slitFormation, m1Scenario);
        // Phase 3: イン逃げ率・非イン逆転率をSimulationV3（120通り周辺確率）へ完全同期
        kimariteStats.inEscapePct = simV3.inEscapePct;
        kimariteStats.nonInPct = simV3.nonInPct;
        const barInEl = document.getElementById("verdictBarIn");
        const barNonInEl = document.getElementById("verdictBarNonIn");
        const pctInEl = document.getElementById("verdictPctIn");
        const pctNonInEl = document.getElementById("verdictPctNonIn");
        if (barInEl) barInEl.style.width = `${simV3.inEscapePct}%`;
        if (barNonInEl) barNonInEl.style.width = `${simV3.nonInPct}%`;
        if (pctInEl) pctInEl.textContent = `🟦 イン逃げ ${simV3.inEscapePct}%`;
        if (pctNonInEl) pctNonInEl.textContent = `🟥 非イン逆転 ${simV3.nonInPct}%`;
        simV3.confidence = computePredictionConfidence(simV3, courseEval, { windSpeed, wave });
        renderConfidenceBadge(simV3.confidence);

        drawSlitCanvas(courseEval, kadoCourse, venue, raceNo, raceGrade, windDir, windSpeed);
        drawFirstMarkCanvas(courseEval, kadoCourse, venue, raceNo, raceGrade, windDir, windSpeed, kimariteStats);
        renderScoreTable(courseEval);

        const upsetIndex = RaceAnalyzer.calculateUpsetIndex(courseEval, venue, windSpeed, wave, deepIn);
        const raceType = RaceAnalyzer.classifyRaceType(courseEval, upsetIndex, kadoCourse, windDir, windSpeed);
        UIManager.renderRaceTypeHeader(raceType, upsetIndex);

        generateNarrativeAndBets(
          courseEval, venue, raceNo, raceGrade, g1Active, windDir, windSpeed, wave, tide,
          kadoCourse, deepIn, kadoMakuriTrigger, manualNotes, kimariteStats, couplingNotes
        );
        evaluateUserPredictions();
      }

      function renderCourseAttackMatrix(courseEval) {
        const tbody = document.getElementById("courseAttackMatrixBody");
        if (!tbody) return;
        tbody.innerHTML = "";
        for (let c = 1; c <= 6; c++) {
          const obj = courseEval[c];
          const makuriLabel = c === 1 ? `逃げ ${obj.effMakuriRate.toFixed(1)}%` : `まくり ${obj.effMakuriRate.toFixed(1)}%`;
          const sashiHighlight = c >= 2 && obj.effSashiRate >= obj.effMakuriRate && obj.effSashiRate >= obj.effMsRate ? "text-emerald-300 font-black underline" : "text-emerald-300/80";
          const makuriHighlight = c === 1 || (obj.effMakuriRate > obj.effSashiRate && obj.effMakuriRate >= obj.effMsRate) ? "text-rose-300 font-black underline" : "text-rose-300/80";
          const msHighlight = c >= 2 && obj.effMsRate > obj.effMakuriRate && obj.effMsRate > obj.effSashiRate ? "text-amber-300 font-black underline" : "text-amber-300/80";

          const reasonBadge = obj.couplingReason && obj.couplingReason !== "標準水準(同体並走)"
            ? `<span class="bg-amber-950/70 border border-amber-500/40 text-amber-200 px-1.5 py-0.5 rounded text-[10px] font-bold">${obj.couplingReason}</span>`
            : `<span class="text-slate-500 text-[10px]">標準水準(同体並走)</span>`;

          const isManual = obj.b.manualTactic !== "auto";
          const tacticSelectHtml = `
            <div class="flex items-center gap-1">
              <select onchange="updateCourseManualTactic(${c}, this.value)" class="text-[10px] font-bold py-0.5 px-1 rounded ${isManual ? "bg-pink-950 text-pink-200 border border-pink-500 font-black shadow" : "bg-slate-800 text-sky-200 border border-slate-700"}">
                <option value="auto" ${obj.b.manualTactic === "auto" ? "selected" : ""}>🤖 自動: ${obj.roleText}</option>
                <option value="nige" ${obj.b.manualTactic === "nige" ? "selected" : ""}>🛡️ 逃げ(先マイ)</option>
                <option value="sashi" ${obj.b.manualTactic === "sashi" ? "selected" : ""}>📐 差し(1M差し)</option>
                <option value="makuri" ${obj.b.manualTactic === "makuri" ? "selected" : ""}>🔥 絞りまくり(内潰し)</option>
                <option value="makuri_nosqueeze" ${obj.b.manualTactic === "makuri_nosqueeze" ? "selected" : ""}>🌊 ツケマイ・外マイ(絞らない捲)</option>
                <option value="makurisashi" ${obj.b.manualTactic === "makurisashi" ? "selected" : ""}>⚡ まくり差し</option>
                <option value="tenkaimachi" ${obj.b.manualTactic === "tenkaimachi" ? "selected" : ""}>🎯 二番差し・最内差し</option>
                                <option value="hekomi" ${obj.b.manualTactic === "hekomi" ? "selected" : ""}>⚠️ スタート後手(壁不安)</option>
              </select>
              ${isManual ? '<span class="text-[9px] bg-pink-600 text-white font-bold px-1 rounded">手動</span>' : ""}
            </div>
          `;

          tbody.innerHTML += `
          <tr>
            <td class="py-1 font-bold text-slate-300">${c}コース${obj.isKado ? '<span class="text-[9px] bg-rose-600 text-white px-1 rounded ml-1">カド</span>' : ""}</td>
            <td class="py-1 flex items-center gap-1.5"><span class="boat-${obj.boatId} w-5 h-5 rounded text-[11px] font-black flex items-center justify-center">${obj.boatId}</span><span class="font-bold text-white">${obj.b.name}</span></td>
            <td class="py-1">${tacticSelectHtml}</td>
            <td class="py-1 text-right font-mono ${sashiHighlight}">${c === 1 ? `抜き ${obj.effSashiRate.toFixed(1)}%` : `${obj.effSashiRate.toFixed(1)}%`}</td>
            <td class="py-1 text-right font-mono ${makuriHighlight}">${makuriLabel}</td>
            <td class="py-1 text-right font-mono ${msHighlight}">${c === 1 ? "-" : `${obj.effMsRate.toFixed(1)}%`}</td>
            <td class="py-1 text-right font-mono text-purple-300 font-bold">${obj.effWaitRate.toFixed(1)}%</td>
            <td class="py-1 pl-2">${reasonBadge}</td>
          </tr>`;
        }
      }

      function renderSlitMap(courseEval, kadoCourse) {
        const container = document.getElementById("slitLanes");
        if (!container) return;
        container.innerHTML = "";
        for (let c = 1; c <= 6; c++) {
          const obj = courseEval[c];
          const leftPct = Math.max(14, Math.min(72, 38 + (obj.slitPower - 55) * 0.80));
          const displayName = (obj.b.name || `${obj.boatId}号艇`).replace(/\s+/g, "");
          let arrowBadge = "";
          if (obj.attackType === "makuri") arrowBadge = `<span class="text-[10px] text-rose-400 font-bold ml-1">🔥絞り捲(${obj.effMakuriRate.toFixed(0)}%)</span>`;
          else if (obj.attackType === "makuri_nosqueeze") arrowBadge = `<span class="text-[10px] text-cyan-300 font-bold ml-1">🌊絞らない捲(${obj.effMakuriRate.toFixed(0)}%)</span>`;
          else if (obj.attackType === "makurisashi") arrowBadge = `<span class="text-[10px] text-amber-300 font-bold ml-1">⚡捲差(${obj.effMsRate.toFixed(0)}%)</span>`;
          else if (obj.attackType === "sashi") arrowBadge = `<span class="text-[10px] text-emerald-400 font-bold ml-1">📐差し(${obj.effSashiRate.toFixed(0)}%)</span>`;
          else if (obj.attackType === "tenkaimachi") arrowBadge = `<span class="text-[10px] text-purple-300 font-bold ml-1">⏳展開待(${obj.effWaitRate.toFixed(0)}%)</span>`;
          else if (obj.attackType === "sotomai") arrowBadge = `<span class="text-[10px] text-cyan-300 font-bold ml-1">🌀外マイ</span>`;
          else if (obj.attackType === "hekomi") arrowBadge = `<span class="text-[10px] text-slate-400 font-bold ml-1">⚠️被弾/凹</span>`;
          else if (c === 1) arrowBadge = `<span class="text-[10px] text-sky-400 font-bold ml-1">➡先マイ(${obj.effMakuriRate.toFixed(0)}%)</span>`;
          container.innerHTML += `
          <div class="slit-lane ${c === kadoCourse ? "kado-line" : ""}">
            <span class="text-[10px] text-slate-400 w-14 pl-1 font-mono">${c}C ${c >= kadoCourse ? "🔥ダ" : "ス"}</span>
            <div style="left:${leftPct}%;" class="absolute flex items-center gap-1.5 transition-all duration-200">
              <span class="boat-${obj.boatId} px-2 py-0.5 rounded text-xs font-black shadow">${obj.boatId}</span>
              <span class="text-[11px] font-bold text-white whitespace-nowrap">${displayName} <span class="font-mono text-sky-300">(.${Math.round(obj.expectedSt * 100).toString().padStart(2, "0")})</span>${arrowBadge}</span>
            </div>
          </div>`;
        }
      }

      function drawClassicBoatIcon(ctx, x, y, scale, boatId, angleRad, alpha = 1.0, labelText = "", rankBadge = "") {
        const c = BOAT_COLORS[boatId] || BOAT_COLORS[1];
        ctx.save();
        ctx.globalAlpha = alpha;
        ctx.translate(x, y);
        ctx.rotate(angleRad);
        ctx.scale(scale, scale);

        ctx.fillStyle = "#ffffff";
        ctx.strokeStyle = "#0f172a";
        ctx.lineWidth = 2.2;
        ctx.beginPath();
        ctx.moveTo(-48, -22); ctx.lineTo(14, -22); ctx.lineTo(54, 0); ctx.lineTo(14, 22); ctx.lineTo(-48, 22);
        ctx.closePath(); ctx.fill(); ctx.stroke();

        ctx.fillStyle = c.body;
        ctx.strokeStyle = c.innerBorder;
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(-44, -18); ctx.lineTo(12, -18); ctx.lineTo(30, -8); ctx.lineTo(30, 8); ctx.lineTo(12, 18); ctx.lineTo(-44, 18);
        ctx.closePath(); ctx.fill(); ctx.stroke();

        ctx.strokeStyle = "#64748b";
        ctx.lineWidth = 1.1;
        ctx.beginPath(); ctx.moveTo(30, -8); ctx.lineTo(51, 0); ctx.lineTo(30, 8); ctx.stroke();

        ctx.fillStyle = "#090d16";
        ctx.fillRect(-55, -8, 12, 16);

        const numCenterX = -10;
        ctx.fillStyle = "#ffffff";
        ctx.strokeStyle = boatId === 1 ? "#475569" : c.innerBorder;
        ctx.lineWidth = 2.2;
        ctx.beginPath(); ctx.arc(numCenterX, 0, 15, 0, Math.PI * 2); ctx.fill(); ctx.stroke();

        ctx.save();
        ctx.translate(numCenterX, 0);
        ctx.rotate(-angleRad);
        ctx.fillStyle = c.numText;
        ctx.font = "900 21px sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(String(boatId), 0, 1);
        ctx.restore();
        ctx.restore();

        if (labelText && alpha >= 0.9) {
          ctx.save();
          const noseDist = 42 * scale;
          const lx = x + Math.cos(angleRad) * noseDist;
          const ly = y + Math.sin(angleRad) * noseDist;
          const fullLabel = rankBadge ? `${rankBadge} ${labelText}` : labelText;
          ctx.font = "bold 12px sans-serif";
          const tw = ctx.measureText(fullLabel).width + 14;
          const bx = lx - tw - 4;
          const by = ly - 10;
          ctx.fillStyle = "rgba(15, 23, 42, 0.90)";
          ctx.fillRect(bx, by, tw, 20);
          ctx.strokeStyle = c.body === "#111827" ? "#94a3b8" : c.body;
          ctx.lineWidth = 1.5;
          ctx.strokeRect(bx, by, tw, 20);
          ctx.fillStyle = "#ffffff";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(fullLabel, bx + tw / 2, by + 10);
          ctx.restore();
        }
      }

      function drawSlitCanvas(courseEval, kadoCourse, venue, raceNo, raceGrade, windDir, windSpeed) {
        const canvas = document.getElementById("slitCanvas");
        if (!canvas) return;
        const W = 920, H = 400;
        if (canvas.width !== W * 2 || canvas.height !== H * 2) { canvas.width = W * 2; canvas.height = H * 2; }
        const ctx = canvas.getContext("2d");
        ctx.save(); ctx.scale(2, 2);

        ctx.fillStyle = "#18d4f2"; ctx.fillRect(0, 0, W, H);
        ctx.fillStyle = "#0f172a"; ctx.fillRect(0, 0, W, 40);
        ctx.fillStyle = "#ffffff"; ctx.font = "bold 15px sans-serif"; ctx.textAlign = "left";
        const gStr = raceGrade === "ippan" ? "一般" : raceGrade;
        const wStr = windDir === "head" ? `向かい風${windSpeed}m` : windDir === "tail" ? `追い風${windSpeed}m` : windDir === "cross" ? `横風${windSpeed}m` : "無風";
        ctx.fillText(`🎓 ぼーとだいがくせい｜${venue.name} ${raceNo}R (${gStr}) 想定スリット隊形（6艇）`, 14, 25);

        ctx.fillStyle = "#38bdf8"; ctx.font = "bold 13px sans-serif"; ctx.textAlign = "right";
        ctx.fillText(`${wStr} ／ カド: ${kadoCourse}コース`, W - 14, 25);

        const startX = 735;
        const stToX = (stVal) => Math.max(200, Math.min(730, startX - stVal * 2000));

        [
          { st: 0.20, label: ".20 (遅れ)" }, { st: 0.15, label: ".15 (標準)" },
          { st: 0.10, label: ".10 (好ST)" }, { st: 0.05, label: ".05 (踏み込み)" }
        ].forEach(t => {
          const tx = stToX(t.st);
          ctx.strokeStyle = "rgba(15, 23, 42, 0.22)"; ctx.lineWidth = 1.5; ctx.setLineDash([6, 4]);
          ctx.beginPath(); ctx.moveTo(tx, 42); ctx.lineTo(tx, H - 26); ctx.stroke(); ctx.setLineDash([]);
          ctx.fillStyle = "#0f172a"; ctx.font = "bold 12px sans-serif"; ctx.textAlign = "center";
          ctx.fillText(t.label, tx, H - 8);
        });

        ctx.strokeStyle = "#dc2626"; ctx.lineWidth = 4;
        ctx.beginPath(); ctx.moveTo(startX, 42); ctx.lineTo(startX, H - 24); ctx.stroke();
        ctx.fillStyle = "#dc2626"; ctx.font = "900 13px sans-serif"; ctx.textAlign = "center";
        ctx.fillText("START (0.00)", startX, H - 8);

        const topY = 48, laneH = 54;
        for (let c = 1; c <= 6; c++) {
          const obj = courseEval[c];
          const yCenter = topY + (c - 0.5) * laneH;
          const yTop = topY + (c - 1) * laneH;

          ctx.strokeStyle = "rgba(15, 23, 42, 0.15)"; ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(10, yTop + laneH); ctx.lineTo(W - 10, yTop + laneH); ctx.stroke();

          if (c === kadoCourse) {
            ctx.strokeStyle = "#e11d48"; ctx.lineWidth = 3; ctx.setLineDash([10, 5]);
            ctx.beginPath(); ctx.moveTo(10, yTop); ctx.lineTo(W - 10, yTop); ctx.stroke(); ctx.setLineDash([]);
            ctx.fillStyle = "#e11d48"; ctx.font = "900 11px sans-serif"; ctx.textAlign = "left";
            ctx.fillText(`▼ ${kadoCourse}コースカド（ダッシュ境界線）`, 145, yTop + 12);
          }

          const cleanName = (obj.b.name || `${obj.boatId}号艇`).replace(/\s+/g, "");
          ctx.fillStyle = "#0f172a"; ctx.font = "900 14px sans-serif"; ctx.textAlign = "left";
          ctx.fillText(`${c}コース`, 14, yCenter - 5);
          ctx.font = "bold 12px sans-serif"; ctx.fillStyle = c >= kadoCourse ? "#be123c" : "#1e293b";
          ctx.fillText(`${cleanName} (${(obj.b.exTime || 6.80).toFixed(2)}s)`, 14, yCenter + 13);

          const noseX = stToX(obj.expectedSt);
          drawClassicBoatIcon(ctx, noseX - 35, yCenter, 0.66, obj.boatId, 0, 1.0, "");

          const stText = `.${Math.round(obj.expectedSt * 100).toString().padStart(2, "0")}`;
          let atkLabel = "➡逃げ先マイ";
          if (obj.attackType === "makuri") atkLabel = `🔥絞り捲(${obj.effMakuriRate.toFixed(0)}%)`;
          else if (obj.attackType === "makuri_nosqueeze") atkLabel = `🌊絞らない捲(${obj.effMakuriRate.toFixed(0)}%)`;
          else if (obj.attackType === "makurisashi") atkLabel = `⚡まくり差(${obj.effMsRate.toFixed(0)}%)`;
          else if (obj.attackType === "sashi") atkLabel = `📐差し(${obj.effSashiRate.toFixed(0)}%)`;
          else if (obj.attackType === "tenkaimachi") atkLabel = `⏳展開待(${obj.effWaitRate.toFixed(0)}%)`;
          else if (obj.attackType === "sotomai") atkLabel = "🌀外マイ";
          else if (obj.attackType === "hekomi") atkLabel = "⚠️凹み・被弾";

          ctx.fillStyle = "rgba(15, 23, 42, 0.88)"; ctx.fillRect(noseX + 8, yCenter - 13, 162, 26);
          ctx.fillStyle = "#38bdf8"; ctx.font = "900 13px monospace"; ctx.textAlign = "left";
          ctx.fillText(`ST${stText}`, noseX + 14, yCenter + 4);
          ctx.fillStyle = "#ffffff"; ctx.font = "bold 12px sans-serif";
          ctx.fillText(atkLabel, noseX + 64, yCenter + 4);
        }
        ctx.restore();
      }

      function downloadFirstMarkImage() {
        const canvas = document.getElementById("firstMarkCanvas");
        if (!canvas) return;
        const a = document.createElement("a");
        const vCode = document.getElementById("venueSelect")?.value || "04";
        const rno = document.getElementById("raceNoSelect")?.value || "12";
        const mode = document.getElementById("firstMarkViewMode")?.value || "auto";
        a.href = canvas.toDataURL("image/png");
        a.download = `boatrace_${vCode}_${rno}R_1mark_${mode}.png`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        showImageToast("💾 1マーク展開図(PNG)を保存しました！");
      }

      function drawFirstMarkCanvas(courseEval, kadoCourse, venue, raceNo, raceGrade, windDir, windSpeed, kimariteStats) {
        const canvas = document.getElementById("firstMarkCanvas");
        if (!canvas) return;
        const W = 960, H = 680;
        if (canvas.width !== W * 2 || canvas.height !== H * 2) {
          canvas.width = W * 2;
          canvas.height = H * 2;
        }
        const ctx = canvas.getContext("2d");
        ctx.save();
        ctx.scale(2, 2);

        const viewMode = document.getElementById("firstMarkViewMode")?.value || "auto";
        const inPct = Number(kimariteStats?.inEscapePct ?? 50);
        const nonInPct = Number(kimariteStats?.nonInPct ?? (100 - inPct));
        const isUpsetVisual = (viewMode === "upset") || (viewMode === "auto" && inPct < 48);
        const modeBadgeText = viewMode === "in_escape"
          ? "🟦 イン逃げ本線図"
          : viewMode === "upset"
            ? "🟥 逆転・波乱展開図"
            : (isUpsetVisual ? "🏆 最有力：波乱展開" : "🏆 最有力：イン逃げ本線");
        const modeBadgeColor = isUpsetVisual ? "#f43f5e" : "#38bdf8";

        const userMarksObj = typeof getUserMarks === "function" ? getUserMarks() : { marks: {}, absent: new Set() };
        const absentSet = userMarksObj.absent || new Set();
        const markSym = { honmei: "◎", taikou: "○", tana: "▲", renka: "△", elim: "×", absent: "欠" };

        const waveVal = Number(document.getElementById("waveInput")?.value || 2);
        const stabOn = !!document.getElementById("stabilizerPlate")?.checked;
        const shortOn = !!document.getElementById("shortenedLaps")?.checked;
        const conf = window.lastSimV3?.confidence || { rank: "B", score: 50, recommendedFormation: "" };

        // ヘルパー：角丸四角
        const fillRoundRect = (x, y, w, h, r, fill, stroke, lw = 1.5) => {
          ctx.beginPath();
          ctx.moveTo(x + r, y);
          ctx.lineTo(x + w - r, y);
          ctx.quadraticCurveTo(x + w, y, x + w, y + r);
          ctx.lineTo(x + w, y + h - r);
          ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
          ctx.lineTo(x + r, y + h);
          ctx.quadraticCurveTo(x, y + h, x, y + h - r);
          ctx.lineTo(x, y + r);
          ctx.quadraticCurveTo(x, y, x + r, y);
          ctx.closePath();
          if (fill) { ctx.fillStyle = fill; ctx.fill(); }
          if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw; ctx.stroke(); }
        };

        // 1. 深みのあるスタジアム水面背景
        const waterGrad = ctx.createLinearGradient(0, 48, W, H - 76);
        waterGrad.addColorStop(0, "#072b47");
        waterGrad.addColorStop(0.42, "#0b496e");
        waterGrad.addColorStop(0.75, "#0e5e82");
        waterGrad.addColorStop(1, "#072f4d");
        ctx.fillStyle = waterGrad;
        ctx.fillRect(0, 0, W, H);

        // 繊細な水面リップル＆水域ガイド
        ctx.save();
        ctx.strokeStyle = "rgba(186, 230, 253, 0.08)";
        ctx.lineWidth = 1;
        for (let wy = 72; wy < H - 82; wy += 26) {
          ctx.beginPath();
          ctx.moveTo(16, wy);
          ctx.bezierCurveTo(W * 0.3, wy + 4, W * 0.65, wy - 4, W - 16, wy);
          ctx.stroke();
        }
        // ホームストレッチ／バックストレッチ表記
        ctx.fillStyle = "rgba(186, 230, 253, 0.22)";
        ctx.font = "900 13px sans-serif";
        ctx.textAlign = "left";
        ctx.fillText("◀ BACK STRETCH（出口・バック側）", 26, 74);
        ctx.fillText("HOME STRETCH（進入・スリット側） ▶", 26, H - 92);
        ctx.restore();

        // 2. 1マークブイ位置＆戦術ガイドリング
        const buoyX = 430, buoyY = 308;
        ctx.save();
        [52, 98, 148, 198].forEach((rad, idx) => {
          ctx.strokeStyle = idx === 0 ? "rgba(251, 191, 36, 0.28)" : "rgba(186, 230, 253, 0.14)";
          ctx.lineWidth = idx === 0 ? 1.5 : 1;
          ctx.setLineDash([5, 5]);
          ctx.beginPath();
          ctx.arc(buoyX, buoyY, rad, -Math.PI * 0.85, Math.PI * 0.55);
          ctx.stroke();
        });
        ctx.setLineDash([]);
        ctx.restore();

        // リアルな引き波（白波）ゾーン描画（1M外側の旋回帯）
        ctx.save();
        for (let wi = 0; wi < 4; wi++) {
          ctx.strokeStyle = `rgba(240, 249, 255, ${0.22 - wi * 0.045})`;
          ctx.lineWidth = 10 - wi * 1.8;
          ctx.lineCap = "round";
          ctx.beginPath();
          ctx.arc(buoyX + 18, buoyY + 4, 72 + wi * 20, -Math.PI * 0.35, Math.PI * 0.32);
          ctx.stroke();
        }
        fillRoundRect(buoyX + 106, buoyY + 54, 86, 20, 10, "rgba(15, 23, 42, 0.65)", "rgba(224, 242, 254, 0.45)", 1);
        ctx.fillStyle = "#e0f2fe";
        ctx.font = "bold 10px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("🌊 引き波ゾーン", buoyX + 149, buoyY + 67);
        ctx.restore();

        // 立体1マークブイ
        ctx.save();
        ctx.translate(buoyX, buoyY);
        ctx.fillStyle = "rgba(186, 230, 253, 0.16)";
        ctx.beginPath(); ctx.arc(0, 0, 32, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = "rgba(2, 6, 23, 0.45)";
        ctx.beginPath(); ctx.arc(3, 5, 22, 0, Math.PI * 2); ctx.fill();
        const br = 21;
        ctx.fillStyle = "#ffffff";
        ctx.beginPath(); ctx.arc(0, 0, br, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = "#ef4444";
        ctx.beginPath(); ctx.moveTo(0, 0); ctx.arc(0, 0, br, -Math.PI * 0.75, -Math.PI * 0.25); ctx.closePath(); ctx.fill();
        ctx.beginPath(); ctx.moveTo(0, 0); ctx.arc(0, 0, br, Math.PI * 0.25, Math.PI * 0.75); ctx.closePath(); ctx.fill();
        ctx.strokeStyle = "#0f172a"; ctx.lineWidth = 2.4;
        ctx.beginPath(); ctx.arc(0, 0, br, 0, Math.PI * 2); ctx.stroke();
        ctx.restore();

        fillRoundRect(buoyX - 88, buoyY - 12, 54, 24, 6, "rgba(15, 23, 42, 0.88)", "#fbbf24", 1.5);
        ctx.fillStyle = "#fde68a";
        ctx.font = "900 12px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("1M", buoyX - 61, buoyY + 4);

        // 3. 風向きコンパス＆水面条件HUD（右上）
        const windLabelMap = {
          head: { txt: "向かい風", ang: Math.PI },
          tail: { txt: "追い風", ang: 0 },
          cross_l: { txt: "左横風", ang: Math.PI * 0.5 },
          cross_r: { txt: "右横風", ang: -Math.PI * 0.5 },
          calm: { txt: "無風", ang: null }
        };
        const wInfo = windLabelMap[windDir] || { txt: "無風", ang: null };
        fillRoundRect(W - 216, 58, 200, stabOn || shortOn ? 54 : 36, 8, "rgba(15, 23, 42, 0.84)", "rgba(56, 189, 248, 0.45)", 1.2);
        // 風向き矢印
        ctx.save();
        ctx.translate(W - 196, 76);
        ctx.strokeStyle = "#38bdf8"; ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.arc(0, 0, 11, 0, Math.PI * 2); ctx.stroke();
        if (wInfo.ang !== null && windSpeed > 0) {
          ctx.rotate(wInfo.ang);
          ctx.strokeStyle = "#fbbf24"; ctx.fillStyle = "#fbbf24"; ctx.lineWidth = 2;
          ctx.beginPath(); ctx.moveTo(-7, 0); ctx.lineTo(6, 0); ctx.stroke();
          ctx.beginPath(); ctx.moveTo(8, 0); ctx.lineTo(2, -4); ctx.lineTo(2, 4); ctx.closePath(); ctx.fill();
        } else {
          ctx.fillStyle = "#34d399";
          ctx.beginPath(); ctx.arc(0, 0, 3, 0, Math.PI * 2); ctx.fill();
        }
        ctx.restore();
        ctx.fillStyle = "#f8fafc";
        ctx.font = "bold 11px sans-serif";
        ctx.textAlign = "left";
        ctx.fillText(`${wInfo.txt} ${windSpeed}m ／ 波${waveVal}cm`, W - 178, 80);
        if (stabOn || shortOn) {
          ctx.fillStyle = "#fbbf24";
          ctx.font = "bold 10px sans-serif";
          ctx.fillText([stabOn ? "🛟安定板" : "", shortOn ? "⏩2周戦" : ""].filter(Boolean).join(" ・ "), W - 178, 100);
        }

        // 4. 6艇のシナリオ連動ランキング＆軌道計算
        const allCourses = [1, 2, 3, 4, 5, 6].map(c => courseEval[c]).filter(Boolean);
        const activeCourses = allCourses.filter(o => !o.isAbsent && !absentSet.has(o.boatId));

        // モード別のバック出口順位を算出
        const scoreForVisual = (o) => {
          const base = (o.unifiedWinPct || 0) * 1.4 + (o.firstScore || 0) * 0.55 + (o.placeScore || 0) * 0.35;
          if (viewMode === "in_escape") {
            return o.courseNo === 1 ? base + 80 : base;
          }
          if (viewMode === "upset") {
            return o.courseNo === 1 ? base * 0.58 : base + (o.courseNo >= 2 && o.courseNo <= 4 ? 18 : 8);
          }
          return base;
        };

        const rankedActive = [...activeCourses].sort((a, b) => scoreForVisual(b) - scoreForVisual(a));
        const rankMap = {};
        rankedActive.forEach((item, idx) => { rankMap[item.courseNo] = idx; });

        // 旋回半径レーン（内→外）
        const radiusPriority = activeCourses.map(obj => {
          const c = obj.courseNo;
          let effType = obj.attackType;
          if (viewMode === "in_escape" && c === 1) effType = "nige";
          if (viewMode === "upset" && c === 1) effType = "sotomai";
          let rScore = 24;
          if (effType === "sashi") rScore = 10 + c;
          else if (effType === "tenkaimachi") rScore = 16 + c * 1.4;
          else if (c === 1 && effType === "nige") rScore = 20;
          else if (effType === "makurisashi") rScore = 30 + c;
          else if (effType === "makuri_nosqueeze") rScore = 40 + c;
          else if (effType === "makuri") rScore = 46 + c;
          else rScore = 54 + c;
          return { c, rScore, effType };
        }).sort((a, b) => a.rScore - b.rScore);

        const laneMap = {};
        const effTypeMap = {};
        radiusPriority.forEach((item, idx) => {
          laneMap[item.c] = idx;
          effTypeMap[item.c] = item.effType;
        });

        const boatRenderQueue = [];
        const tList = [0.55, 0.43, 0.50, 0.57, 0.45, 0.52];

        for (let c = 1; c <= 6; c++) {
          const obj = courseEval[c];
          if (!obj) continue;
          const isAbs = !!(obj.isAbsent || absentSet.has(obj.boatId));
          const bColor = BOAT_COLORS[obj.boatId] || BOAT_COLORS[1];
          const cleanName = (obj.b?.name || `${obj.boatId}号艇`).split(" ")[0];
          const uMark = markSym[userMarksObj.marks?.[obj.boatId] || ""] || "";
          const startY = 368 + (c - 1) * 41;

          if (isAbs) {
            boatRenderQueue.push({ c, boatId: obj.boatId, bColor, cleanName, uMark, isAbs: true, startX: 252, startY });
            continue;
          }

          const rk = rankMap[c] ?? (c - 1);
          const laneIdx = laneMap[c] ?? (c - 1);
          const effType = effTypeMap[c] || obj.attackType;

          const stOffset = Math.max(-24, Math.min(30, (0.15 - (obj.expectedSt || 0.15)) * 380));
          const startX = 252 + stOffset - (c - 1) * 3.5;

          // 出口位置（重なり防止のためレーン間隔とリード差を綺麗に制御）
          const endAngle = -Math.PI * (0.93 - laneIdx * 0.015);
          const leadX = (2.5 - rk) * 32;
          const endX = Math.max(150, Math.min(545, 450 + laneIdx * 34 - leadX));
          const endY = Math.max(106, Math.min(276, 258 - laneIdx * 28));

          const p0x = startX + 32, p0y = startY;
          const p3x = endX - Math.cos(endAngle) * 32, p3y = endY - Math.sin(endAngle) * 32;

          let cp1x, cp1y, cp2x, cp2y;
          if (effType === "sashi" || effType === "tenkaimachi") {
            cp1x = 500 + laneIdx * 36; cp1y = startY - 22 - (c - 1) * 4;
            cp2x = 505 + laneIdx * 38; cp2y = endY + 34 + laneIdx * 5;
          } else if (effType === "makuri") {
            cp1x = 550 + (c - 1) * 42; cp1y = startY - 36 - (c - 1) * 6;
            cp2x = 585 + laneIdx * 42; cp2y = endY + 20 + laneIdx * 5;
          } else if (effType === "makurisashi") {
            cp1x = 528 + (c - 1) * 38; cp1y = startY - 18 - (c - 1) * 5;
            cp2x = 545 + laneIdx * 40; cp2y = endY + 26 + laneIdx * 6;
          } else {
            cp1x = 535 + (c - 1) * 42; cp1y = startY - 8 - (c - 1) * 5;
            cp2x = 565 + laneIdx * 42; cp2y = endY + 26 + laneIdx * 6;
          }

          const t = tList[c - 1] || 0.50;
          const mt = 1 - t;
          const midX = mt*mt*mt*p0x + 3*mt*mt*t*cp1x + 3*mt*t*t*cp2x + t*t*t*p3x;
          const midY = mt*mt*mt*p0y + 3*mt*mt*t*cp1y + 3*mt*t*t*cp2y + t*t*t*p3y;
          const dxdt = 3*mt*mt*(cp1x - p0x) + 6*mt*t*(cp2x - cp1x) + 3*t*t*(p3x - cp2x);
          const dydt = 3*mt*mt*(cp1y - p0y) + 6*mt*t*(cp2y - cp1y) + 3*t*t*(p3y - cp2y);
          const midAngle = Math.atan2(dydt, dxdt);

          let atkShort = "先マイ";
          if (effType === "makuri") atkShort = "絞り捲り";
          else if (effType === "makuri_nosqueeze") atkShort = "ツケマイ";
          else if (effType === "makurisashi") atkShort = "まくり差";
          else if (effType === "sashi") atkShort = "差し";
          else if (effType === "tenkaimachi") atkShort = "展開待ち";
          else if (effType === "sotomai") atkShort = "外マイ";

          boatRenderQueue.push({
            c, boatId: obj.boatId, bColor, cleanName, uMark, atkShort, rk, laneIdx, isAbs: false,
            isKado: c === kadoCourse, expectedSt: obj.expectedSt || 0.15,
            startX, startY, p0x, p0y, cp1x, cp1y, cp2x, cp2y, p3x, p3y, midX, midY, midAngle, endX, endY, endAngle
          });
        }

        // 5. 軌道ベジェ曲線＋矢印ヘッド描画（上位2艇はグロー強調）
        boatRenderQueue.filter(x => !x.isAbs).forEach(item => {
          ctx.save();
          // 外側ダークコントラスト縁取り
          ctx.strokeStyle = item.rk === 0 ? "rgba(251, 191, 36, 0.55)" : "rgba(2, 6, 23, 0.55)";
          ctx.lineWidth = item.rk === 0 ? 8.2 : 6.4;
          ctx.lineCap = "round";
          ctx.beginPath();
          ctx.moveTo(item.p0x, item.p0y);
          ctx.bezierCurveTo(item.cp1x, item.cp1y, item.cp2x, item.cp2y, item.p3x, item.p3y);
          ctx.stroke();

          // メイン艇色ライン
          ctx.strokeStyle = item.boatId === 2 ? "#94a3b8" : item.bColor.line;
          ctx.lineWidth = item.rk <= 1 ? 4.4 : 3.4;
          ctx.beginPath();
          ctx.moveTo(item.p0x, item.p0y);
          ctx.bezierCurveTo(item.cp1x, item.cp1y, item.cp2x, item.cp2y, item.p3x, item.p3y);
          ctx.stroke();

          // 進行方向矢印ヘッド（出口手前）
          const ax = item.p3x, ay = item.p3y, ang = item.endAngle;
          ctx.fillStyle = item.boatId === 2 ? "#cbd5e1" : item.bColor.line;
          ctx.beginPath();
          ctx.moveTo(ax + Math.cos(ang) * 7, ay + Math.sin(ang) * 7);
          ctx.lineTo(ax + Math.cos(ang + 2.5) * 10, ay + Math.sin(ang + 2.5) * 10);
          ctx.lineTo(ax + Math.cos(ang - 2.5) * 10, ay + Math.sin(ang - 2.5) * 10);
          ctx.closePath();
          ctx.fill();
          ctx.restore();
        });

        // 6. 進入側（左下）ボート＆整列ラベル描画
        boatRenderQueue.forEach(item => {
          if (item.isAbs) {
            fillRoundRect(16, item.startY - 12, 188, 24, 5, "rgba(30, 27, 46, 0.85)", "rgba(244, 63, 94, 0.5)", 1);
            ctx.fillStyle = "#fda4af";
            ctx.font = "bold 11px sans-serif";
            ctx.textAlign = "left";
            ctx.fillText(`${item.c}C ${item.boatId}号艇 ${item.cleanName}【欠場】`, 24, item.startY + 4);
            return;
          }
          drawClassicBoatIcon(ctx, item.startX, item.startY, 0.60, item.boatId, 0, 1.0, "");
          const pillW = 196;
          fillRoundRect(16, item.startY - 12, pillW, 24, 5, "rgba(15, 23, 42, 0.86)", item.isKado ? "#f59e0b" : "rgba(148, 163, 184, 0.35)", item.isKado ? 1.5 : 1);
          // 枠色チップ
          ctx.fillStyle = item.bColor.body;
          ctx.fillRect(20, item.startY - 8, 14, 16);
          ctx.fillStyle = item.bColor.numText;
          ctx.font = "900 10px monospace";
          ctx.textAlign = "center";
          ctx.fillText(String(item.boatId), 27, item.startY + 4);

          ctx.fillStyle = "#f8fafc";
          ctx.font = "bold 11px sans-serif";
          ctx.textAlign = "left";
          const mkPrefix = item.uMark ? `${item.uMark}` : "";
          ctx.fillText(`${item.c}C ${mkPrefix}${item.cleanName}`, 39, item.startY + 4);

          // 戦法バッジ
          ctx.fillStyle = item.isKado ? "#fcd34d" : "#7dd3fc";
          ctx.font = "bold 10px sans-serif";
          ctx.textAlign = "right";
          ctx.fillText(item.isKado ? `🔥カド･${item.atkShort}` : item.atkShort, 16 + pillW - 6, item.startY + 4);
        });

        // 7. 旋回頂点ゴースト艇（ターン時の傾き表現）
        boatRenderQueue.filter(x => !x.isAbs).forEach(item => {
          drawClassicBoatIcon(ctx, item.midX, item.midY, 0.56, item.boatId, item.midAngle, 0.36, "");
        });

        // 8. バックストレッチ出口艇（順位バッジ ①〜⑥＋選手名＋印）
        const rankCircles = ["①", "②", "③", "④", "⑤", "⑥"];
        boatRenderQueue.filter(x => !x.isAbs).forEach(item => {
          const dispLabel = item.uMark ? `${item.uMark}${item.cleanName}` : item.cleanName;
          drawClassicBoatIcon(ctx, item.endX, item.endY, 0.66, item.boatId, item.endAngle, 1.0, dispLabel, rankCircles[item.rk] || "");
        });

        // 9. 上部ブロードキャスト・ヘッダーバー
        ctx.fillStyle = "#090f1e";
        ctx.fillRect(0, 0, W, 48);
        const topBarGrad = ctx.createLinearGradient(0, 0, W, 0);
        topBarGrad.addColorStop(0, "#38bdf8");
        topBarGrad.addColorStop(0.5, "#f59e0b");
        topBarGrad.addColorStop(1, "#f43f5e");
        ctx.fillStyle = topBarGrad;
        ctx.fillRect(0, 0, W, 4);

        const gStr = raceGrade === "ippan" ? "一般" : raceGrade;
        ctx.fillStyle = "#ffffff";
        ctx.font = "900 16px sans-serif";
        ctx.textAlign = "left";
        ctx.fillText(`🌀 ${venue.name} ${raceNo}R（${gStr}）1マーク展開図`, 16, 31);

        // 表示モードバッジ
        fillRoundRect(334, 13, 152, 24, 12, "rgba(15, 23, 42, 0.95)", modeBadgeColor, 1.5);
        ctx.fillStyle = "#f8fafc";
        ctx.font = "bold 11px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(modeBadgeText, 410, 29);

        // 自信度＆逃げ率
        fillRoundRect(W - 442, 13, 128, 24, 6, "#1e293b", "#f59e0b", 1.2);
        ctx.fillStyle = "#fcd34d";
        ctx.font = "900 11px monospace";
        ctx.textAlign = "center";
        ctx.fillText(`自信度 ${conf.rank} (${conf.score}pt)`, W - 378, 29);

        ctx.fillStyle = "#e2e8f0";
        ctx.font = "bold 13px sans-serif";
        ctx.textAlign = "right";
        ctx.fillText(`🟦逃げ ${inPct}%  ｜  🟥非イン ${nonInPct}%`, W - 16, 30);

        // 10. 下部タクティカル・フッター（展開1行要約＋推奨フォーメーション＋ブランド）
        ctx.fillStyle = "#090f1e";
        ctx.fillRect(0, H - 76, W, 76);
        ctx.strokeStyle = "rgba(56, 189, 248, 0.35)";
        ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.moveTo(0, H - 76); ctx.lineTo(W, H - 76); ctx.stroke();

        const top1 = rankedActive[0];
        const top2 = rankedActive[1];
        const top3 = rankedActive[2];
        const top1Name = top1 ? (top1.b?.name || "").split(" ")[0] : "";
        const top2Name = top2 ? (top2.b?.name || "").split(" ")[0] : "";
        const top3Name = top3 ? (top3.b?.name || "").split(" ")[0] : "";

        const storyLine = isUpsetVisual
          ? `💬 展開ポイント：${top1?.courseNo || 3}C ${top1?.boatId || 3}号艇(${top1Name})の攻めが1Mを突破！${top2?.boatId || 4}号艇・${top3?.boatId || 2}号艇の連動浮上に注目。`
          : `💬 展開ポイント：1C ${courseEval[1]?.boatId || 1}号艇が先マイ押し切り本線。バック出口は ${top2?.boatId || 2}号艇(${top2Name})・${top3?.boatId || 3}号艇(${top3Name})の追走争い。`;

        ctx.fillStyle = "#f8fafc";
        ctx.font = "bold 13px sans-serif";
        ctx.textAlign = "left";
        ctx.fillText(storyLine, 16, H - 48);

        const formTxt = conf.recommendedFormation || `${top1?.boatId || 1}-${top2?.boatId || 2}${top3?.boatId || 3}-全`;
        ctx.fillStyle = "#34d399";
        ctx.font = "bold 12px monospace";
        ctx.fillText(`📐 推奨フォーメーション：${formTxt}   ｜   出口想定：①${top1?.boatId || "-"} → ②${top2?.boatId || "-"} → ③${top3?.boatId || "-"}`, 16, H - 20);

        ctx.fillStyle = "#38bdf8";
        ctx.font = "bold 12px sans-serif";
        ctx.textAlign = "right";
        ctx.fillText("🎓 ぼーとだいがくせい  @Boatrace__daisu", W - 16, H - 20);

        ctx.restore();
      }

      function showImageToast(msg) {
        const toast = document.getElementById("imageCopyToast");
        if (!toast) return;
        toast.textContent = msg;
        toast.classList.remove("hidden");
        setTimeout(() => toast.classList.add("hidden"), 3500);
      }

      async function copyCanvasToClipboard(canvasId, labelName) {
        const canvas = document.getElementById(canvasId);
        if (!canvas) return;
        const dataUrl = canvas.toDataURL("image/png");
        const prevModal = document.getElementById("copyPreviewModal");
        const prevImg = document.getElementById("copyPreviewImg");
        if (prevImg) prevImg.src = dataUrl;
        try {
          const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
          if (navigator.clipboard && window.ClipboardItem) {
            await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
            showImageToast(`✅ ${labelName}をクリップボードにコピーしました！Xやnoteの投稿欄でそのまま貼り付け(Ctrl+V)できます。`);
            return;
          }
        } catch (e) {}
        if (prevModal) prevModal.classList.remove("hidden");
        showImageToast(`📸 下に${labelName}を表示しました！右クリック「画像をコピー」またはスマホ長押しでコピーできます。`);
      }

      function createCombinedCanvas() {
        const c1 = document.getElementById("slitCanvas");
        const c2 = document.getElementById("firstMarkCanvas");
        if (!c1 || !c2) return null;
        const out = document.createElement("canvas");
        out.width = Math.max(c1.width, c2.width);
        out.height = c1.height + c2.height + 8;
        const ctx = out.getContext("2d");
        ctx.fillStyle = "#090d16";
        ctx.fillRect(0, 0, out.width, out.height);
        ctx.drawImage(c1, 0, 0);
        ctx.drawImage(c2, 0, c1.height + 8);
        return out;
      }

      async function copyCombinedSnsImage() {
        const combined = createCombinedCanvas();
        if (!combined) return;
        const dataUrl = combined.toDataURL("image/png");
        const prevModal = document.getElementById("copyPreviewModal");
        const prevImg = document.getElementById("copyPreviewImg");
        if (prevImg) prevImg.src = dataUrl;
        try {
          const blob = await new Promise(resolve => combined.toBlob(resolve, "image/png"));
          if (navigator.clipboard && window.ClipboardItem) {
            await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
            showImageToast("✅ スリット図＋1マーク展開図の【2枚合体画像】をクリップボードにコピーしました！そのままXやnoteに貼り付けできます！");
            return;
          }
        } catch (e) {}
        if (prevModal) prevModal.classList.remove("hidden");
        showImageToast("📸 下に【2枚合体画像】を表示しました！右クリック「画像をコピー」またはスマホ長押しで保存できます。");
      }

      function downloadCombinedSnsImage() {
        const combined = createCombinedCanvas();
        if (!combined) return;
        const a = document.createElement("a");
        const vCode = document.getElementById("venueSelect")?.value || "04";
        const rno = document.getElementById("raceNoSelect")?.value || "12";
        a.href = combined.toDataURL("image/png");
        a.download = `boatrace_${vCode}_${rno}R_slit_1mark.png`;
        document.body.appendChild(a); a.click(); document.body.removeChild(a);
        showImageToast("💾 スリット＋1マーク合体PNG画像をダウンロードしました！");
      }

      // 2024年11月〜2026年11月 103,857レース実測スリット隊形テーブル（1着率・連対率・最多2連単スジ）
      const SLIT_EMPIRICAL_100K = {
        flat:        { label: "📏 揃い（幅0.05秒以内）",     win1: [0,67,12,11, 5, 3, 2], ren2: [0,83,41,34,22,15, 5], topPairs: ["1-2(24.3%)", "1-3(19.5%)"], note: "6艇が0.05秒以内に揃う隊形（10万R実測: 1C逃げ67%）" },
        inner3_lead: { label: "🛡️ 内3先行（1〜3C先行）",     win1: [0,70,15,11, 2, 1, 1], ren2: [0,86,49,39,14, 8, 4], topPairs: ["1-2(30.3%)", "1-3(23.4%)"], note: "内3艇が外3艇より0.05秒以上先行（10万R実測: 1C逃げ70%・1-2が30.3%）" },
        inner_slope: { label: "📐 内先行の斜め（1→6遅れ）",  win1: [0,71,14, 9, 3, 2, 1], ren2: [0,87,46,34,21, 9, 3], topPairs: ["1-2(28.5%)", "1-3(22.1%)"], note: "内から外へ綺麗に遅れる斜め隊形（10万R実測: 1C逃げ71%）" },
        mid_concave: { label: "🎯 中凹み（3・4C凹み）",       win1: [0,72,10, 4, 4, 4, 6], ren2: [0,87,43,25,14,16,15], topPairs: ["1-2(28.3%)", "1-3(17.6%)"], note: "3・4コースが凹む隊形（10万R実測: 1C逃げ72%で超イン有利）" },
        mid_bulge:   { label: "⚡ 中膨らみ（3・4C先行）",     win1: [0,37,17,25,16, 4, 1], ren2: [0,56,40,46,38,17, 3], topPairs: ["1-2(11.9%)", "1-3(10.0%)"], note: "3・4コース先頭の中膨らみ隊形（10万R実測: 1C37%・3C25%・4C16%）" },
        outer_slope: { label: "🌊 外先行の斜め（6→1遅れ）",  win1: [0,47,11,17,12,10, 3], ren2: [0,66,34,37,28,24,12], topPairs: ["1-2(14.9%)", "1-3(13.4%)"], note: "外から内へ遅れる外先行斜め隊形（10万R実測: 1C47%・3C17%・5C10%）" },
        outer3_lead: { label: "🔥 外3先行（4〜6C先行）",     win1: [0,22, 6, 6,41,19, 6], ren2: [0,38,20,18,61,44,20], topPairs: ["4-5(16.6%)", "5-4(8.3%)"],  note: "外3艇が内3艇より0.05秒以上先行（10万R実測: 4C41%・5C19%・4-5最多）" },
        lead_1:      { label: "🚀 1C単独先行（0.05秒前）",   win1: [0,77, 8, 7, 4, 3, 1], ren2: [0,91,38,33,20,14, 4], topPairs: ["1-2(27.1%)", "1-3(24.3%)"], note: "1コース単独先行（10万R実測: 1C逃げ77%・連対91%）" },
        lead_2:      { label: "🔥 2C単独先行（0.05秒前）",   win1: [0,30,46,13, 7, 3, 1], ren2: [0,51,71,33,22,17, 6], topPairs: ["2-1(14.3%)", "1-2(14.1%)"], note: "2コース単独先行（10万R実測: 2C1着46%・直まくり28.8%）" },
        lead_3:      { label: "⚡ 3C単独先行（0.05秒前）",   win1: [0,33, 9,42,11, 4, 1], ren2: [0,51,26,64,33,17, 9], topPairs: ["3-4(12.4%)", "1-3(12.2%)"], note: "3コース単独先行（10万R実測: 3C1着42%・連対64%・3-4最多）" },
        lead_4:      { label: "🔥 4C単独先行（0.05秒前）",   win1: [0,24, 7, 7,51, 8, 3], ren2: [0,44,24,21,69,30,12], topPairs: ["4-5(16.1%)", "4-1(13.1%)"], note: "4カド単独先行（10万R実測: 4C1着51%・4-5が16.1%）" },
        lead_5:      { label: "⚡ 5C単独先行（0.05秒前）",   win1: [0,34, 9,11, 7,36, 3], ren2: [0,56,31,28,22,51,13], topPairs: ["5-1(12.2%)", "1-2(9.9%)"],  note: "5コース単独先行（10万R実測: 5C1着36%・5-1最多）" },
        lead_6:      { label: "🌊 6C単独先行（0.05秒前）",   win1: [0,47,10,11, 8, 4,20], ren2: [0,68,34,31,20,15,32], topPairs: ["1-2(15.8%)", "1-3(13.1%)"], note: "6コース単独先行（10万R実測: 6C1着20%・連対32%）" },
        doka_1:      { label: "⚠️ 1C単独凹み（0.05秒遅）",   win1: [0,16,34,25,15, 8, 2], ren2: [0,28,55,48,35,23,11], topPairs: ["2-3(12.7%)", "3-2(9.0%)"],  note: "1コース単独凹み（10万R実測: 1C16%まで急落・直まくり26%・2-3最多）" },
        doka_2:      { label: "💥 2C単独凹み（0.05秒遅）",   win1: [0,52, 3,21,15, 8, 1], ren2: [0,71,13,47,34,24,11], topPairs: ["1-3(19.3%)", "1-4(12.0%)"], note: "2コース単独凹み（10万R実測: 1C52%残しつつ3C21%・1-3が19.3%）" },
        doka_3:      { label: "💥 3C単独凹み（0.05秒遅）",   win1: [0,53,13, 2,20,10, 2], ren2: [0,72,38,10,41,28,12], topPairs: ["1-2(18.8%)", "1-4(14.7%)"], note: "3コース単独凹み（10万R実測: 4C1着20%・1-4が14.7%）" },
        doka_4:      { label: "📉 4C単独凹み（0.05秒遅）",   win1: [0,58,15,13, 2,10, 2], ren2: [0,77,42,35, 6,27,13], topPairs: ["1-2(22.1%)", "1-3(17.2%)"], note: "4コース単独凹み（10万R実測: 1C58%・5C1着10%へ浮上）" },
        doka_5:      { label: "📉 5C単独凹み（0.05秒遅）",   win1: [0,61,14,11, 9, 2, 3], ren2: [0,78,42,35,27, 5,13], topPairs: ["1-2(21.4%)", "1-3(19.4%)"], note: "5コース単独凹み（10万R実測: 1C61%・6C連対13%）" },
        doka_6:      { label: "📉 6C単独凹み（0.05秒遅）",   win1: [0,60,15,12, 9, 3, 1], ren2: [0,78,41,35,27,17, 2], topPairs: ["1-2(21.0%)", "1-3(17.5%)"], note: "6コース単独凹み（10万R実測: 1C60%・標準イン優位）" },
        balanced:    { label: "⚖️ 標準スリット",              win1: [0,56,13,12,10, 6, 3], ren2: [0,74,41,34,24,17,10], topPairs: ["1-2(22.1%)", "1-3(17.5%)"], note: "標準スリット（選手実力・機力・水面傾向を重視）" }
      };

      function classifyC2GapEmpirical(st1, st2) {
        const diff = Number((st2 - st1).toFixed(3)); // 負なら2Cが前、正なら2Cが後ろ
        if (diff <= -0.05) return { bucket: "c2_far_ahead", empInPct: 24, desc: "2Cが0.05秒以上前（逃げ24%・直まくり20.7%）" };
        if (diff <= -0.02) return { bucket: "c2_ahead",     empInPct: 47, desc: "2Cが0.02〜0.04秒前（逃げ47%・差し17%）" };
        if (diff < 0.02)   return { bucket: "c2_even",      empInPct: 56, desc: "1-2ほぼ同体（逃げ56%）" };
        if (diff < 0.05)   return { bucket: "c2_behind",    empInPct: 61, desc: "2Cが0.02〜0.04秒後ろ（逃げ61%・差し10%）" };
        return                    { bucket: "c2_far_behind",empInPct: 61, desc: "2Cが0.05秒以上後ろ（逃げ61%・差し6.5%・捲差15%）" };
      }


      // =========================================================================
      // PHASE 3 MODULAR ENGINE (7 separated namespaces)
      //   1. StEngine          (stEngine.js)      : ST mean & std distribution
      //   2. AttackEngine      (attackEngine.js)  : AttackIndex, DefenseIndex, DochuIndex
      //   3. LearningEngineV3  (learningEngine.js): Bayesian-shrunk 3-layer learning bias
      //   4. RaceAnalyzerV3    (raceAnalyzer.js)  : 103,857R Empirical Prior via ST sampling
      //   5. SimulationV3      (simulation.js)    : Bayesian Logit + Multi-Scenario + 120-combo + Dochu 2nd stage
      //   6. OddsEngineV3      (oddsEngine.js)    : Market prob, EV, Edge across 120 combos
      //   7. BetEngineV3       (betEngine.js)     : Optimal ticket selection + Ken (見) judgment
      // =========================================================================


      function getUserMarks() {
        const marks = {};
        const honmei = [], taikou = [], tana = [], renka = [];
        const elim = new Set();
        const absent = new Set();
        for (let b = 1; b <= 6; b++) {
          const v = document.getElementById(`userMark_${b}`)?.value || "";
          marks[b] = v;
          if (v === "honmei") honmei.push(b);
          else if (v === "taikou") taikou.push(b);
          else if (v === "tana") tana.push(b);
          else if (v === "renka") renka.push(b);
          else if (v === "elim") elim.add(b);
          else if (v === "absent") { absent.add(b); elim.add(b); }
        }
        const mode = document.getElementById("userMarkModeSelect")?.value || "mark_center";
        const hasAny = honmei.length + taikou.length + tana.length + renka.length + elim.size > 0;
        return { marks, honmei, taikou, tana, renka, elim, absent, mode, hasAny };
      }

      function getEliminatedBoats() {
        return getUserMarks().elim;
      }

      function onUserMarkChange() {
        for (let b = 1; b <= 6; b++) {
          if (boatsData[b]) boatsData[b].isAbsent = (document.getElementById(`userMark_${b}`)?.value === "absent");
        }
        renderBoatCards();
        runSimulation();
      }

      function resetUserMarks() {
        for (let b = 1; b <= 6; b++) {
          const el = document.getElementById(`userMark_${b}`);
          if (el) el.value = "";
        }
        const mEl = document.getElementById("userMarkModeSelect");
        if (mEl) mEl.value = "mark_center";
        for (let b = 1; b <= 6; b++) { if (boatsData[b]) boatsData[b].isAbsent = false; }
        renderBoatCards();
        runSimulation();
      }
      function resetEliminatedBoats() { resetUserMarks(); }

      const StEngine = {
        estimateDistribution(obj, courseNo, kadoCourse, ctx) {
          const b = obj.b;
          const baseMean = Number.isFinite(obj.expectedSt) ? obj.expectedSt : (Number.isFinite(b.seriesSt) ? b.seriesSt : (Number.isFinite(b.avgSt) ? b.avgSt : 0.15));
          // ST標準偏差（今節STの標準偏差があれば最優先、なければF持ち・風・コースで推定）
          let std = Number.isFinite(b.seriesStStd) && b.seriesStStd > 0.005
            ? Math.min(0.065, Math.max(0.016, b.seriesStStd * 0.85 + 0.010))
            : 0.030;
          if ((b.fCount || 0) >= 1) std += 0.008 * Math.min(2, b.fCount);
          if ((ctx.windSpeed || 0) >= 5) std += 0.007;
          if (courseNo === 1 && ctx.deepIn === "deep") std += 0.009;
          if (courseNo === kadoCourse) std += 0.004;
          if (ctx.stabilizer) std += 0.005;
          if (Number.isFinite(b.exSt)) {
            const gap = Math.abs(b.exSt - baseMean);
            if (gap >= 0.07) std += 0.006;
          }
          std = Math.round(Math.min(0.072, Math.max(0.015, std)) * 1000) / 1000;
          return {
            mean: Math.round(Math.min(0.29, Math.max(0.06, baseMean + (ctx.stabilizer ? 0.006 : 0))) * 1000) / 1000,
            std
          };
        }
      };

      const AttackEngine = {
        // 攻め指数（0〜100）：選手勝率とは独立し、ST優位・展示順位・伸び足・コース/カド・攻め決まり手率で算出
        computeAttackIndex(obj, courseEval, kadoCourse, ctx) {
          const b = obj.b;
          const c = obj.courseNo;
          const innerObj = courseEval[Math.max(1, c - 1)] || courseEval[1];
          const c1Obj = courseEval[1];
          const stAdvVsInner = ((innerObj?.expectedSt ?? 0.15) - (obj.expectedSt ?? 0.15)) * 100; // +なら先行
          const stAdvVs1 = ((c1Obj?.expectedSt ?? 0.15) - (obj.expectedSt ?? 0.15)) * 100;

          let score = 46;
          // 1. ST優位（内艇・1Cとの比較）
          score += Math.max(-22, Math.min(24, stAdvVsInner * 3.1 + stAdvVs1 * 1.4));
          // 2. 展示順位＆伸び足（スリット気配・チルト）
          const exRank = Number(b.exTimeRank || 3);
          score += (3.5 - exRank) * 4.5;
          if (b.visSlit === "good") score += 9;
          else if (b.visSlit === "bad") score -= 8;
          if ((b.tilt || -0.5) >= 0.5) score += 7;
          else if ((b.tilt || -0.5) >= 0.0) score += 3;
          // 3. コース＆カド位置の攻め構造
          if (c === kadoCourse) score += (c === 2 ? 11 : 8);
          else if (c === 3) score += 5;
          else if (c === 2) score += 2;
          else if (c === 1) score += 3;
          else if (c === 6) score -= 9;
          // 4. コース別攻め決まり手率（まくり・まくり差し・差し）
          const atkRate = c === 1
            ? (obj.effMakuriRate || 55) * 0.25
            : ((obj.effMakuriRate || 8) * 0.95 + (obj.effMsRate || 8) * 0.85 + (obj.effSashiRate || 10) * 0.55);
          score += Math.max(-10, Math.min(20, (atkRate - 18) * 0.55));
          // 5. 向かい風はダッシュ攻め有利
          if (ctx.windDir === "head" && ctx.windSpeed >= 4 && c >= 3) score += 5;
          if (ctx.windDir === "tail" && ctx.windSpeed >= 4 && c >= 4) score -= 4;
          if (ctx.stabilizer) {
            // 安定板使用時は伸び足・チルト差が縮小し、外からの一撃まくりが決まりにくくなる
            if (c >= 3) score -= 7;
            if ((b.tilt || -0.5) >= 0.5) score -= 4;
          }

          return Math.round(Math.max(10, Math.min(99, score)));
        },

        // イン防衛指数（0〜100）：1Cの逃げ防衛力（2C壁機能＋1CのST・出足・深イン）
        computeDefenseIndex(courseEval, ctx) {
          const c1 = courseEval[1];
          const c2 = courseEval[2];
          if (!c1) return 55;
          let score = 58;
          score += ((0.15 - (c1.expectedSt ?? 0.15)) * 100) * 2.8;
          if (c2) {
            const wallGap = ((c1.expectedSt ?? 0.15) - (c2.expectedSt ?? 0.15)) * 100; // 2Cが凹みすぎると壁崩壊
            if (wallGap < -4.5) score -= 11; // 2C凹み
            else if (wallGap > 4.5) score -= 13; // 2C直まくり危険
            else score += 6; // 理想的な壁
            score += ((c2.b.nigashi || 50) - 50) * 0.35;
          }
          if (c1.b.visTurn === "good") score += 7;
          else if (c1.b.visTurn === "bad") score -= 8;
          if (ctx.deepIn === "deep") score -= 15;
          else if (ctx.deepIn === "semi") score -= 6;
          if (ctx.windDir === "head" && ctx.windSpeed >= 5) score -= 6;
          if (ctx.windDir === "tail" && ctx.windSpeed >= 4) score += 5;
          if (ctx.kadoCourse === 2) score -= 8; // 2角(1対5)は2Cがスロー壁にならずイン防衛難化
          if (ctx.stabilizer) score += 6;      // 安定板は伸び差縮小でイン先マイ有利
          return Math.round(Math.max(12, Math.min(98, score)));
        },

        // 道中力指数（0〜100）：2M以降の差し返し・抜き・逆転耐性（回り足・体重・3連対力・選手地力）
        computeDochuIndex(obj, ctx) {
          const b = obj.b;
          let score = 50;
          // 1. 回り足・ターン気配・オリ展順位
          if (b.visTurn === "good") score += 12;
          else if (b.visTurn === "bad") score -= 11;
          const oriRank = Number(b.oriTimeRank || 0);
          if (oriRank === 1) score += 7;
          else if (oriRank === 2) score += 4;
          else if (oriRank >= 5) score -= 4;
          // 2. モーター2連率（出足・回り足ベース）
          score += Math.max(-10, Math.min(12, ((b.motorBi || 35) - 35) * 0.42));
          // 3. 体重（軽いほど道中の加速・立ち上がり有利）
          const wt = Number(b.weight || 52.0);
          score += Math.max(-7, Math.min(8, (52.5 - wt) * 1.4));
          // 4. 3連対率・展開待ち耐性・勝率（差し返し・捌き力）
          score += Math.max(-12, Math.min(14, ((b.triRate || 50) - 50) * 0.36));
          score += Math.max(-9, Math.min(11, ((obj.effWinRate || 5.8) - 5.8) * 4.5));
          score += Math.max(-4, Math.min(7, ((obj.effWaitRate || 25) - 25) * 0.22));
          return Math.round(Math.max(15, Math.min(98, score)));
        }
      };

      const LearningEngineV3 = {
        // ベイズ縮小（サンプル数 n / (n + k) で過学習を防止）
        getShrunkBias(venueName, seriesKey) {
          const empty = { inAdj: 0, makuriAdj: 0, sashiAdj: 0, msAdj: 0, dochuAdj: 0, totalSamples: 0, note: "学習データなし（実測Prior基準）", missReasonCounts: {} };
          let lp = null;
          try {
            const raw = safeGetStorage("BOATRACE_LEARNED_PARAMS");
            if (raw) lp = JSON.parse(raw);
          } catch (e) {}
          if (!lp || !lp.sampleCount) return empty;

          const shrink = (val, n, k) => (Number(val || 0) * (n / (n + k)));
          const gN = Number(lp.sampleCount || 0);
          const vObj = lp.venueBiases?.[venueName];
          const vN = Number(vObj?.count || 0);
          const sObj = seriesKey ? lp.seriesBiases?.[seriesKey] : null;
          const sN = Number(sObj?.count || 0);

          const blend = (key) => {
            const gVal = shrink(lp.bias?.[key] ?? 0, gN, 25) * 0.25;
            const vVal = vObj ? shrink(vObj[key] ?? 0, vN, 15) * 0.40 : 0;
            const sVal = sObj ? shrink(sObj[key] ?? 0, sN, 8) * 0.35 : 0;
            return Math.max(-0.45, Math.min(0.45, (gVal + vVal + sVal) * 0.045));
          };

          return {
            inAdj: blend("inModAdj"),
            makuriAdj: blend("makuriModAdj"),
            sashiAdj: blend("sashiModAdj"),
            msAdj: blend("makurisashiModAdj"),
            dochuAdj: Math.max(-0.25, Math.min(0.25, shrink((lp.dochuRate || 0) - 18, gN, 20) * 0.008)),
            totalSamples: gN,
            missReasonCounts: lp.missReasonCounts || {},
            note: `ベイズ縮小適用（全体${gN}R / 場${vN}R / 節${sN}R）`
          };
        }
      };

      const RaceAnalyzerV3 = {
        // 決定論的サンプリング（毎回ブレない準モンテカルロ）で103,857R実測Priorを期待値統合
        classifySampleSts(sts) {
          const vals = [sts[1], sts[2], sts[3], sts[4], sts[5], sts[6]];
          const minSt = Math.min(...vals);
          const maxSt = Math.max(...vals);
          const spread = maxSt - minSt;
          if (spread <= 0.05) return "flat";

          // 1艇単独先行 / 1艇凹み
          for (let c = 1; c <= 6; c++) {
            const others = vals.filter((_, idx) => idx + 1 !== c);
            const otherMin = Math.min(...others);
            const otherMax = Math.max(...others);
            if (otherMin - sts[c] >= 0.05) return `lead_${c}`;
            if (sts[c] - otherMax >= 0.05) return `doka_${c}`;
          }

          const inMax = Math.max(sts[1], sts[2], sts[3]);
          const inMin = Math.min(sts[1], sts[2], sts[3]);
          const outMax = Math.max(sts[4], sts[5], sts[6]);
          const outMin = Math.min(sts[4], sts[5], sts[6]);
          if (outMin - inMax >= 0.04) return "inner3_lead";
          if (inMin - outMax >= 0.04) return "outer3_lead";

          const midAvg = (sts[3] + sts[4]) / 2;
          const edgeAvg = (sts[1] + sts[2] + sts[5] + sts[6]) / 4;
          if (edgeAvg - midAvg >= 0.03) return "mid_bulge";
          if (midAvg - edgeAvg >= 0.03) return "mid_concave";

          const slope = (sts[6] + sts[5] - sts[1] - sts[2]) / 2;
          if (slope >= 0.035) return "inner_slope";
          if (slope <= -0.035) return "outer_slope";
          return "flat";
        },

        computeEmpiricalPrior(courseEval, manualMode = "auto") {
          // 手動指定がある場合は該当実測テーブルを100% Priorとして使用
          if (manualMode !== "auto" && SLIT_EMPIRICAL_100K[manualMode]) {
            const emp = SLIT_EMPIRICAL_100K[manualMode];
            const st1 = courseEval[1]?.expectedSt ?? 0.15;
            const st2 = courseEval[2]?.expectedSt ?? 0.15;
            const c2Gap = classifyC2GapEmpirical(st1, st2);
            return {
              priorWin1: [0, ...emp.win1.slice(1)],
              priorRen2: [0, ...emp.ren2.slice(1)],
              c2Gap,
              topFormations: [{ key: manualMode, name: emp.name, prob: 100 }],
              dominantKey: manualMode,
              isManual: true
            };
          }

          // 決定論的LGC乱数（同じ入力なら完全再現）
          let seed = 103857;
          const randNorm = () => {
            seed = (seed * 1664525 + 1013904223) >>> 0;
            const u1 = Math.max(1e-6, seed / 4294967296);
            seed = (seed * 1664525 + 1013904223) >>> 0;
            const u2 = seed / 4294967296;
            return Math.sqrt(-2 * Math.log(u1)) * Math.cos(2 * Math.PI * u2);
          };

          const N = 60;
          const winAcc = [0, 0, 0, 0, 0, 0, 0];
          const renAcc = [0, 0, 0, 0, 0, 0, 0];
          const formCounts = {};

          for (let i = 0; i < N; i++) {
            const sts = {};
            for (let c = 1; c <= 6; c++) {
              const dist = courseEval[c]?.stDist || { mean: courseEval[c]?.expectedSt ?? 0.15, std: 0.03 };
              sts[c] = Math.max(0.04, Math.min(0.32, dist.mean + randNorm() * dist.std));
            }
            const fKey = this.classifySampleSts(sts);
            formCounts[fKey] = (formCounts[fKey] || 0) + 1;
            const emp = SLIT_EMPIRICAL_100K[fKey] || SLIT_EMPIRICAL_100K.flat;
            for (let c = 1; c <= 6; c++) {
              winAcc[c] += emp.win1[c];
              renAcc[c] += emp.ren2[c];
            }
          }

          const priorWin1 = [0];
          const priorRen2 = [0];
          for (let c = 1; c <= 6; c++) {
            priorWin1.push(Math.round((winAcc[c] / N) * 10) / 10);
            priorRen2.push(Math.round((renAcc[c] / N) * 10) / 10);
          }

          const topFormations = Object.entries(formCounts)
            .map(([key, cnt]) => ({ key, name: SLIT_EMPIRICAL_100K[key]?.name || key, prob: Math.round((cnt / N) * 100) }))
            .sort((a, b) => b.prob - a.prob)
            .slice(0, 3);

          const st1 = courseEval[1]?.expectedSt ?? 0.15;
          const st2 = courseEval[2]?.expectedSt ?? 0.15;
          const c2Gap = classifyC2GapEmpirical(st1, st2);

          return {
            priorWin1,
            priorRen2,
            c2Gap,
            topFormations,
            dominantKey: topFormations[0]?.key || "flat",
            isManual: false
          };
        }
      };

      const SimulationV3 = {
        runBayesianEngine(courseEval, venue, kadoCourse, ctx, slitFormation, m1Scenario) {
          // 1. 各艇のST分布・AttackIndex・DefenseIndex・DochuIndexを算出
          const absentSet = ctx.userMarks?.absent || new Set();
          let effC = 0;
          for (let c = 1; c <= 6; c++) {
            const obj = courseEval[c];
            if (!obj) continue;
            obj.isAbsent = absentSet.has(obj.boatId);
            if (!obj.isAbsent) {
              effC += 1;
              obj.effectiveCourse = effC; // 欠場による枠詰め後の実質コース
            } else {
              obj.effectiveCourse = 0;
              obj.roleText = "🚫欠場";
            }
            obj.stDist = StEngine.estimateDistribution(obj, obj.isAbsent ? c : obj.effectiveCourse, kadoCourse, ctx);
          }
          const defenseIndex = AttackEngine.computeDefenseIndex(courseEval, ctx);
          for (let c = 1; c <= 6; c++) {
            const obj = courseEval[c];
            if (!obj) continue;
            obj.attackIndex = AttackEngine.computeAttackIndex(obj, courseEval, kadoCourse, ctx);
            obj.defenseIndex = c === 1 ? defenseIndex : 0;
            obj.dochuIndex = AttackEngine.computeDochuIndex(obj, ctx);
          }

          // 2. 103,857R実測Priorを取得（ST分布の期待値統合）
          const manualSlitMode = document.getElementById("manualSlitFormation")?.value || "auto";
          const empiricalPrior = RaceAnalyzerV3.computeEmpiricalPrior(courseEval, manualSlitMode);

          // 3. ベイズ縮小済みの学習バイアスを取得
          const learnedBias = LearningEngineV3.getShrunkBias(venue?.name || "", ctx.seriesKey || "");

          // 4. 実測Prior起点のベイズ・ロジット更新（二重計上ゼロ）
          const avgWinRate = Object.values(courseEval).reduce((s, x) => s + (x.effWinRate || 5.8), 0) / 6;
          const logits = {};
          const logitFn = (p) => {
            const clipped = Math.max(0.015, Math.min(0.92, p / 100));
            return Math.log(clipped / (1 - clipped));
          };

          for (let c = 1; c <= 6; c++) {
            const obj = courseEval[c];
            if (obj.isAbsent) {
              logits[c] = -99;
              continue;
            }
            const effCourseIdx = obj.effectiveCourse || c;
            let lg = logitFn(empiricalPrior.priorWin1[effCourseIdx] || 8);

            // (a) 攻め指数 vs 防衛指数（ST・展示・伸び・攻め決まり手の直交更新）
            if (c === 1) {
              lg += ((defenseIndex - 58) / 36) + learnedBias.inAdj;
              if (venue?.inMod) lg += (venue.inMod - 0) * 0.015;
              if (ctx.stabilizer) lg += 0.22;
              if (kadoCourse === 2) lg -= 0.18;
            } else {
              lg += ((obj.attackIndex - 50) / 34) - ((defenseIndex - 58) / 72);
              if (c === 2) lg += learnedBias.sashiAdj * 0.7;
              if (c === 3 || c === 4) lg += (learnedBias.makuriAdj + learnedBias.msAdj) * 0.5;
            }

            // (b) 純粋な選手地力（勝率差・G1対応）
            const skillZ = (obj.effWinRate - avgWinRate) / 1.15;
            lg += skillZ * 0.42;

            // (c) 手動1Mシナリオ指定がある場合のみ追加反映
            if (m1Scenario && m1Scenario.mode && m1Scenario.mode !== "auto") {
              if (m1Scenario.mode === "nige_solid" && c === 1) lg += 0.65;
              if (m1Scenario.mode === "c1_wide_sashi" && (c === 2 || c === 3)) lg += 0.55;
              if (m1Scenario.mode === "c4_kado_makuri" && c === kadoCourse) lg += 0.85;
              if (m1Scenario.mode === "c4_makuri_c2_ride" && (c === kadoCourse || c === 2)) lg += 0.60;
              if (m1Scenario.mode === "makuri_short" && (c === 1 || c === 2)) lg += 0.45;
              if (m1Scenario.mode === "c3_makurisashi" && c === 3) lg += 0.75;
            }

            // (d) ユーザー予想印（◎○▲△）のロジット反映
            const uMark = (ctx.userMarks?.marks || {})[obj.boatId] || "";
            if (uMark === "honmei") lg += (ctx.userMarks?.mode === "honmei_1st" ? 1.55 : 1.05);
            else if (uMark === "taikou") lg += 0.50;
            else if (uMark === "tana") lg += 0.38;
            else if (uMark === "renka") lg -= 0.12;
            else if (uMark === "elim") lg -= 2.20;

            logits[c] = lg;
          }

          // Softmax -> 1M時点の各艇1着確率
          const maxLg = Math.max(...Object.values(logits));
          const expLg = {};
          let sumExp = 0;
          for (let c = 1; c <= 6; c++) {
            expLg[c] = Math.exp(logits[c] - maxLg);
            sumExp += expLg[c];
          }
          const p1_m1 = {};
          let sumExpActive = 0;
          for (let c = 1; c <= 6; c++) {
            if (courseEval[c]?.isAbsent) expLg[c] = 0;
            sumExpActive += expLg[c];
          }
          for (let c = 1; c <= 6; c++) p1_m1[c] = courseEval[c]?.isAbsent ? 0 : (expLg[c] / (sumExpActive || 1));

          // 5. 展開候補ランキング（複数展開を確率分布で出力）
          const c2Gap = empiricalPrior.c2Gap || {};
          const pNigeRaw = p1_m1[1] * 0.96;
          const pKadoMakuriRaw = (p1_m1[kadoCourse] || 0.08) * (courseEval[kadoCourse]?.attackIndex >= 56 ? 0.82 : 0.55) + (kadoCourse !== 3 ? (p1_m1[3] || 0.08) * 0.35 : 0);
          const pSashi2Raw = (p1_m1[2] || 0.10) * (c2Gap.bucket === "c2_far_ahead" ? 0.50 : 0.78);
          const pTsukemaiRaw = (p1_m1[2] || 0.10) * (c2Gap.bucket === "c2_far_ahead" ? 0.48 : 0.18) + (p1_m1[3] || 0.08) * 0.20;
          const pMsRaw = (p1_m1[3] || 0.08) * 0.45 + (p1_m1[4] || 0.08) * 0.30 + (p1_m1[5] || 0.05) * 0.55;
          const pOtherRaw = Math.max(0.02, (p1_m1[5] || 0.04) * 0.45 + (p1_m1[6] || 0.02) * 0.85 + p1_m1[1] * 0.04);

          const rawScenarios = [
            { id: "nige", label: "🛡️ イン逃げ", winnerCourses: [1], raw: pNigeRaw, color: "bg-sky-500", textCls: "text-sky-300", desc: `1C(${courseEval[1].boatId}号艇)が先マイ押し切り` },
            { id: "makuri", label: `🔥 ${kadoCourse}カド/センターまくり`, winnerCourses: [kadoCourse, 3], raw: pKadoMakuriRaw, color: "bg-rose-500", textCls: "text-rose-300", desc: `${kadoCourse}C(${courseEval[kadoCourse]?.boatId}号艇)らのスリット一撃` },
            { id: "sashi_2", label: "📐 2コース差し", winnerCourses: [2], raw: pSashi2Raw, color: "bg-emerald-500", textCls: "text-emerald-300", desc: `2C(${courseEval[2].boatId}号艇)が懐を的確に差す` },
            { id: "makurisashi", label: "⚡ センター/外まくり差し", winnerCourses: [3, 4, 5], raw: pMsRaw, color: "bg-amber-500", textCls: "text-amber-300", desc: `3〜5Cが1Mの懐を割って突き抜ける` },
            { id: "tsukemai", label: "🌊 2C直まくり・ツケマイ", winnerCourses: [2, 3], raw: pTsukemaiRaw, color: "bg-fuchsia-500", textCls: "text-fuchsia-300", desc: `2C/3Cが握って外から被せる強襲` },
            { id: "other", label: "🎯 展開突き・道中逆転", winnerCourses: [5, 6, 1], raw: pOtherRaw, color: "bg-slate-500", textCls: "text-slate-300", desc: `1Mもつれからの外枠展開待ち・2M以降逆転` }
          ];
          const sumSc = rawScenarios.reduce((s, x) => s + x.raw, 0) || 1;
          const scenarioRanking = rawScenarios
            .map(s => ({ ...s, prob: Math.round((s.raw / sumSc) * 1000) / 10 }))
            .sort((a, b) => b.prob - a.prob);
          // 合計100%に丸め誤差調整
          const diffSc = Math.round((100 - scenarioRanking.reduce((s, x) => s + x.prob, 0)) * 10) / 10;
          if (scenarioRanking.length > 0) scenarioRanking[0].prob = Math.round((scenarioRanking[0].prob + diffSc) * 10) / 10;

          // 6. 120通り混合分布（展開条件付き1M遷移 ＋ 第2段階：道中力指数レイヤー）
          const trifectaProbs = {};
          const getFollowWeight = (scId, winC, candC, rankPos) => {
            const obj = courseEval[candC];
            // 実測連対率Prior＋道中力指数（2着・3着は道中力の寄与を明確に分離）
            let w = Math.max(4, empiricalPrior.priorRen2[candC] || 20);
            const lapScale = ctx.shortenedLaps ? 0.55 : 1.0;
            const dochuBoost = 1 + ((obj.dochuIndex - 50) / 110) * (rankPos === 2 ? 0.85 : 1.05) * lapScale + learnedBias.dochuAdj;
            w *= Math.max(0.55, dochuBoost);

            // 展開別スジ連動
            if (scId === "nige") {
              if (candC === 2) w *= 1.38;
              if (candC === 3) w *= 1.22;
              if (candC === 4) w *= 1.05;
            } else if (scId === "makuri") {
              if (candC === winC + 1) w *= 1.85; // マーク差し連動
              if (candC === winC + 2) w *= 1.35;
              if (candC < winC) w *= 0.62;       // 潰される内枠
            } else if (scId === "sashi_2") {
              if (candC === 1) w *= 1.65;        // 差された1Cが残る
              if (candC === 3) w *= 1.18;
            } else if (scId === "makurisashi") {
              if (candC === 1) w *= 1.55;
              if (candC === winC - 1) w *= 1.15;
              if (candC === winC + 1) w *= 1.20;
            } else if (scId === "tsukemai") {
              if (candC === 1) w *= 0.90;
              if (candC === 2 || candC === 3) w *= 1.40;
              if (candC === 4) w *= 1.25;
            } else {
              if (candC === 1 || candC === 5 || candC === 6) w *= 1.22;
            }
            const uMarkF = (ctx.userMarks?.marks || {})[obj.boatId] || "";
            if (uMarkF === "honmei") w *= 1.45;
            else if (uMarkF === "taikou") w *= 1.38;
            else if (uMarkF === "tana") w *= 1.22;
            else if (uMarkF === "renka") w *= 1.28;
            else if (uMarkF === "elim") w *= 0.15;
            return Math.max(1.0, w);
          };

          // 展開ごとの120通り条件付き確率を合成
          scenarioRanking.forEach(sc => {
            const scWeight = sc.prob / 100;
            const winWeights = {};
            let sumW1 = 0;
            for (let c = 1; c <= 6; c++) {
              const inSet = sc.winnerCourses.includes(c);
              const w1 = p1_m1[c] * (inSet ? 3.2 : 0.15);
              winWeights[c] = w1;
              sumW1 += w1;
            }
            for (let c1 = 1; c1 <= 6; c1++) {
              const p1 = (winWeights[c1] / (sumW1 || 1)) * scWeight;
              if (p1 <= 0) continue;
              const b1 = courseEval[c1].boatId;
              const w2Map = {};
              let sumW2 = 0;
              for (let c2 = 1; c2 <= 6; c2++) {
                if (c2 === c1) continue;
                w2Map[c2] = getFollowWeight(sc.id, c1, c2, 2);
                sumW2 += w2Map[c2];
              }
              for (let c2 = 1; c2 <= 6; c2++) {
                if (c2 === c1) continue;
                const p2 = p1 * (w2Map[c2] / (sumW2 || 1));
                const b2 = courseEval[c2].boatId;
                const w3Map = {};
                let sumW3 = 0;
                for (let c3 = 1; c3 <= 6; c3++) {
                  if (c3 === c1 || c3 === c2) continue;
                  w3Map[c3] = getFollowWeight(sc.id, c1, c3, 3);
                  sumW3 += w3Map[c3];
                }
                for (let c3 = 1; c3 <= 6; c3++) {
                  if (c3 === c1 || c3 === c2) continue;
                  const p3 = p2 * (w3Map[c3] / (sumW3 || 1));
                  const b3 = courseEval[c3].boatId;
                  const key = `${b1}-${b2}-${b3}`;
                  trifectaProbs[key] = (trifectaProbs[key] || 0) + p3;
                }
              }
            }
          });

          // 第2段階：2M以降の道中逆転レイヤー（1着と2着の道中力差が大きい場合、僅かに逆転確率を遷移）
          const adjustedTri = { ...trifectaProbs };
          const boatToCourse = {};
          for (let c = 1; c <= 6; c++) boatToCourse[courseEval[c].boatId] = c;
          Object.keys(trifectaProbs).forEach(key => {
            const [b1, b2, b3] = key.split("-").map(Number);
            const o1 = courseEval[boatToCourse[b1]];
            const o2 = courseEval[boatToCourse[b2]];
            if (!o1 || !o2) return;
            const dochuDiff = (o2.dochuIndex - o1.dochuIndex);
            if (dochuDiff >= 10) {
              const swapRate = Math.min(0.14, (dochuDiff - 8) * 0.0045) * (ctx.shortenedLaps ? 0.35 : 1.0);
              const shift = trifectaProbs[key] * swapRate;
              const revKey = `${b2}-${b1}-${b3}`;
              adjustedTri[key] = Math.max(0, (adjustedTri[key] || 0) - shift);
              adjustedTri[revKey] = (adjustedTri[revKey] || 0) + shift;
            }
          });

          // ユーザー印モード反映（◎アタマ固定 / ◎1・2着軸流し / 印中心）
          const um = ctx.userMarks;
          if (um && um.hasAny) {
            const honmeiSet = new Set(um.honmei);
            const partnerSet = new Set([...um.taikou, ...um.tana, ...um.renka]);
            const elimSetU = um.elim.size <= 3 ? um.elim : new Set();
            Object.keys(adjustedTri).forEach(key => {
              const [b1, b2, b3] = key.split("-").map(Number);
              if (elimSetU.size > 0 && (elimSetU.has(b1) || elimSetU.has(b2) || elimSetU.has(b3))) {
                adjustedTri[key] = 0;
                return;
              }
              if (honmeiSet.size > 0) {
                if (um.mode === "honmei_1st" && !honmeiSet.has(b1)) {
                  adjustedTri[key] = 0;
                  return;
                }
                if (um.mode === "honmei_12" && !honmeiSet.has(b1) && !honmeiSet.has(b2)) {
                  adjustedTri[key] = 0;
                  return;
                }
                if (um.mode === "mark_center") {
                  if (honmeiSet.has(b1)) adjustedTri[key] *= 1.65;
                  else if (honmeiSet.has(b2)) adjustedTri[key] *= 1.30;
                  else if (honmeiSet.has(b3)) adjustedTri[key] *= 1.08;
                  else adjustedTri[key] *= 0.55;
                }
              }
              if (partnerSet.size > 0) {
                const pHits = (partnerSet.has(b1) ? 1 : 0) + (partnerSet.has(b2) ? 1 : 0) + (partnerSet.has(b3) ? 1 : 0);
                if (pHits >= 2) adjustedTri[key] *= 1.40;
                else if (pHits === 1) adjustedTri[key] *= 1.18;
              }
            });
          }

          // 正規化（合計1.0）＆各艇の1着率・3連対率を厳密に周辺化
          const sumTri = Object.values(adjustedTri).reduce((s, v) => s + v, 0) || 1;
          const winByBoat = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0 };
          const triByBoat = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0 };
          const normTri = {};
          Object.entries(adjustedTri).forEach(([k, v]) => {
            const p = v / sumTri;
            normTri[k] = p;
            const [b1, b2, b3] = k.split("-").map(Number);
            winByBoat[b1] += p;
            triByBoat[b1] += p;
            triByBoat[b2] += p;
            triByBoat[b3] += p;
          });

          for (let c = 1; c <= 6; c++) {
            const obj = courseEval[c];
            if (obj.isAbsent) {
              obj.unifiedWinPct = 0;
              obj.unifiedTriPct = 0;
              obj.attackIndex = 0;
              obj.dochuIndex = 0;
              obj.firstScore = 0;
            } else {
              obj.unifiedWinPct = Math.round(winByBoat[obj.boatId] * 1000) / 10;
              obj.unifiedTriPct = Math.round(triByBoat[obj.boatId] * 1000) / 10;
              obj.firstScore = Math.round(60 + obj.unifiedWinPct * 1.45);
            }
          }

          // エントロピー（レースの混戦度）
          let entropy = 0;
          scenarioRanking.forEach(s => {
            const p = Math.max(0.001, s.prob / 100);
            entropy -= p * Math.log2(p);
          });

          return {
            empiricalPrior,
            learnedBias,
            defenseIndex,
            scenarioRanking,
            trifectaProbs: normTri,
            inEscapePct: Math.round(winByBoat[courseEval[1].boatId] * 100),
            nonInPct: Math.max(0, 100 - Math.round(winByBoat[courseEval[1].boatId] * 100)),
            entropy: Math.round(entropy * 100) / 100
          };
        }
      };

      const OddsEngineV3 = {
        evaluateAll120(trifectaProbs, liveOddsMap, inBoatId, elimSet = null) {
          const hasLiveOdds = liveOddsMap && Object.keys(liveOddsMap).length >= 10;
          const activeElim = (elimSet && elimSet.size > 0 && elimSet.size <= 3) ? elimSet : new Set();
          const filteredEntries = Object.entries(trifectaProbs).filter(([combo, p]) => {
            if (p <= 0) return false;
            if (activeElim.size === 0) return true;
            const [a, b, c] = combo.split("-").map(Number);
            return !activeElim.has(a) && !activeElim.has(b) && !activeElim.has(c);
          });
          const renormSum = filteredEntries.reduce((s, [, p]) => s + p, 0) || 1;
          return filteredEntries.map(([combo, rawProbDec]) => {
            const probDec = activeElim.size > 0 ? (rawProbDec / renormSum) : rawProbDec;
            const [l1, l2, l3] = combo.split("-").map(Number);
            const probPct = Math.round(probDec * 1000) / 10;
            const rawOdds = hasLiveOdds && liveOddsMap[combo] ? Number(liveOddsMap[combo]) : null;
            const odds = rawOdds || Math.max(2.5, Math.min(450, Math.round((0.74 / Math.max(0.002, probDec)) * 10) / 10));
            const marketProb = Math.round((0.75 / Math.max(1.1, odds)) * 1000) / 10;
            const ev = Math.round(probDec * odds * 100);
            const edge = Math.round((probPct - marketProb) * 10) / 10;
            return {
              combo, l1, l2, l3,
              pattern: l1 === inBoatId ? "A" : "B",
              prob: Math.max(0.1, probPct),
              probDec,
              odds,
              hasLiveOdds: !!rawOdds,
              marketProb,
              ev,
              edge
            };
          }).sort((a, b) => b.probDec - a.probDec);
        }
      };


      function buildOddsRangeBets(eval120, countPerRange = 6) {
        if (!Array.isArray(eval120) || eval120.length === 0) {
          return { hasLive: false, countPerRange, ranges: [] };
        }
        const nPick = Math.max(1, Number(countPerRange || 6));
        const hasLive = eval120.some(x => x.hasLiveOdds);
        const calcSynth = (list) => {
          const invSum = list.reduce((s, x) => s + (1 / Math.max(1.1, x.odds || 10)), 0);
          return invSum > 0 ? Math.round((1 / invSum) * 10) / 10 : 0;
        };
        const makeRange = (key, title, rangeLabel, badgeCls, borderCls, filterFn, scoreFn) => {
          const pool = eval120.filter(filterFn).sort((a, b) => scoreFn(b) - scoreFn(a));
          const picked = pool.slice(0, nPick);
          const synthOdds = calcSynth(picked);
          const hitProbSum = Math.round(picked.reduce((s, x) => s + (x.prob || 0), 0) * 10) / 10;
          const maxEv = picked.length ? Math.max(...picked.map(x => x.ev || 0)) : 0;
          const formation = buildRecommendedFormation(picked);
          return { key, title, rangeLabel, badgeCls, borderCls, picked, totalInPool: pool.length, synthOdds, hitProbSum, maxEv, formation };
        };

        return {
          hasLive,
          ranges: [
            makeRange(
              "honmei", "🟦 本命レンジ", "〜19.9倍",
              "bg-sky-950/90 text-sky-300 border border-sky-500/50",
              "border-sky-500/40",
              (x) => x.odds < 20.0,
              (x) => x.probDec * Math.pow(Math.max(0.4, (x.ev || 75) / 100), 0.45)
            ),
            makeRange(
              "chuana", "🟨 中穴レンジ", "20.0〜99.9倍",
              "bg-amber-950/90 text-amber-300 border border-amber-500/50",
              "border-amber-500/40",
              (x) => x.odds >= 20.0 && x.odds < 100.0,
              (x) => x.probDec * Math.pow(Math.max(0.4, (x.ev || 75) / 100), 0.85)
            ),
            makeRange(
              "manshu", "🟥 万舟レンジ", "100.0倍〜",
              "bg-rose-950/90 text-rose-300 border border-rose-500/50",
              "border-rose-500/40",
              (x) => x.odds >= 100.0,
              (x) => x.probDec * Math.pow(Math.max(0.4, (x.ev || 75) / 100), 0.70)
            )
          ]
        };
      }

      function copyOddsRangeBets(rangeKey) {
        const data = window.lastOddsRangeBets;
        const r = data?.ranges?.find(x => x.key === rangeKey);
        if (!r || !r.picked.length) return;
        const txt = `【${r.title} ${r.rangeLabel}｜合成${r.synthOdds}倍】\n` +
          r.picked.map(x => `${x.combo} (${x.odds}倍 / 確率${x.prob}% / EV${x.ev}%)`).join("\n") +
          (r.formation ? `\n📐フォーメーション: ${r.formation}` : "");
        try {
          if (navigator.clipboard?.writeText) navigator.clipboard.writeText(txt);
        } catch (e) {}
        const btn = document.getElementById(`btnCopyRange_${rangeKey}`);
        if (btn) {
          const orig = btn.textContent;
          btn.textContent = "✅ コピー済";
          setTimeout(() => { btn.textContent = orig; }, 1400);
        }
      }

      function renderOddsRangeBets(eval120) {
        const grid = document.getElementById("oddsRangeBetsGrid");
        const badge = document.getElementById("oddsRangeSourceBadge");
        if (!grid) return;
        const rCount = Number(document.getElementById("rangeTicketCountSelect")?.value || 6);
        const res = buildOddsRangeBets(eval120, rCount);
        window.lastOddsRangeBets = res;
        if (badge) {
          const liveCnt = eval120 ? eval120.filter(x => x.hasLiveOdds).length : 0;
          badge.className = res.hasLive
            ? "text-[10px] font-mono font-bold px-1.5 py-0.5 rounded bg-emerald-950 text-emerald-300 border border-emerald-500/50"
            : "text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700";
          badge.textContent = res.hasLive ? `💹 ライブオッズ ${liveCnt}通り基準` : "📊 推定オッズ基準（上部「最新オッズ更新」で実オッズ反映）";
        }
        grid.innerHTML = res.ranges.map(r => {
          if (r.picked.length === 0) {
            return `
              <div class="bg-slate-950/70 border ${r.borderCls} rounded-lg p-2 space-y-1">
                <div class="flex items-center justify-between">
                  <span class="text-[11px] font-black px-1.5 py-0.5 rounded ${r.badgeCls}">${r.title}（${r.rangeLabel}）</span>
                  <span class="text-[10px] text-slate-500">該当買い目なし</span>
                </div>
              </div>`;
          }
          const rowsHtml = r.picked.map((x, i) => `
            <div class="flex items-center justify-between bg-slate-900/80 border border-slate-800/80 rounded px-2 py-1 text-[11px]">
              <div class="flex items-center gap-1.5">
                <span class="text-[10px] font-bold text-slate-400">${i === 0 ? "◎" : i < 3 ? "○" : "▲"}</span>
                <span class="font-mono font-black text-white">${x.combo}</span>
                <span class="text-[10px] text-slate-400">${x.prob}%</span>
              </div>
              <div class="flex items-center gap-1.5 font-mono">
                <span class="text-amber-200 font-bold">${x.odds.toFixed(1)}倍</span>
                <span class="text-[10px] px-1 py-0.5 rounded font-bold ${x.ev >= 105 ? "bg-amber-400 text-slate-950" : "bg-slate-800 text-slate-400"}">EV${x.ev}%</span>
              </div>
            </div>
          `).join("");
          return `
            <div class="bg-slate-950/85 border ${r.borderCls} rounded-lg p-2.5 space-y-1.5">
              <div class="flex flex-wrap items-center justify-between gap-1">
                <div class="flex flex-wrap items-center gap-1.5">
                  <span class="text-[11px] font-black px-1.5 py-0.5 rounded ${r.badgeCls}">${r.title}（${r.rangeLabel}）</span>
                  <span class="text-[10px] font-mono text-slate-300">合成 <strong class="text-white">${r.synthOdds}倍</strong> ／ 合計確率 <strong class="text-sky-300">${r.hitProbSum}%</strong></span>
                </div>
                <button type="button" id="btnCopyRange_${r.key}" onclick="copyOddsRangeBets('${r.key}')" class="text-[10px] bg-slate-800 hover:bg-slate-700 text-slate-200 px-2 py-0.5 rounded border border-slate-700">📋 コピー</button>
              </div>
              ${r.formation ? `<div class="text-[10px] font-mono text-emerald-300">📐 フォーメーション：${r.formation}</div>` : ""}
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-1">${rowsHtml}</div>
            </div>
          `;
        }).join("");
      }

      const BetEngineV3 = {
        selectBetsAndJudgeKen(evaluated120, patternMode, ticketCount, simV3) {
          const poolA = evaluated120.filter(x => x.pattern === "A");
          const poolB = evaluated120.filter(x => x.pattern === "B");
          const hasLive = evaluated120.some(x => x.hasLiveOdds);

          // EVと的中確率のバランススコアでソート（ライブオッズありならEVを重視）
          const rankFn = (x) => hasLive ? (x.probDec * Math.pow(Math.max(0.5, x.ev / 100), 0.75)) : x.probDec;
          const sortedAll = [...evaluated120].sort((a, b) => rankFn(b) - rankFn(a));
          const sortedA = [...poolA].sort((a, b) => rankFn(b) - rankFn(a));
          const sortedB = [...poolB].sort((a, b) => rankFn(b) - rankFn(a));

          let selected = [];
          if (patternMode === "in_only") selected = sortedA.slice(0, ticketCount);
          else if (patternMode === "non_in_only") selected = sortedB.slice(0, ticketCount);
          else if (patternMode === "both") {
            const halfA = Math.ceil(ticketCount / 2);
            const halfB = Math.floor(ticketCount / 2);
            selected = [...sortedA.slice(0, halfA), ...sortedB.slice(0, halfB)];
          } else {
            selected = sortedAll.slice(0, ticketCount);
          }

          selected = selected.map((item, idx) => {
            const isA = item.pattern === "A";
            const label = isA
              ? (idx < 2 ? "イン本線◎" : idx < 4 ? "イン対抗○" : "イン抑え▲")
              : (item.ev >= 120 ? "高EV逆転★" : idx < 3 ? "非イン本線◎" : "逆転抑え△");
            return { ...item, type: label };
          });

          // 見（ケン）判定
          const maxEv = selected.length ? Math.max(...selected.map(x => x.ev)) : 0;
          const plusEvCount = selected.filter(x => x.ev >= 105).length;
          let isKen = false;
          let kenReason = "";
          if (hasLive) {
            if (maxEv < 95) {
              isKen = true;
              kenReason = `推奨${selected.length}点の最大EVが${maxEv}%（期待値不足・オッズ妙味なし）のため見（ケン）推奨`;
            } else if (simV3.entropy >= 2.25 && plusEvCount === 0) {
              isKen = true;
              kenReason = `展開分散が極めて高く（混戦度${simV3.entropy}）、EV105%超の買い目がないため見（ケン）推奨`;
            }
          }
          return {
            selected,
            hasLiveOdds: hasLive,
            maxEv,
            plusEvCount,
            isKen,
            kenReason: isKen ? kenReason : (hasLive ? `EV105%超が${plusEvCount}点（最大EV ${maxEv}%）あり勝負可能` : "ライブオッズ未取得のため確率ベースで抽出（オッズ取得後に見/勝負を厳密判定）")
          };
        }
      };



      function buildRecommendedFormation(combos) {
        if (!Array.isArray(combos) || combos.length === 0) return "";
        const n = combos.length;
        const byHead = {};
        combos.forEach(c => {
          const str = typeof c === "string" ? c : c.combo;
          if (!str) return;
          const [a, b, d] = str.split("-").map(Number);
          if (!byHead[a]) byHead[a] = [];
          byHead[a].push([a, b, d]);
        });
        const heads = Object.keys(byHead).map(Number).sort((x, y) => byHead[y].length - byHead[x].length);

        const formatHeadGroup = (h, list) => {
          const s2 = [...new Set(list.map(x => x[1]))];
          const s3 = [...new Set(list.map(x => x[2]))];
          let fullCnt = 0;
          s2.forEach(b => s3.forEach(d => { if (b !== d && b !== h && d !== h) fullCnt++; }));
          const expr = `${h}-${s2.join("")}-${s3.join("")}`;
          return { expr, fullCnt, cnt: list.length };
        };

        if (heads.length === 1) {
          const g = formatHeadGroup(heads[0], byHead[heads[0]]);
          if (g.fullCnt === n) return `${g.expr}（${n}点）`;
          return `${g.expr}（全${g.fullCnt}点中 厳選${n}点）`;
        }

        const shownHeads = heads.slice(0, 3);
        const parts = shownHeads.map(h => {
          const g = formatHeadGroup(h, byHead[h]);
          return `${g.expr}[${g.cnt}点]`;
        });
        const extraHeads = heads.length > 3 ? ` 他${heads.length - 3}頭` : "";
        return `${parts.join(" ／ ")}${extraHeads}（計${n}点）`;
      }

      function computePredictionConfidence(simV3, courseEval, ctx) {
        if (!simV3 || !courseEval) return { score: 50, rank: "B", stars: "★★★☆☆", label: "標準", colorCls: "bg-slate-800 text-slate-200 border-slate-600", sub: [] };
        const arr = Object.values(courseEval);
        const sortedWin = [...arr].sort((a, b) => (b.unifiedWinPct || 0) - (a.unifiedWinPct || 0));
        const top1 = sortedWin[0]?.unifiedWinPct || 30;
        const top2 = sortedWin[1]?.unifiedWinPct || 20;
        const winGap = Math.max(0, top1 - top2);

        // ① 展開明確度 (0〜35点): エントロピーが低く最有力展開に集中するほど高い
        const topScProb = simV3.scenarioRanking?.[0]?.prob || 35;
        const clarityPt = Math.round(Math.max(4, Math.min(35, (topScProb - 22) * 0.52 + Math.max(0, 2.3 - (simV3.entropy || 1.8)) * 9)));

        // ② ST安定度 (0〜25点): 1Cと有力攻め艇のSTブレ幅(std)が小さく荒天でないほど高い
        const avgStd = arr.reduce((s, x) => s + (x.stDist?.std || 0.032), 0) / 6;
        let stStabPt = Math.round(25 - Math.max(0, (avgStd - 0.018) * 420));
        if ((ctx?.windSpeed || 0) >= 6) stStabPt -= 4;
        if ((ctx?.wave || 0) >= 6) stStabPt -= 3;
        stStabPt = Math.max(4, Math.min(25, stStabPt));

        // ③ 軸の優位差 (0〜25点): 1着候補が2番手よりどれだけ抜けているか
        const gapPt = Math.round(Math.max(3, Math.min(25, winGap * 0.58)));

        // ④ データ充実度 (0〜15点): 展示ST・ライブオッズ・今節STの揃い具合
        const hasExStCount = arr.filter(x => Number.isFinite(x.b?.exSt)).length;
        const hasSeriesStCount = arr.filter(x => Number.isFinite(x.b?.seriesSt)).length;
        const hasLiveOdds = (typeof liveOddsMap !== "undefined" && liveOddsMap && Object.keys(liveOddsMap).length >= 10);
        const dataPt = Math.round(Math.min(15, (hasExStCount / 6) * 7 + (hasSeriesStCount / 6) * 4 + (hasLiveOdds ? 4 : 0)));

        const score = Math.max(15, Math.min(98, clarityPt + stStabPt + gapPt + dataPt));
        let rank, stars, label, colorCls;
        if (score >= 82) {
          rank = "S"; stars = "★★★★★"; label = "鉄板・勝負"; colorCls = "bg-amber-400 text-slate-950 border-amber-300";
        } else if (score >= 70) {
          rank = "A"; stars = "★★★★☆"; label = "自信あり"; colorCls = "bg-sky-500 text-slate-950 border-sky-300";
        } else if (score >= 56) {
          rank = "B"; stars = "★★★☆☆"; label = "標準・展開次第"; colorCls = "bg-emerald-500/25 text-emerald-200 border-emerald-400/60";
        } else if (score >= 42) {
          rank = "C"; stars = "★★☆☆☆"; label = "難解・穴注意"; colorCls = "bg-amber-950 text-amber-300 border-amber-500/60";
        } else {
          rank = "D"; stars = "★☆☆☆☆"; label = "超混戦・見推奨"; colorCls = "bg-rose-950 text-rose-300 border-rose-500/60";
        }

        const topObj = sortedWin[0];
        const topSc = simV3.scenarioRanking?.[0] || { label: "イン逃げ", prob: top1 };
        const elimConf = getEliminatedBoats();
        const useElimConf = elimConf.size > 0 && elimConf.size <= 3;
        const validEntries = Object.entries(simV3.trifectaProbs || {}).filter(([combo, p]) => {
          if (p <= 0) return false;
          if (!useElimConf) return true;
          const [a, b, c] = combo.split("-").map(Number);
          return !elimConf.has(a) && !elimConf.has(b) && !elimConf.has(c);
        });
        const validSum = validEntries.reduce((s, [, p]) => s + p, 0) || 1;
        const confTicketCount = Math.max(1, Number(document.getElementById("ticketCountSelect")?.value || 6));
        const topCombos = validEntries
          .map(([combo, p]) => [combo, useElimConf ? (p / validSum) : p])
          .sort((a, b) => b[1] - a[1])
          .slice(0, confTicketCount)
          .map(([combo, p]) => {
            const pPct = Math.round(p * 1000) / 10;
            const liveO = (typeof liveOddsMap !== "undefined" && liveOddsMap && liveOddsMap[combo]) ? Number(liveOddsMap[combo]) : null;
            const ev = liveO ? Math.round(p * liveO * 100) : null;
            return { combo, pPct, ev };
          });
        const bestEvItem = (typeof liveOddsMap !== "undefined" && liveOddsMap && Object.keys(liveOddsMap).length >= 10)
          ? validEntries
              .map(([combo, rawP]) => {
                const p = useElimConf ? (rawP / validSum) : rawP;
                const o = Number(liveOddsMap[combo] || 0);
                return { combo, pPct: Math.round(p * 1000) / 10, ev: o ? Math.round(p * o * 100) : 0 };
              })
              .filter(x => x.pPct >= 1.5 && x.ev >= 105)
              .sort((a, b) => b.ev - a.ev)[0] || null
          : null;

        return {
          score, rank, stars, label, colorCls,
          targetBoatId: topObj?.boatId || 1,
          targetBoatName: topObj?.b?.name || "",
          targetCourseNo: topObj?.courseNo || 1,
          targetWinPct: top1,
          targetScenarioLabel: topSc.label,
          targetScenarioProb: topSc.prob,
          ticketCount: confTicketCount,
          topCombos,
          recommendedFormation: buildRecommendedFormation(topCombos),
          bestEvItem,
          sub: [
            { name: "展開明確", val: clarityPt, max: 35 },
            { name: "ST安定", val: stStabPt, max: 25 },
            { name: "軸優位差", val: gapPt, max: 25 },
            { name: "データ量", val: dataPt, max: 15 }
          ]
        };
      }

      function renderConfidenceBadge(conf) {
        if (!conf) return;
        const badgeEl = document.getElementById("verdictConfidenceBadge");
        if (badgeEl) {
          badgeEl.className = `text-[11px] font-mono font-black px-2 py-0.5 rounded border ${conf.colorCls}`;
          badgeEl.textContent = `自信度 ${conf.rank}（${conf.score}点）${conf.stars} ${conf.label}`;
        }
        const targetEl = document.getElementById("verdictConfidenceTarget");
        if (targetEl) {
          const comboChips = (conf.topCombos || []).map((c, idx) => {
            const mark = idx < 2 ? "◎" : idx < 4 ? "○" : "▲";
            const cls = idx === 0 ? "bg-amber-400 text-slate-950" : idx < 3 ? "bg-sky-900/80 text-sky-200 border border-sky-500/50" : "bg-slate-800 text-slate-200 border border-slate-700";
            return `<span class="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded font-mono font-bold ${cls}">${mark}${c.combo} <span class="text-[9px] opacity-80">(${c.pPct}%${c.ev ? `/EV${c.ev}%` : ""})</span></span>`;
          }).join(" ");
          const evLine = conf.bestEvItem
            ? `<div class="mt-1 text-[10px] text-amber-300">🔥 <strong>高EV妙味目</strong>：<span class="font-mono font-black bg-amber-500/20 border border-amber-400/50 px-1.5 py-0.5 rounded">${conf.bestEvItem.combo}</span>（確率 ${conf.bestEvItem.pPct}% ／ EV ${conf.bestEvItem.ev}%）</div>`
            : "";
          targetEl.innerHTML = `
            <div class="flex flex-wrap items-center gap-1.5">
              <span class="text-[10px] font-black px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 border border-sky-400/40">🎯 自信対象</span>
              <span class="font-bold text-white">${conf.targetCourseNo}C <span class="text-amber-300">${conf.targetBoatId}号艇（${conf.targetBoatName}）</span>の ${conf.targetScenarioLabel} <span class="font-mono text-sky-300">(${conf.targetScenarioProb}%)</span></span>
            </div>
            <div class="mt-1 flex flex-wrap items-center gap-1">
              <span class="text-[10px] text-slate-400">自信の${conf.ticketCount || (conf.topCombos || []).length}点:</span>
              ${comboChips}
            </div>
            ${conf.recommendedFormation ? `<div class="mt-1 text-[11px] text-emerald-300 font-bold">📐 おすすめフォーメーション：<span class="font-mono bg-emerald-950/80 border border-emerald-500/50 px-1.5 py-0.5 rounded text-emerald-200">${conf.recommendedFormation}</span></div>` : ""}
            ${evLine}
          `;
        }
        const detailEl = document.getElementById("verdictConfidenceDetail");
        if (detailEl && Array.isArray(conf.sub)) {
          detailEl.innerHTML = conf.sub.map(s => {
            const pct = Math.round((s.val / s.max) * 100);
            const barCls = pct >= 75 ? "bg-sky-400" : pct >= 50 ? "bg-emerald-400" : "bg-amber-400";
            return `
              <div class="bg-slate-950/80 border border-slate-800 rounded px-2 py-1">
                <div class="flex justify-between text-[9px] text-slate-400">
                  <span>${s.name}</span>
                  <span class="text-slate-200 font-bold">${s.val}/${s.max}</span>
                </div>
                <div class="w-full h-1 bg-slate-800 rounded-full overflow-hidden mt-0.5">
                  <div class="${barCls} h-full rounded-full" style="width:${pct}%"></div>
                </div>
              </div>
            `;
          }).join("");
        }
      }

      function renderScenarioRanking(simV3) {
        const body = document.getElementById("scenarioRankingBody");
        const badge = document.getElementById("scenarioEntropyBadge");
        if (!body || !simV3) return;
        if (badge) {
          const entLabel = simV3.entropy < 1.55 ? "🎯 展開絞りやすい" : simV3.entropy < 2.05 ? "⚖️ 標準バランス" : "🌀 波乱・混戦注意";
          badge.textContent = `${entLabel}（${simV3.learnedBias.note}）`;
        }
        const topForms = (simV3.empiricalPrior?.topFormations || []).map(f => `${f.name}:${f.prob}%`).join(" / ");
        const condTags = [
          document.getElementById("stabilizerPlate")?.checked ? "🛟安定板" : "",
          document.getElementById("shortenedLaps")?.checked ? "⏩2周戦" : "",
          Number(document.getElementById("kadoCourse")?.value) === 2 ? "🔥2角(1対5)" : ""
        ].filter(Boolean).join(" / ");
        body.innerHTML = `
          <div class="text-[10px] text-slate-400 mb-1">想定スリット分布: <span class="text-teal-300 font-bold">${topForms || "標準"}</span> ｜ 1C防衛指数:<span class="font-mono font-bold text-sky-300">${simV3.defenseIndex}</span>${condTags ? ` ｜ <span class="text-amber-300 font-bold">${condTags}</span>` : ""}</div>
          ${simV3.scenarioRanking.slice(0, 5).map((sc, i) => `
            <div class="space-y-0.5">
              <div class="flex items-center justify-between text-[11px]">
                <span class="font-bold ${i === 0 ? "text-white" : "text-slate-300"}">${i === 0 ? "👑 " : ""}${sc.label} <span class="text-[10px] font-normal text-slate-400">(${sc.desc})</span></span>
                <span class="font-mono font-black ${sc.textCls}">${sc.prob.toFixed(1)}%</span>
              </div>
              <div class="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
                <div class="${sc.color} h-full rounded-full" style="width:${Math.min(100, Math.max(2, sc.prob))}%"></div>
              </div>
            </div>
          `).join("")}
        `;
      }

      function analyzeSlitFormation(courseEval, kadoCourse = 4) {
        const manualMode = document.getElementById("manualSlitFormation")?.value || "auto";
        const clampSt = (v) => Math.max(0.08, Math.min(0.28, Number(v.toFixed(3))));
        const avgAll = [1, 2, 3, 4, 5, 6].reduce((s, c) => s + (Number.isFinite(courseEval[c]?.expectedSt) ? courseEval[c].expectedSt : 0.15), 0) / 6;

        // 手動スリット隊形が選択された場合：各艇のexpectedStも隊形に連動させて10万R実測データを返す
        if (manualMode !== "auto" && SLIT_EMPIRICAL_100K[manualMode]) {
          const base = clampSt(Math.min(0.16, Math.max(0.11, avgAll)));
          if (manualMode === "flat") {
            for (let c = 1; c <= 6; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(base + (c - 3) * 0.002);
          } else if (manualMode === "inner3_lead") {
            for (let c = 1; c <= 3; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(base - 0.025);
            for (let c = 4; c <= 6; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(base + 0.030);
          } else if (manualMode === "inner_slope") {
            for (let c = 1; c <= 6; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(base - 0.025 + (c - 1) * 0.012);
          } else if (manualMode === "mid_concave") {
            const offsets = [0, -0.018, -0.010, +0.028, +0.028, -0.008, -0.012];
            for (let c = 1; c <= 6; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(base + offsets[c]);
          } else if (manualMode === "mid_bulge") {
            const offsets = [0, +0.018, +0.008, -0.024, -0.024, +0.010, +0.018];
            for (let c = 1; c <= 6; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(base + offsets[c]);
          } else if (manualMode === "outer_slope") {
            for (let c = 1; c <= 6; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(base + 0.025 - (c - 1) * 0.010);
          } else if (manualMode === "outer3_lead") {
            for (let c = 1; c <= 3; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(base + 0.028);
            for (let c = 4; c <= 6; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(base - 0.026);
          } else if (manualMode.startsWith("lead_")) {
            const lc = Number(manualMode.split("_")[1]);
            for (let c = 1; c <= 6; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(c === lc ? base - 0.038 : base + 0.014);
          } else if (manualMode.startsWith("doka_")) {
            const dc = Number(manualMode.split("_")[1]);
            for (let c = 1; c <= 6; c++) if (courseEval[c]) courseEval[c].expectedSt = clampSt(c === dc ? base + 0.052 : base - 0.005);
          }
          const emp = SLIT_EMPIRICAL_100K[manualMode];
          const c2Gap = classifyC2GapEmpirical(courseEval[1]?.expectedSt || 0.14, courseEval[2]?.expectedSt || 0.14);
          return {
            type: manualMode,
            isManual: true,
            label: `${emp.label}（手動）`,
            shortNote: emp.note,
            win1: emp.win1,
            ren2: emp.ren2,
            topPairs: emp.topPairs,
            empInPct: emp.win1[1],
            c2Gap
          };
        }

        // 自動判定（103,857R実測の定義に忠実に分類）
        const st = {};
        for (let c = 1; c <= 6; c++) {
          st[c] = Number.isFinite(courseEval[c]?.expectedSt) ? courseEval[c].expectedSt : 0.15;
        }
        const c2Gap = classifyC2GapEmpirical(st[1], st[2]);
        const vals = [st[1], st[2], st[3], st[4], st[5], st[6]];
        const totalSpread = Math.max(...vals) - Math.min(...vals);

        let detectedType = "balanced";
        // 1. 1艇だけ単独先行（他5艇の最小より0.04秒以上早い）
        for (let c = 1; c <= 6; c++) {
          const othersMin = Math.min(...[1,2,3,4,5,6].filter(x => x !== c).map(x => st[x]));
          if (othersMin - st[c] >= 0.04) { detectedType = `lead_${c}`; break; }
        }
        // 2. 1艇だけ単独凹み（他5艇の最大より0.04秒以上遅い）
        if (detectedType === "balanced") {
          for (let c = 1; c <= 6; c++) {
            const othersMax = Math.max(...[1,2,3,4,5,6].filter(x => x !== c).map(x => st[x]));
            if (st[c] - othersMax >= 0.04) { detectedType = `doka_${c}`; break; }
          }
        }
        // 3. 6艇全体スリット隊形（揃い・内3先行・外3先行・内斜め・外斜め・中膨らみ・中凹み）
        if (detectedType === "balanced") {
          const innerMax = Math.max(st[1], st[2], st[3]);
          const innerMin = Math.min(st[1], st[2], st[3]);
          const outerMax = Math.max(st[4], st[5], st[6]);
          const outerMin = Math.min(st[4], st[5], st[6]);
          const midMax = Math.max(st[3], st[4]);
          const midMin = Math.min(st[3], st[4]);

          if (outerMin - innerMax >= 0.035) detectedType = "inner3_lead";
          else if (innerMin - outerMax >= 0.035) detectedType = "outer3_lead";
          else if (st[1] <= st[2] && st[2] <= st[3] && st[3] <= st[4] && st[4] <= st[5] && (st[6] - st[1]) >= 0.035) detectedType = "inner_slope";
          else if (st[1] >= st[2] && st[2] >= st[3] && st[3] >= st[4] && st[4] >= st[5] && (st[1] - st[6]) >= 0.035) detectedType = "outer_slope";
          else if (Math.min(st[1], st[2], st[5], st[6]) - midMax >= 0.015) detectedType = "mid_bulge";
          else if (midMin - Math.max(st[1], st[2], st[5], st[6]) >= 0.015) detectedType = "mid_concave";
          else if (totalSpread <= 0.05) detectedType = "flat";
        }

        const emp = SLIT_EMPIRICAL_100K[detectedType] || SLIT_EMPIRICAL_100K.balanced;
        return {
          type: detectedType,
          isManual: false,
          label: emp.label,
          shortNote: emp.note,
          win1: emp.win1,
          ren2: emp.ren2,
          topPairs: emp.topPairs,
          empInPct: emp.win1[1],
          c2Gap
        };
      }

      function apply1MScenarioAdjustment(courseEval, kadoCourse = 4, slitFormation = null) {
        const mode = document.getElementById("manual1MScenario")?.value || "auto";
        if (mode === "auto") return { mode: "auto", label: "", note: "", inProbAdj: 0 };

        // 攻め役コースの特定（3C〜カド艇で最も捲り力・STが強い艇）
        const kC = Math.min(5, Math.max(3, kadoCourse));
        const candidates = [3, kC].filter((v, i, a) => a.indexOf(v) === i && courseEval[v]);
        const attacker = candidates.sort((a, b) => (courseEval[b].firstScore + courseEval[b].effMakuriRate) - (courseEval[a].firstScore + courseEval[a].effMakuriRate))[0] || 3;
        const c1 = courseEval[1], c2 = courseEval[2], cAtk = courseEval[attacker];

        if (mode === "makuri_block_flow_sashi") {
          // まくったとき1号艇が張って流れ、両方外へ膨らんで展開突き差し（2C・攻め艇の1つ外・最内差しが浮上）
          if (c1) { c1.firstScore -= 22; c1.placeScore -= 12; c1.attackType = "hekomi"; c1.roleText = "⚠️張って流れ"; }
          if (cAtk) { cAtk.firstScore -= 16; cAtk.placeScore -= 8; cAtk.attackType = "hekomi"; cAtk.roleText = "💥抵抗され流れ"; }
          if (c2 && attacker >= 3) { c2.firstScore += 18; c2.placeScore += 14; c2.attackType = "sashi"; c2.roleText = "🎯展開突き差し"; }
          if (courseEval[attacker + 1]) {
            courseEval[attacker + 1].firstScore += 20;
            courseEval[attacker + 1].placeScore += 16;
            courseEval[attacker + 1].attackType = "makurisashi";
            courseEval[attacker + 1].roleText = "⚡展開突き捲差";
          }
          if (courseEval[attacker + 2]) {
            courseEval[attacker + 2].firstScore += 10;
            courseEval[attacker + 2].placeScore += 14;
            courseEval[attacker + 2].attackType = "tenkaimachi";
            courseEval[attacker + 2].roleText = "🎯最内二番差し";
          }
          return {
            mode,
            label: "💥 1C張って流れ→展開突き差し",
            note: `1M展開想定：${attacker}Cのまくりを1号艇が張って抵抗し両艇が外へ流れ、空いた懐を${attacker >= 3 ? "2C・" : ""}${Math.min(6, attacker + 1)}C勢が展開突きで差し抜ける波乱シナリオ`,
            inProbAdj: -26
          };
        }

        if (mode === "makuri_fail_short") {
          // まくりに行くも届かず（攻め艇が引き波・外へ流れて沈み、1Cが逃げ切り＆2C/内差しが残る）
          if (c1) { c1.firstScore += 20; c1.placeScore += 10; c1.attackType = "nige"; c1.roleText = "🛡️逃げ切り"; }
          if (cAtk) { cAtk.firstScore -= 22; cAtk.placeScore -= 16; cAtk.attackType = "hekomi"; cAtk.roleText = "❌捲り届かず流れ"; }
          if (c2 && attacker >= 3) { c2.firstScore += 4; c2.placeScore += 14; c2.attackType = "sashi"; c2.roleText = "📐内差し2着有力"; }
          if (courseEval[attacker + 1]) {
            courseEval[attacker + 1].placeScore += 12;
            courseEval[attacker + 1].attackType = "tenkaimachi";
            courseEval[attacker + 1].roleText = "🎯内突き連対浮上";
          }
          return {
            mode,
            label: "🛡️ まくり届かず→イン逃げ切り",
            note: `1M展開想定：${attacker}Cがまくりに行くも1号艇に届かず外へ流れ、1号艇が押し切って内差し勢（2C・${Math.min(6, attacker + 1)}C）が連対に残るシナリオ`,
            inProbAdj: +18
          };
        }

        if (mode === "in_flow_sashi") {
          // 1C先マイもターンが膨らみ、2C(または3C)が鋭く差し抜け、1Cは2着残し
          if (c1) { c1.firstScore -= 12; c1.placeScore += 12; c1.roleText = "🌊先マイ膨らみ(2着残)"; }
          if (c2) { c2.firstScore += 20; c2.placeScore += 12; c2.attackType = "sashi"; c2.roleText = "📐鋭角差し抜け"; }
          if (courseEval[3]) { courseEval[3].firstScore += 8; courseEval[3].placeScore += 10; courseEval[3].roleText = "⚡連動差し・追走"; }
          return {
            mode,
            label: "🌊 1C膨らみ→差し抜け(1C2着残)",
            note: "1M展開想定：1号艇が先マイするもターンが流れ、2・3Cがブイ際を鋭く差し抜ける（1号艇は2着残し濃厚）シナリオ",
            inProbAdj: -18
          };
        }

        if (mode === "makuri_clean_sweep") {
          // 絞りまくり一撃完遂（内艇総崩れ→外隣連動）
          for (let c = 1; c < attacker; c++) {
            if (courseEval[c]) { courseEval[c].firstScore -= 18; courseEval[c].placeScore -= 14; courseEval[c].attackType = "hekomi"; courseEval[c].roleText = "⚠️絞られ被弾"; }
          }
          if (cAtk) { cAtk.firstScore += 22; cAtk.placeScore += 14; cAtk.attackType = "makuri"; cAtk.roleText = "🔥絞りまくり完遂"; }
          if (courseEval[attacker + 1]) { courseEval[attacker + 1].firstScore += 8; courseEval[attacker + 1].placeScore += 20; courseEval[attacker + 1].attackType = "makurisashi"; courseEval[attacker + 1].roleText = "⚡外隣連動2着筆頭"; }
          if (courseEval[attacker + 2]) { courseEval[attacker + 2].placeScore += 14; courseEval[attacker + 2].attackType = "tenkaimachi"; courseEval[attacker + 2].roleText = "🎯展開突き3着浮上"; }
          return {
            mode,
            label: `🔥 ${attacker}C絞りまくり完遂`,
            note: `1M展開想定：${attacker}Cが内艇を完全に絞り切って一撃まくり。外隣(${Math.min(6, attacker + 1)}C)が連動する王道まくりスジ`,
            inProbAdj: -24
          };
        }

        if (mode === "makuri_nosqueeze_sashi") {
          // ツケマイ（絞らないまくり）→1Cと外で競りつつ内から2・4Cが差し連動
          if (c1) { c1.firstScore -= 10; c1.placeScore -= 4; c1.roleText = "🌊ツケマイ被弾"; }
          if (cAtk) { cAtk.firstScore += 16; cAtk.placeScore += 12; cAtk.attackType = "makuri_nosqueeze"; cAtk.roleText = "🌊ツケマイ強襲"; }
          if (c2 && attacker >= 3) { c2.firstScore += 12; c2.placeScore += 14; c2.attackType = "sashi"; c2.roleText = "📐内差し連動"; }
          if (courseEval[attacker + 1]) { courseEval[attacker + 1].firstScore += 10; courseEval[attacker + 1].placeScore += 14; courseEval[attacker + 1].attackType = "sashi"; courseEval[attacker + 1].roleText = "🎯内突き差し連動"; }
          return {
            mode,
            label: `🌊 ${attacker}Cツケマイ→内差し連動`,
            note: `1M展開想定：${attacker}Cが絞らず外からツケマイを仕掛け、1Cが抵抗する内を2C・${Math.min(6, attacker + 1)}Cが差し込むシナリオ`,
            inProbAdj: -16
          };
        }

        if (mode === "c3_ms_pierce") {
          // 3・4Cまくり差し突き抜け（1C2着残し＋外連動）
          if (c1) { c1.firstScore -= 10; c1.placeScore += 14; c1.roleText = "🛡️先マイ2着残し"; }
          if (cAtk) { cAtk.firstScore += 20; cAtk.placeScore += 12; cAtk.attackType = "makurisashi"; cAtk.roleText = "⚡まくり差し一閃"; }
          if (courseEval[attacker + 1]) { courseEval[attacker + 1].placeScore += 12; courseEval[attacker + 1].roleText = "🎯外連動3着浮上"; }
          return {
            mode,
            label: `⚡ ${attacker}Cまくり差し一閃(1C2着残)`,
            note: `1M展開想定：${attacker}Cが1Mの懐を鋭く『まくり差し』で突き抜け、1号艇が2着に残るスジ（${attacker}-1-全）シナリオ`,
            inProbAdj: -18
          };
        }

        if (mode === "clean_in_wall") {
          // 1C完璧先マイ＋2C壁機能
          if (c1) { c1.firstScore += 20; c1.placeScore += 12; c1.attackType = "nige"; c1.roleText = "🛡️完璧先マイ"; }
          if (c2) { c2.placeScore += 12; c2.attackType = "sashi"; c2.roleText = "🧱2C壁＆差し追走"; }
          return {
            mode,
            label: "🛡️ 1C完璧先マイ＋2C壁機能",
            note: "1M展開想定：1号艇が完璧に先マイし2コースが壁として機能する鉄板イン逃げ決着シナリオ",
            inProbAdj: +18
          };
        }

        return { mode: "auto", label: "", note: "", inProbAdj: 0 };
      }

      function renderKimariteBars(courseEval, slitFormation = null, m1Scenario = null) {
        const arr = Object.values(courseEval);
        const c1 = courseEval[1];
        const c2 = courseEval[2];
        const c1St = Number.isFinite(c1.expectedSt) ? c1.expectedSt : 0.14;
        const c2St = Number.isFinite(c2.expectedSt) ? c2.expectedSt : 0.15;
        const nonInArr = arr.filter(x => x.courseNo >= 2);
        const topRival = [...nonInArr].sort((a, b) => b.firstScore - a.firstScore)[0] || c2;
        const topRivalSt = Number.isFinite(topRival.expectedSt) ? topRival.expectedSt : 0.15;

        // 既存モデル（選手実力・機力・コース実績・水面・戦術・ST差）ベースの逃げ確率
        let modelInProb = Number(c1.effCourseWin || 55);
        modelInProb += (c1.firstScore - topRival.firstScore) * 0.36;
        const fastestRivalSt = Math.min(...arr.filter(x => x.courseNo >= 2 && x.courseNo <= 5).map(x => Number.isFinite(x.expectedSt) ? x.expectedSt : 0.15));
        modelInProb += (fastestRivalSt - c1St) * 180;
        if (c1.attackType === "hekomi") modelInProb -= 22;
        if (c1.b.fCount >= 1) modelInProb -= 9 * c1.b.fCount;
        if (nonInArr.some(x => ["makuri", "makuri_nosqueeze", "makurisashi", "sashi"].includes(x.b.manualTactic))) {
          modelInProb -= 16;
        }
        if (c1.b.manualTactic === "nige") modelInProb += 18;
        modelInProb = Math.max(10, Math.min(90, modelInProb));

        // 103,857R実測データ（スリット隊形＋2C出方別）を既存モデルと統合ブレンド（置き換えではなく統合！）
        let blendedInProb = modelInProb;
        if (slitFormation && Number.isFinite(slitFormation.empInPct)) {
          const c2Emp = slitFormation.c2Gap?.empInPct ?? 56;
          const combinedEmpIn = slitFormation.type === "balanced"
            ? c2Emp
            : (slitFormation.empInPct * 0.72 + c2Emp * 0.28);
          const empWeight = slitFormation.isManual ? 0.45 : (slitFormation.type === "balanced" ? 0.22 : 0.36);
          blendedInProb = modelInProb * (1 - empWeight) + combinedEmpIn * empWeight;
        }

        if (m1Scenario && Number.isFinite(m1Scenario.inProbAdj) && m1Scenario.inProbAdj !== 0) {
          blendedInProb += m1Scenario.inProbAdj;
        }
        const inEscapePct = Math.max(10, Math.min(90, Math.round(Number.isFinite(blendedInProb) ? blendedInProb : 55)));
        const nonInPct = 100 - inEscapePct;

        const rawSashi = Math.max(4, nonInArr.reduce((s, x) => s + (x.attackType === "sashi" ? x.firstScore * 0.55 : x.effSashiRate * 1.4), 0));
        const rawMakuri = Math.max(4, nonInArr.reduce((s, x) => s + ((x.attackType === "makuri" || x.attackType === "makuri_nosqueeze") ? x.firstScore * 0.68 : x.effMakuriRate * 1.5), 0));
        const rawMs = Math.max(4, arr.filter(x => x.courseNo >= 3).reduce((s, x) => s + (x.attackType === "makurisashi" ? x.firstScore * 0.65 : x.effMsRate * 1.6), 0));
        const rawWait = Math.max(2, arr.filter(x => x.courseNo >= 3).reduce((s, x) => s + (x.attackType === "tenkaimachi" ? x.firstScore * 0.35 : x.effWaitRate * 0.22), 0));
        const nonSum = rawSashi + rawMakuri + rawMs + rawWait;

        const sashiPct = Math.round((rawSashi / nonSum) * nonInPct);
        const makuriPct = Math.round((rawMakuri / nonSum) * nonInPct);
        const msPct = Math.round((rawMs / nonSum) * nonInPct);
        const waitPct = Math.max(1, nonInPct - sashiPct - makuriPct - msPct);

        const items = [
          { key: "nige", label: "🛡️逃げ(1C)", pct: inEscapePct, cls: "bg-sky-400" },
          { key: "sashi", label: "📐差し", pct: sashiPct, cls: "bg-emerald-400" },
          { key: "makuri", label: "🔥まくり", pct: makuriPct, cls: "bg-rose-500" },
          { key: "makurisashi", label: "⚡まくり差し", pct: msPct, cls: "bg-amber-400" },
          { key: "tenkaimachi", label: "🎯二番差し・展開", pct: waitPct, cls: "bg-purple-400" }
        ];

        const topTagEl = document.getElementById("kimariteTopTag");
        if (topTagEl) topTagEl.textContent = `🟦イン逃げ ${inEscapePct}% ／ 🟥非イン ${nonInPct}%`;
        const barsBox = document.getElementById("kimariteBarsBox");
        if (barsBox) {
          barsBox.innerHTML = items.map(k => `
            <div class="bg-slate-950 border border-slate-800 rounded p-1.5">
              <div class="flex justify-between mb-1">
                <span class="font-bold text-slate-200">${k.label}</span>
                <span class="font-mono font-bold text-white">${k.pct}%</span>
              </div>
              <div class="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
                <div class="${k.cls} h-full" style="width:${Math.min(100, k.pct)}%"></div>
              </div>
            </div>
          `).join("");
        }

        const cardEl = document.getElementById("decisiveVerdictCard");
        const headEl = document.getElementById("verdictHeadline");
        const reasonEl = document.getElementById("verdictReason");
        const confEl = document.getElementById("verdictConfidenceBadge");
        const slitBadgeEl = document.getElementById("verdictSlitBadge");
        const barIn = document.getElementById("verdictBarIn");
        const barNon = document.getElementById("verdictBarNonIn");
        const pctInEl = document.getElementById("verdictPctIn");
        const pctNonEl = document.getElementById("verdictPctNonIn");

        if (slitBadgeEl && slitFormation) {
          slitBadgeEl.textContent = slitFormation.label;
        }

        const c1StTxt = `.${Math.round(c1St * 100).toString().padStart(2, "0")}`;
        const rivStTxt = `.${Math.round(topRivalSt * 100).toString().padStart(2, "0")}`;
        const pairsTxt = slitFormation?.topPairs?.length ? ` ／ 最多スジ:${slitFormation.topPairs.join("・")}` : "";
        const c2Txt = slitFormation?.c2Gap ? ` ／ ${slitFormation.c2Gap.desc}` : "";
        const scPrefix = (m1Scenario && m1Scenario.note) ? `【${m1Scenario.note}】 ` : "";
        const empRef = scPrefix + (slitFormation ? `【${slitFormation.shortNote}${pairsTxt}${c2Txt}】` : "");
        const rivalAtkName = topRival.attackType === "makuri" ? "絞りまくり"
          : topRival.attackType === "makuri_nosqueeze" ? "ツケマイ・外マイ"
          : topRival.attackType === "makurisashi" ? "まくり差し"
          : topRival.attackType === "sashi" ? "差し"
          : "逆転攻め";

        if (headEl && reasonEl && cardEl) {
          if (inEscapePct >= 62) {
            cardEl.className = "bg-slate-900 border-2 border-sky-400/70 rounded-xl p-3.5 space-y-2 shadow-lg";
            headEl.innerHTML = `<span class="text-sky-300">🟦 結論：${c1.boatId}号艇（${c1.b.name}）のイン逃げ信頼</span>`;
            reasonEl.textContent = `${empRef} 1号艇の想定ST(${c1StTxt})と選手・機力評価が噛み合っており「1頭固定」で勝負できます。`;
            if (confEl) confEl.textContent = `信頼度：高（イン逃げ ${inEscapePct}%）`;
          } else if (inEscapePct >= 53) {
            cardEl.className = "bg-slate-900 border-2 border-amber-400/70 rounded-xl p-3.5 space-y-2 shadow-lg";
            headEl.innerHTML = `<span class="text-sky-200">🟦 結論：イン逃げ本線</span> <span class="text-amber-300 text-sm">（対抗：${topRival.boatId}号艇の${rivalAtkName}）</span>`;
            reasonEl.textContent = `${empRef} 1号艇(${c1.b.name} / 想定ST${c1StTxt})がやや優勢ですが、${topRival.courseNo}コース${topRival.boatId}号艇(${topRival.b.name} / 想定ST${rivStTxt})の${rivalAtkName}を逆転対抗に推奨します。`;
            if (confEl) confEl.textContent = `信頼度：中（イン逃げ ${inEscapePct}%）`;
          } else {
            cardEl.className = "bg-slate-900 border-2 border-rose-500/80 rounded-xl p-3.5 space-y-2 shadow-lg";
            headEl.innerHTML = `<span class="text-rose-400">🟥 結論：インは逃げない！${topRival.boatId}号艇（${topRival.b.name}）の「${rivalAtkName}」本命</span>`;
            reasonEl.textContent = `${empRef} 1号艇の想定ST(${c1StTxt})に不安あり。${topRival.courseNo}コース${topRival.boatId}号艇(想定ST${rivStTxt})が1Mを制してインを破る展開を本線に推奨します。`;
            if (confEl) confEl.textContent = `波乱ジャッジ（非イン ${nonInPct}%）`;
          }
        }
        if (barIn) barIn.style.width = `${inEscapePct}%`;
        if (barNon) barNon.style.width = `${nonInPct}%`;
        if (pctInEl) pctInEl.textContent = `🟦 イン逃げ ${inEscapePct}%`;
        if (pctNonEl) pctNonEl.textContent = `🟥 非イン逆転 ${nonInPct}%`;

        return { inEscapePct, nonInPct, items, slitFormation };
      }

      function renderScoreTable(courseEval) {
        const tbody = document.getElementById("scoreTableBody");
        if (!tbody) return;
        const arr = Object.values(courseEval);
        const rows = arr.map((obj) => ({
          obj,
          winPct: Number.isFinite(obj.unifiedWinPct) ? obj.unifiedWinPct : 16.7,
          triPct: Number.isFinite(obj.unifiedTriPct) ? obj.unifiedTriPct : 50.0
        })).sort((a, b) => b.winPct - a.winPct);

        tbody.innerHTML = rows.map(({ obj, winPct, triPct }, idx) => {
          const b = obj.b;
          const atk = Number(obj.attackIndex ?? 50);
          const doc = Number(obj.dochuIndex ?? 50);
          const atkCls = atk >= 72 ? "bg-rose-500/25 text-rose-300 border border-rose-500/50" : atk >= 58 ? "bg-amber-500/20 text-amber-300 border border-amber-500/40" : "bg-slate-800 text-slate-300";
          const docCls = doc >= 68 ? "text-emerald-300 font-bold" : doc >= 52 ? "text-slate-200" : "text-slate-400";
          const serStStr = Number.isFinite(b.seriesSt) ? `.${Math.round(b.seriesSt * 100).toString().padStart(2, "0")}` : "-";
          const exStStr = Number.isFinite(b.exSt) ? `.${Math.round(b.exSt * 100).toString().padStart(2, "0")}` : "-";
          const predStVal = Number.isFinite(obj.expectedSt) ? obj.expectedSt : (Number.isFinite(b.seriesSt) ? b.seriesSt : 0.15);
          const predStStr = `.${Math.round(predStVal * 100).toString().padStart(2, "0")}`;
          const stdStr = obj.stDist ? `±.${Math.round(obj.stDist.std * 100).toString().padStart(2, "0")}` : "";
          const isManual = b.manualTactic && b.manualTactic !== "auto";
          const uMarkMap = getUserMarks().marks;
          const uMarkVal = uMarkMap[obj.boatId] || "";
          const isElim = (uMarkVal === "elim" || uMarkVal === "absent" || !!obj.isAbsent);
          const markGlyph = { honmei: "◎", taikou: "○", tana: "▲", renka: "△", elim: "❌", absent: "🚫" }[uMarkVal] || "";
          const rankIcon = markGlyph || (idx === 0 ? "🥇" : idx === 1 ? "🥈" : idx === 2 ? "🥉" : "");
          return `
            <tr class="${isElim ? "opacity-45 line-through bg-rose-950/20" : (idx === 0 ? "bg-sky-950/30" : "")}">
              <td class="py-1.5 font-mono font-bold ${obj.isAbsent ? "text-rose-500" : (obj.isKado ? "text-rose-400" : "text-slate-300")}">${obj.isAbsent ? "欠場" : `${obj.courseNo}C${obj.effectiveCourse && obj.effectiveCourse !== obj.courseNo ? `→実${obj.effectiveCourse}C` : ""}${obj.isKado ? "角" : ""}`}</td>
              <td class="py-1.5">
                <div class="flex items-center gap-1.5">
                  <span class="boat-${obj.boatId} w-4 h-4 rounded text-[10px] font-black flex items-center justify-center shrink-0">${obj.boatId}</span>
                  <span class="font-bold text-white truncate max-w-[78px]">${rankIcon}${b.name}</span>
                </div>
              </td>
              <td class="py-1.5 text-center font-mono text-[10px] whitespace-nowrap">
                <span class="${atkCls} font-black px-1 py-0.5 rounded" title="攻め指数">攻${atk}</span>
                <span class="${docCls} ml-0.5" title="道中力指数">道${doc}</span>
              </td>
              <td class="py-1.5 text-right font-mono text-[10px] whitespace-nowrap">
                <span class="text-slate-400">${serStStr}/${exStStr}</span>→<span class="font-bold text-teal-300">${predStStr}</span><span class="text-[9px] text-slate-500">${stdStr}</span>
              </td>
              <td class="py-1.5 text-right font-mono font-black ${winPct >= 40 ? "text-sky-300" : winPct >= 18 ? "text-amber-300" : "text-slate-300"}">${winPct.toFixed(1)}%</td>
              <td class="py-1.5 text-right font-mono text-slate-300">${triPct.toFixed(1)}%</td>
              <td class="py-1.5 text-center">
                <span class="text-[10px] px-1.5 py-0.5 rounded ${isManual ? "bg-pink-500/20 text-pink-300 border border-pink-500/40 font-bold" : "bg-slate-800 text-slate-200"}">${obj.roleText || "追走"}</span>
              </td>
            </tr>
          `;
        }).join("");
      }

      function generateNarrativeAndBets(courseEval, venue, raceNo, raceGrade, g1Active, windDir, windSpeed, wave, tide, kadoCourse, deepIn, kadoMakuriTrigger, manualNotes, kimariteStats, couplingNotes = []) {
        const arr = Object.values(courseEval);
        const inObj = courseEval[1], c2Obj = courseEval[2], c3Obj = courseEval[3], c4Obj = courseEval[4];
        const kadoObj = courseEval[kadoCourse] || courseEval[4];

        const inFollowers = arr
          .filter(x => x.courseNo !== 1)
          .map(x => {
            let s = x.placeScore;
            if (x.courseNo === 2 && x.attackType !== "hekomi") s += 10 + x.effSashiRate * 0.35;
            if (x.courseNo === 3 && ["sotomai", "makurisashi", "sashi"].includes(x.attackType)) s += 8 + x.effMsRate * 0.3;
            if (x.attackType === "sashi") s += 7;
            if (x.attackType === "tenkaimachi") s += 6 + x.effWaitRate * 0.12;
            return { ...x, inFollowScore: s };
          })
          .sort((a, b) => b.inFollowScore - a.inFollowScore);

        const inP1 = inFollowers[0], inP2 = inFollowers[1], inP3 = inFollowers[2], inP4 = inFollowers[3];

        const rawPatternAList = [];
        inFollowers.forEach((secondObj, idx2) => {
          inFollowers.forEach((thirdObj, idx3) => {
            if (secondObj.boatId === thirdObj.boatId) return;
            const comboScore = secondObj.inFollowScore * 1.45 + thirdObj.inFollowScore * 0.85 + (thirdObj.attackType === "tenkaimachi" ? 6 : 0);
            rawPatternAList.push({ l1: inObj.boatId, l2: secondObj.boatId, l3: thirdObj.boatId, score: comboScore, idx2, idx3 });
          });
        });
        rawPatternAList.sort((a, b) => b.score - a.score);

        const patternABetsPool = rawPatternAList.map((item, rankIdx) => {
          const typeLabel = rankIdx < 2 ? "イン本線◎" : rankIdx < 4 ? "イン対抗○" : rankIdx < 7 ? "イン差し▲" : rankIdx < 11 ? "イン展開待★" : "イン抑え△";
          const estProb = Math.max(1.2, Math.round((16.5 * Math.pow(0.83, rankIdx)) * 10) / 10);
          const comboKey = `${item.l1}-${item.l2}-${item.l3}`;
          const estOdds = liveOddsMap[comboKey] || (Math.round((6.5 + rankIdx * 3.8 + (rankIdx >= 6 ? rankIdx * 2.5 : 0)) * 10) / 10);
          return { pattern: "A", type: typeLabel, l1: item.l1, l2: item.l2, l3: item.l3, prob: estProb, odds: estOdds };
        });

        const nonInWinners = arr
          .filter(x => x.courseNo !== 1)
          .map(x => {
            let s = x.firstScore + (x.effSashiRate * 0.5 + x.effMakuriRate * 0.65 + x.effMsRate * 0.6);
            if (x.attackType === "makuri" || x.attackType === "makuri_nosqueeze") s += 14;
            if (x.attackType === "makurisashi") s += 12;
            if (x.attackType === "sashi") s += 10;
            if (x.attackType === "tenkaimachi") s += 8;
            return { ...x, nonInWinScore: s };
          })
          .sort((a, b) => b.nonInWinScore - a.nonInWinScore);

        const nonIn1 = nonInWinners[0], nonIn2 = nonInWinners[1], nonIn3 = nonInWinners[2];

        const getFollowersForWinner = (winnerObj) => {
          return arr
            .filter(x => x.boatId !== winnerObj.boatId)
            .map(x => {
              let s = x.placeScore;
              if (winnerObj.attackType === "makuri") {
                if (x.courseNo === winnerObj.courseNo + 1) s += 26;
                if (x.courseNo === winnerObj.courseNo + 2 || x.attackType === "tenkaimachi") s += 18;
                if (x.courseNo < winnerObj.courseNo) s -= 16;
              } else if (winnerObj.attackType === "makuri_nosqueeze") {
                if (x.courseNo === 2) s += 28;
                if (x.courseNo > 2 && x.courseNo < winnerObj.courseNo) s += 20;
                if (x.courseNo === winnerObj.courseNo + 1) s += 16;
                if (x.courseNo === 1) s -= 14;
              } else if (winnerObj.attackType === "sashi" || winnerObj.attackType === "makurisashi") {
                if (x.attackType === "makuri_nosqueeze") s += 24;
                else if (x.courseNo === 1) s += 22;
                if (x.attackType === "tenkaimachi") s += 14;
              } else if (winnerObj.attackType === "tenkaimachi") {
                if (x.courseNo === 1 || x.isKado || x.attackType === "makuri_nosqueeze") s += 16;
              }
              return { ...x, followScore: s };
            })
            .sort((a, b) => b.followScore - a.followScore);
        };

        const nonIn1Followers = getFollowersForWinner(nonIn1);
        const nf1 = nonIn1Followers[0], nf2 = nonIn1Followers[1], nf3 = nonIn1Followers[2];
        const nonIn2Followers = getFollowersForWinner(nonIn2);
        const ng1 = nonIn2Followers[0], ng2 = nonIn2Followers[1];

        const rawPatternBList = [];
        nonInWinners.slice(0, 4).forEach((wObj, wRank) => {
          const flist = getFollowersForWinner(wObj);
          flist.slice(0, 4).forEach((f2) => {
            flist.slice(0, 4).forEach((f3) => {
              if (f2.boatId === f3.boatId) return;
              const sc = wObj.nonInWinScore * 1.25 + f2.followScore * 0.95 + f3.followScore * 0.65 - wRank * 8;
              rawPatternBList.push({ l1: wObj.boatId, l2: f2.boatId, l3: f3.boatId, wObj, f2, f3, score: sc });
            });
          });
        });
        rawPatternBList.sort((a, b) => b.score - a.score);

        const patternBBetsPool = rawPatternBList.slice(0, 24).map((item, rankIdx) => {
          const atkName = item.wObj.attackType === "makuri" ? "絞り捲連動" : item.wObj.attackType === "makuri_nosqueeze" ? "絞らない捲内差" : item.wObj.attackType === "sashi" ? "差し逆転" : item.wObj.attackType === "makurisashi" ? "捲差逆転" : "展開待ち穴";
          const mark = rankIdx < 2 ? "◎" : rankIdx < 5 ? "○" : rankIdx < 9 ? "▲" : rankIdx < 14 ? "★" : "☆";
          const estProb = Math.max(0.8, Math.round((8.8 * Math.pow(0.86, rankIdx)) * 10) / 10);
          const comboKey = `${item.l1}-${item.l2}-${item.l3}`;
          const estOdds = liveOddsMap[comboKey] || (Math.round((21.0 + rankIdx * 6.5) * 10) / 10);
          return { pattern: "B", type: `${atkName}${mark}`, l1: item.l1, l2: item.l2, l3: item.l3, prob: estProb, odds: estOdds };
        });

        const exBest = [...arr].sort((a, b) => (a.b.exTime || 6.80) - (b.b.exTime || 6.80))[0];
        const motorBest = [...arr].sort((a, b) => (b.b.motorBi || 35) - (a.b.motorBi || 35))[0];
        const waitBoats = arr.filter(x => x.attackType === "tenkaimachi" || x.roleText.includes("展開待"));
        const sashiBoats = arr.filter(x => x.attackType === "sashi" || x.roleText.includes("差"));

        const windLabel = windDir === "head" ? `向かい風${windSpeed}m(ダッシュ・まくり差し優勢)` : windDir === "tail" ? `追い風${windSpeed}m(イン・差し優勢)` : windDir === "cross" ? `横風${windSpeed}m` : "無風";
        const tideLabel = tide === "low" ? "干潮(水面安定・握りマイ＆まくり有利)" : tide === "high" ? "満潮(水面上昇・イン＆小回り差し有利)" : "平潮/淡水";
        const deepLabel = deepIn === "deep" ? "深イン(100m以内・ダッシュ勢一撃注意)" : deepIn === "semi" ? "やや深め(120m付近)" : "通常起こし(150m前後)";
        const gradeDesc = g1Active
          ? `<strong>【${raceGrade}：G1以上限定成績適用】</strong> 一般戦・G3でのB級相手の勝率・コース実績を完全に除外し、記念クラス（G1/PG1/SG）同士の対決データ（1号艇${inObj.b.name}のG1勝率${inObj.effWinRate.toFixed(2)}・G1イン1着率${inObj.effCourseWin.toFixed(1)}%）を基準に算出しています。`
          : `<strong>【${raceGrade === "ippan" ? "一般戦/G3" : raceGrade}：通算成績基準】</strong> 通算勝率・コース別1着/3連対率と直前展示気配を統合して算出しています。`;

        document.getElementById("scenarioTag").textContent =
          manualNotes.length > 0
            ? "🎯 手動戦法連動 × 2パターン精密診断"
            : `🟦イン逃げ ${kimariteStats.inEscapePct}% vs 🟥非イン逆転 ${kimariteStats.nonInPct}%`;

        const sashiNames = sashiBoats.map(x => `${x.courseNo}C:${x.boatId}号艇${x.b.name}`).join("・") || `${c2Obj.courseNo}C:${c2Obj.boatId}号艇${c2Obj.b.name}`;
        const waitNames = waitBoats.map(x => `${x.courseNo}C:${x.boatId}号艇${x.b.name}`).join("・") || `${courseEval[5].boatId}号艇${courseEval[5].b.name}・${courseEval[6].boatId}号艇${courseEval[6].b.name}`;

        // Phase 3: 展開解説レポートの軸・相手・買い目を SimulationV3（120通り確率＆印・消し反映）と完全一致させる
        const elimNar = getEliminatedBoats();
        const useElimNar = elimNar.size > 0 && elimNar.size <= 3;
        const v3Probs = window.lastSimV3?.trifectaProbs || null;
        const boatObjById = {};
        arr.forEach(x => { boatObjById[x.boatId] = x; });

        let syncedInFollowers = inFollowers;
        let syncedNonInWinners = nonInWinners;
        let syncedNf = nonIn1Followers;
        let syncedNg = nonIn2Followers;
        let syncedTop6 = [];
        let syncedPatternACombos = [];
        let syncedPatternBCombos = [];

        if (v3Probs) {
          const validTriEntries = Object.entries(v3Probs).filter(([combo, p]) => {
            if (p <= 0) return false;
            if (!useElimNar) return true;
            const [a, b, c] = combo.split("-").map(Number);
            return !elimNar.has(a) && !elimNar.has(b) && !elimNar.has(c);
          });
          const sumV = validTriEntries.reduce((s, [, p]) => s + p, 0) || 1;
          const normEntries = validTriEntries
            .map(([combo, p]) => ({ combo, p: p / sumV, parts: combo.split("-").map(Number) }))
            .sort((a, b) => b.p - a.p);

          const narTicketCount = Math.max(1, Number(document.getElementById("ticketCountSelect")?.value || 6));
          syncedTop6 = normEntries.slice(0, narTicketCount);
          syncedPatternACombos = normEntries.filter(x => x.parts[0] === inObj.boatId).slice(0, narTicketCount);
          syncedPatternBCombos = normEntries.filter(x => x.parts[0] !== inObj.boatId).slice(0, narTicketCount);

          // 1C逃げ時の2・3着相手順を120通り分布から厳密に周辺化
          const inFollowProb = {};
          normEntries.filter(x => x.parts[0] === inObj.boatId).forEach(x => {
            inFollowProb[x.parts[1]] = (inFollowProb[x.parts[1]] || 0) + x.p * 1.4;
            inFollowProb[x.parts[2]] = (inFollowProb[x.parts[2]] || 0) + x.p * 0.85;
          });
          syncedInFollowers = arr
            .filter(x => x.boatId !== inObj.boatId && (!useElimNar || !elimNar.has(x.boatId)))
            .sort((a, b) => (inFollowProb[b.boatId] || 0) - (inFollowProb[a.boatId] || 0));
          if (syncedInFollowers.length < 4) syncedInFollowers = inFollowers;

          // 非イン1着候補順を120通り分布から厳密に周辺化
          const nonInWinProb = {};
          normEntries.filter(x => x.parts[0] !== inObj.boatId).forEach(x => {
            nonInWinProb[x.parts[0]] = (nonInWinProb[x.parts[0]] || 0) + x.p;
          });
          syncedNonInWinners = arr
            .filter(x => x.boatId !== inObj.boatId && (!useElimNar || !elimNar.has(x.boatId)))
            .sort((a, b) => (nonInWinProb[b.boatId] || 0) - (nonInWinProb[a.boatId] || 0));
          if (syncedNonInWinners.length < 2) syncedNonInWinners = nonInWinners;

          const rankFollowersFor = (wBoatId, fallbackList) => {
            const fp = {};
            normEntries.filter(x => x.parts[0] === wBoatId).forEach(x => {
              fp[x.parts[1]] = (fp[x.parts[1]] || 0) + x.p * 1.4;
              fp[x.parts[2]] = (fp[x.parts[2]] || 0) + x.p * 0.85;
            });
            const list = arr
              .filter(x => x.boatId !== wBoatId && (!useElimNar || !elimNar.has(x.boatId)))
              .sort((a, b) => (fp[b.boatId] || 0) - (fp[a.boatId] || 0));
            return list.length >= 3 ? list : fallbackList;
          };
          syncedNf = rankFollowersFor(syncedNonInWinners[0].boatId, nonIn1Followers);
          syncedNg = rankFollowersFor(syncedNonInWinners[1].boatId, nonIn2Followers);
        }

        const nInP1 = syncedInFollowers[0] || inP1;
        const nInP2 = syncedInFollowers[1] || inP2;
        const nInP3 = syncedInFollowers[2] || inP3;
        const nInP4 = syncedInFollowers[3] || inP4;
        const nNonIn1 = syncedNonInWinners[0] || nonIn1;
        const nNonIn2 = syncedNonInWinners[1] || nonIn2;
        const nNf1 = syncedNf[0] || nf1;
        const nNf2 = syncedNf[1] || nf2;
        const nNf3 = syncedNf[2] || nf3;
        const nNg1 = syncedNg[0] || ng1;
        const nNg2 = syncedNg[1] || ng2;

        // 1着最有力軸・対抗筆頭も「自信の6点」と同じ1着確率順で決定
        const sortedByWinV3 = [...arr]
          .filter(x => !useElimNar || !elimNar.has(x.boatId))
          .sort((a, b) => (b.unifiedWinPct || 0) - (a.unifiedWinPct || 0));
        const topUnifiedWinner = sortedByWinV3[0] || (kimariteStats.inEscapePct >= 50 ? inObj : nNonIn1);
        const secondUnifiedAxis = sortedByWinV3[1] || (topUnifiedWinner.boatId === inObj.boatId ? nNonIn1 : inObj);
        const top6SummaryStr = syncedTop6.length
          ? syncedTop6.map(x => `${x.combo}(${(x.p * 100).toFixed(1)}%)`).join(" ／ ")
          : `${inObj.boatId}-${nInP1.boatId}-${nInP2.boatId}`;
        const patAComboStr = syncedPatternACombos.length
          ? syncedPatternACombos.map(x => x.combo).join("・")
          : `${inObj.boatId}-${nInP1.boatId}${nInP2.boatId}-${nInP1.boatId}${nInP2.boatId}${nInP3.boatId}`;
        const patBComboStr = syncedPatternBCombos.length
          ? syncedPatternBCombos.map(x => x.combo).join("・")
          : `${nNonIn1.boatId}-${nNf1.boatId}${nNf2.boatId}-${nNf1.boatId}${nNf2.boatId}${nNf3.boatId}`;
        const mainFormationStr = buildRecommendedFormation(syncedTop6);
        const patAFormationStr = buildRecommendedFormation(syncedPatternACombos);
        const patBFormationStr = buildRecommendedFormation(syncedPatternBCombos);

        const longHtml = `
          <div class="bg-amber-950/40 border-2 border-amber-500/50 rounded-lg p-2.5 space-y-1 mb-2">
            <div class="text-amber-300 font-black flex items-center justify-between">
              <span>🌟 【全データ一本化・最終展開結論（実力×機力×ST×水面×戦術スジ統合）】</span>
              <span class="text-[10px] bg-amber-400 text-slate-950 font-black px-2 py-0.5 rounded">一本化結論</span>
            </div>
            <p>全ファクター（103,857R実測Prior・攻め/道中指数・ST分布・水面環境・予想印/消し）を統合した結果、<strong>1着最有力軸は ${topUnifiedWinner.courseNo}コース ${topUnifiedWinner.boatId}号艇（${topUnifiedWinner.b.name} ／ ${topUnifiedWinner.roleText}・統合1着率 ${(topUnifiedWinner.unifiedWinPct || 0).toFixed(1)}%）</strong>、<strong>対抗筆頭は ${secondUnifiedAxis.courseNo}コース ${secondUnifiedAxis.boatId}号艇（${secondUnifiedAxis.b.name} ／ ${secondUnifiedAxis.roleText}・統合1着率 ${(secondUnifiedAxis.unifiedWinPct || 0).toFixed(1)}%）</strong>と判定しました。${nNonIn1.attackType === "makuri_nosqueeze" ? `特に${nNonIn1.courseNo}コースが<strong>【絞らないまくり(ツケマイ)】</strong>を仕掛ける展開では、内枠の2コース（${c2Obj.boatId}号艇・${c2Obj.b.name}）が懐を差して残る<strong>「${nNonIn1.boatId}-${c2Obj.boatId}」「${c2Obj.boatId}-${nNonIn1.boatId}」</strong>スジが浮上します。` : ""}</p>
            <p class="text-[11px] text-amber-200 font-mono pt-0.5">🎯 <strong>自信の${syncedTop6.length}点（ジャッジと完全同期）</strong>：${top6SummaryStr}</p>
            ${mainFormationStr ? `<p class="text-[11px] text-emerald-300 font-mono">📐 <strong>おすすめフォーメーション</strong>：${mainFormationStr}</p>` : ""}
          </div>
          <div class="space-y-1 border-b border-slate-800 pb-2">
            <div class="text-sky-400 font-bold">① 水面・気象環境 ＆ レースグレード分析</div>
            <p>${venue.name}水面（${venue.desc}）に加え、本日は<strong>${windLabel}・波高${wave}cm・${tideLabel}</strong>のコンディションです。${gradeDesc}</p>
            ${manualNotes.length > 0 ? `<p class="text-pink-300 font-bold">🎯 【手動指定の1M攻め手】 ${manualNotes.join(" ／ ")}</p>` : ""}
          </div>
          <div class="space-y-1 border-b border-slate-800 pb-2">
            <div class="text-amber-300 font-bold flex items-center justify-between">
              <span>🔄 他艇の攻め手に連動した動的相関分析（壁崩壊・センター仕掛け連動）</span>
              <span class="text-[10px] bg-amber-500/20 text-amber-300 px-2 py-0.5 rounded border border-amber-500/40">他艇相関エンジン適用</span>
            </div>
            ${couplingNotes.length > 0
              ? `<ul class="list-disc list-inside space-y-0.5 text-slate-300 text-[11px]">${couplingNotes.map(n => `<li>${n}</li>`).join("")}</ul>`
              : `<p class="text-slate-400 text-[11px]">各艇が想定ST同体で並走しており、極端な壁崩壊や単独凹みはありません。</p>`
            }
          </div>
          <div class="space-y-1 border-b border-slate-800 pb-2">
            <div class="text-emerald-400 font-bold">② コース別の攻め方・決まり手成功率（他艇連動補正後）</div>
            <p>・<strong>1コース（${inObj.boatId}号艇・${inObj.b.name}）</strong>：イン逃げ成功率 <strong>${inObj.effMakuriRate.toFixed(1)}%</strong>（想定ST .${Math.round(inObj.expectedSt * 100).toString().padStart(2, "0")} / 起こし:${deepLabel}）<br>
               ・<strong>2コース（${c2Obj.boatId}号艇・${c2Obj.b.name}）</strong>：<strong>📐差し成功率 ${c2Obj.effSashiRate.toFixed(1)}% ／ 🔥まくり成功率 ${c2Obj.effMakuriRate.toFixed(1)}%</strong> ／ 壁としての逃がし率 ${c2Obj.b.nigashi.toFixed(1)}%<br>
               ・<strong>3コース（${c3Obj.boatId}号艇・${c3Obj.b.name}）</strong>：<strong>🔥まくり率 ${c3Obj.effMakuriRate.toFixed(1)}% ／ ⚡まくり差し率 ${c3Obj.effMsRate.toFixed(1)}% ／ 📐差し率 ${c3Obj.effSashiRate.toFixed(1)}%</strong><br>
               ・<strong>4コース（${c4Obj.boatId}号艇・${c4Obj.b.name}）</strong>：<strong>🔥まくり率 ${c4Obj.effMakuriRate.toFixed(1)}% ／ ⚡まくり差し率 ${c4Obj.effMsRate.toFixed(1)}% ／ ⏳展開待ち連対率 ${c4Obj.effWaitRate.toFixed(1)}%</strong><br>
               ・展示時計トップは<strong>${exBest.boatId}号艇・${exBest.b.name}（${exBest.b.exTime.toFixed(2)}秒）</strong>、モーター2連率トップは<strong>${motorBest.boatId}号艇・${motorBest.b.name}（${motorBest.b.motorBi.toFixed(1)}%）</strong>です。</p>
          </div>
          <div class="bg-sky-950/40 border border-sky-500/40 rounded-lg p-2.5 space-y-1">
            <div class="text-sky-300 font-bold flex items-center justify-between">
              <span>🟦 【パターンA：イン逃げ本線シナリオ】</span>
              <span class="text-[11px] bg-sky-500 text-slate-950 font-black px-2 py-0.5 rounded">成立確率 ${kimariteStats.inEscapePct}%</span>
            </div>
            <p>1コース<strong>${inObj.boatId}号艇（${inObj.b.name}）</strong>が先マイ押し切り。2番手争いは120通り確率上位の<strong>${nInP1.boatId}号艇（${nInP1.b.name} / ${nInP1.roleText}）</strong>と<strong>${nInP2.boatId}号艇（${nInP2.b.name} / ${nInP2.roleText}）</strong>が軸で、3着ヒモに<strong>${nInP3.boatId}号艇（${nInP3.b.name}）・${nInP4.boatId}号艇（${nInP4.b.name}）</strong>を配した<strong>【イン逃げ${syncedPatternACombos.length}点】「${patAComboStr}」</strong>が本線です。${patAFormationStr ? `<br><span class="text-sky-300 font-mono">📐 おすすめフォーメーション：${patAFormationStr}</span>` : ""}</p>
          </div>
          <div class="bg-rose-950/40 border border-rose-500/40 rounded-lg p-2.5 space-y-1">
            <div class="text-rose-300 font-bold flex items-center justify-between">
              <span>🟥 【パターンB：イン逃げ以外（差し・まくり・展開待ち逆転）シナリオ】</span>
              <span class="text-[11px] bg-rose-500 text-white font-black px-2 py-0.5 rounded">成立確率 ${kimariteStats.nonInPct}%</span>
            </div>
            <p>インの${inObj.boatId}号艇が敗れる場合、逆転1着の筆頭は<strong>${nNonIn1.courseNo}コース${nNonIn1.boatId}号艇（${nNonIn1.b.name} / ${nNonIn1.roleText}）</strong>、対抗アタマは<strong>${nNonIn2.courseNo}コース${nNonIn2.boatId}号艇（${nNonIn2.b.name} / ${nNonIn2.roleText}）</strong>。連動スジの<strong>${nNf1.boatId}号艇（${nNf1.b.name}）・${nNf2.boatId}号艇（${nNf2.b.name}）</strong>への<strong>【非イン逆転${syncedPatternBCombos.length}点】「${patBComboStr}」</strong>が勝負目です。${patBFormationStr ? `<br><span class="text-rose-300 font-mono">📐 おすすめフォーメーション：${patBFormationStr}</span>` : ""}</p>
          </div>
        `;
        document.getElementById("aiNarrativeBox").innerHTML = longHtml;

        const nameOf = (id) => (boatsData[id]?.name || `${id}`).split(" ")[0];
        const patternMode = document.getElementById("patternFilterSelect")?.value || "unified";
        const ticketCount = Number(document.getElementById("ticketCountSelect")?.value || 6);
        const budget = Math.max(400, Number(document.getElementById("budgetInput")?.value || 5000));

        let selectedBets = [];
        let betJudgeV3 = null;
        if (window.lastSimV3 && window.lastSimV3.trifectaProbs) {
          const uMarksNow = getUserMarks();
          const elimSet = uMarksNow.elim;
          const elimStatusEl = document.getElementById("elimStatusText");
          if (elimStatusEl) {
            if (elimSet.size >= 4) {
              elimStatusEl.className = "text-[10px] text-amber-300 font-bold";
              elimStatusEl.textContent = "⚠️ 4艇以上を×消しにすると3連単が組めないため、消し設定を一時無効化しています（最大3艇まで）";
            } else if (uMarksNow.hasAny) {
              const parts = [];
              if (uMarksNow.honmei.length) parts.push(`◎${uMarksNow.honmei.join("・")}`);
              if (uMarksNow.taikou.length) parts.push(`○${uMarksNow.taikou.join("・")}`);
              if (uMarksNow.tana.length) parts.push(`▲${uMarksNow.tana.join("・")}`);
              if (uMarksNow.renka.length) parts.push(`△${uMarksNow.renka.join("・")}`);
              const absentOnly = [...(uMarksNow.absent || [])].sort();
              const manualElimOnly = [...elimSet].filter(b => !uMarksNow.absent?.has(b)).sort();
              if (absentOnly.length) parts.push(`🚫欠場:${absentOnly.join("・")}(${6 - absentOnly.length}艇立て・枠詰め補正)`);
              if (manualElimOnly.length) parts.push(`×消し:${manualElimOnly.join("・")}`);
              const modeLbl = uMarksNow.mode === "honmei_1st" ? "◎アタマ固定" : uMarksNow.mode === "honmei_12" ? "◎1・2着軸流し" : "印中心";
              elimStatusEl.className = "text-[10px] text-amber-300 font-bold";
              elimStatusEl.textContent = `🎯 【${modeLbl}】適用中：${parts.join(" ／ ")}（展開・確率・自信の${ticketCount}点へ反映済）`;
            } else {
              elimStatusEl.className = "text-[10px] text-slate-400";
              elimStatusEl.textContent = "印なし（AI全自動モード）。◎○▲△×をつけると、自分の印を中心に展開と買い目を再構成します。";
            }
          }
          const eval120 = OddsEngineV3.evaluateAll120(window.lastSimV3.trifectaProbs, liveOddsMap, inObj.boatId, elimSet);
          renderOddsRangeBets(eval120);
          betJudgeV3 = BetEngineV3.selectBetsAndJudgeKen(eval120, patternMode, ticketCount, window.lastSimV3);
          selectedBets = betJudgeV3.selected;
        } else {
          const inShare = (kimariteStats.inEscapePct || 55) / 100;
          const nonInShare = 1.0 - inShare;
          const scaledA = patternABetsPool.map((b) => ({ ...b, unifiedScore: b.prob * inShare * 1.35 }));
          const scaledB = patternBBetsPool.map((b) => ({ ...b, unifiedScore: b.prob * nonInShare * 1.65 }));
          selectedBets = [...scaledA, ...scaledB].sort((a, b) => b.unifiedScore - a.unifiedScore).slice(0, ticketCount);
        }

        const bets = selectedBets.map(b => ({
          ...b,
          combo: `${b.l1}-${b.l2}-${b.l3}`,
          runners: `${nameOf(b.l1)}→${nameOf(b.l2)}→${nameOf(b.l3)}`
        }));

        latestSimContext = {
          courseEval, inObj, c2Obj, c3Obj, c4Obj, kadoObj, inFollowers, nonInWinners,
          nonIn1, nonIn2, nonIn3, nf1, nf2, nf3, kimariteStats, patternABetsPool, patternBBetsPool,
          selectedBets: bets
        };

        const allocStrategy = document.getElementById("allocStrategySelect")?.value || "prob";
        const weightsForAlloc = bets.map(x => {
          if (allocStrategy === "ev") {
            const evVal = (x.prob / 100) * (x.odds || 10);
            return Math.max(0.1, x.prob * (evVal >= 1.05 ? 1.8 : 0.7));
          } else if (allocStrategy === "equal_return") {
            return 1.0 / Math.max(1.5, x.odds || 10.0);
          }
          return x.prob;
        });
        const totalWeight = weightsForAlloc.reduce((s, w) => s + w, 0) || 1;
        const allocs = weightsForAlloc.map(w => Math.max(100, Math.round(((w / totalWeight) * budget) / 100) * 100));
        let sumAlloc = allocs.reduce((a, b) => a + b, 0);
        let k = 0;
        while (sumAlloc !== budget && k < 200) {
          if (sumAlloc < budget) { allocs[k % allocs.length] += 100; sumAlloc += 100; }
          else if (allocs[allocs.length - 1 - (k % allocs.length)] > 100) {
            allocs[allocs.length - 1 - (k % allocs.length)] -= 100; sumAlloc -= 100;
          }
          k++;
        }

        const recBox = document.getElementById("recommendationsContainer");
        recBox.innerHTML = "";

        const renderBetGroup = (groupTitle, groupBadgeCls, itemsWithIdx) => {
          if (itemsWithIdx.length === 0) return "";
          const rowsHtml = itemsWithIdx.map(({ b, idx }) => {
            const ev = Math.round((b.prob / 100) * b.odds * 100);
            const plus = ev >= 105;
            return `
            <div class="bet-row flex flex-wrap items-center justify-between bg-slate-950 border border-slate-800 px-2.5 py-1.5 rounded-lg text-xs gap-1">
              <div class="flex items-center gap-1.5">
                <span class="text-[10px] font-bold px-1.5 py-0.5 rounded ${b.pattern === "A" ? "bg-sky-950 text-sky-300 border border-sky-700/40" : "bg-rose-950 text-rose-300 border border-rose-700/40"}">${b.type}</span>
                <span class="font-mono font-black text-sm text-white">${b.combo}</span>
                <span class="text-[10px] text-slate-300">(${b.runners})</span>
                <span class="text-[10px] text-slate-400">${b.prob}%</span>
                <span class="text-[9px] font-black px-1.5 py-0.5 rounded ${
                  (idx === 0 && b.prob >= 8) || (b.prob >= 12) ? "bg-amber-400 text-slate-950" :
                  (b.prob >= 7 || (ev >= 120 && b.prob >= 3)) ? "bg-sky-500/25 text-sky-200 border border-sky-400/50" :
                  (b.prob >= 4) ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40" :
                  "bg-slate-800 text-slate-400"
                }">${
                  (idx === 0 && b.prob >= 8) || (b.prob >= 12) ? "★最有力" :
                  (ev >= 120 && b.prob >= 3) ? "⚡高EV勝負" :
                  (b.prob >= 7) ? "◎高自信" :
                  (b.prob >= 4) ? "○対抗" : "△抑え"
                }</span>
                
              </div>
              <div class="flex items-center gap-1.5">
                <span class="text-[10px] text-slate-400">オッズ</span>
                <input type="number" step="0.1" value="${b.odds}" onchange="updateEv(${idx},${b.prob},this.value,'${b.combo}',true)" oninput="updateEv(${idx},${b.prob},this.value,'${b.combo}',false)" class="w-14 text-right font-mono text-amber-200 font-bold" />
                <span id="ev_badge_${idx}" class="text-[10px] font-bold px-1.5 py-0.5 rounded ${plus ? "bg-amber-500 text-slate-950" : "bg-slate-800 text-slate-400"}">EV ${ev}%${plus ? " ★" : ""}</span>
              </div>
            </div>`;
          }).join("");

          return `
          <div class="space-y-1">
            <div class="text-[11px] font-bold ${groupBadgeCls} px-2 py-0.5 rounded">${groupTitle}</div>
            <div class="space-y-1">${rowsHtml}</div>
          </div>`;
        };

        const groupA = bets.map((b, idx) => ({ b, idx })).filter(x => x.b.pattern === "A");
        const groupB = bets.map((b, idx) => ({ b, idx })).filter(x => x.b.pattern === "B");
        const allUnifiedGroup = bets.map((b, idx) => ({ b, idx }));

        const kenBannerHtml = betJudgeV3
          ? `<div class="mb-2 px-2.5 py-1.5 rounded-lg border text-[11px] font-bold flex items-center justify-between gap-2 ${betJudgeV3.isKen ? "bg-amber-950/70 border-amber-500 text-amber-200" : "bg-emerald-950/50 border-emerald-500/50 text-emerald-200"}">
               <span>${betJudgeV3.isKen ? "⏸️ 見（ケン）推奨" : "🎯 勝負判定"}：${betJudgeV3.kenReason}</span>
             </div>`
          : "";

        if (patternMode === "unified") {
          recBox.innerHTML = kenBannerHtml + renderBetGroup(
            `🌟 Phase 3 120通り確率統合・推奨買い目（全${bets.length}点 ／ イン逃げ${kimariteStats.inEscapePct}%・非イン逆転${kimariteStats.nonInPct}%）`,
            "bg-amber-950/80 text-amber-300 border border-amber-500/50",
            allUnifiedGroup
          );
        } else {
          recBox.innerHTML = kenBannerHtml +
            renderBetGroup(`🟦 パターンA：イン逃げ予想（${groupA.length}点 ／ 1C${inObj.boatId}号艇・${inObj.b.name}）`, "bg-sky-950/80 text-sky-300 border border-sky-600/40", groupA) +
            renderBetGroup(`🟥 パターンB：イン逃げ以外予想（${groupB.length}点 ／ ${nonIn1.boatId}号艇・${nonIn2.boatId}号艇）`, "bg-rose-950/80 text-rose-300 border border-rose-600/40", groupB);
        }

        // Phase 3: 振り返りツール連携用スナップショット保存（ハズレ理由自動分析用）
        try {
          const topWinObj = [...arr].sort((a, b) => (b.unifiedWinPct || 0) - (a.unifiedWinPct || 0))[0];
          safeSetStorage("BOATRACE_LAST_PREDICTION", JSON.stringify({
            venue: venue.name,
            raceNo: String(raceNo),
            inEscapePct: kimariteStats.inEscapePct,
            topWinBoatId: topWinObj?.boatId || 1,
            topExBoatId: exBest?.boatId || 1,
            topScenario: window.lastSimV3?.scenarioRanking?.[0]?.id || "nige",
            confidenceRank: window.lastSimV3?.confidence?.rank || "B",
            confidenceScore: window.lastSimV3?.confidence?.score || 50,
            topCombos: bets.slice(0, 6).map(x => x.combo),
            savedAt: new Date().toISOString()
          }));
        } catch (e) {}

        const aCombos = groupA.map(x => `${x.b.combo} (${x.b.runners} / 確率${Number(x.b.prob).toFixed(1)}%)`).join("\n  ・");
        const bCombos = groupB.map(x => `${x.b.combo} (${x.b.runners} / 確率${Number(x.b.prob).toFixed(1)}%)`).join("\n  ・");
        const manualLine = manualNotes.length > 0 ? `・手動指定戦法: ${manualNotes.join(" / ")}` : `・1M攻め手判定: 差し勢[${sashiNames}] ／ 展開待ち勢[${waitNames}]`;
        const g1ReportLine = g1Active ? `🏆${raceGrade}限定データ適用` : "";

        const pubConf = window.lastSimV3?.confidence || { rank: "B", score: 50, stars: "★★★☆☆", targetBoatId: inObj.boatId, targetScenarioLabel: "イン逃げ", topCombos: [], recommendedFormation: "" };
        const pubScenarios = (window.lastSimV3?.scenarioRanking || []).slice(0, 2);
        const pubMarks = getUserMarks();
        const markSymMap = { honmei: "◎", taikou: "○", tana: "▲", renka: "△", elim: "×", absent: "欠" };
        const markSummaryParts = [];
        for (let mb = 1; mb <= 6; mb++) {
          const mv = pubMarks.marks[mb];
          if (mv && markSymMap[mv]) {
            const bName = (boatsData[mb]?.name || `${mb}`).split(" ")[0];
            markSummaryParts.push(`${markSymMap[mv]}${mb}${bName}`);
          }
        }
        const markLine = markSummaryParts.length > 0 ? `印：${markSummaryParts.join(" ")}` : "";

        const mainFormStr = pubConf.recommendedFormation || buildRecommendedFormation(bets.map(x => x.combo));
        const gradeDisp = raceGrade === "ippan" ? "一般" : raceGrade;
        const condFlags = [
          document.getElementById("stabilizerPlate")?.checked ? "安定板" : "",
          document.getElementById("shortenedLaps")?.checked ? "2周戦" : "",
          pubMarks.absent.size > 0 ? `欠場:${[...pubMarks.absent].join(",")}` : ""
        ].filter(Boolean).join("・");

        const shortName = (obj) => (obj?.b?.name || `${obj?.boatId || ""}`).split(" ")[0];
        const topAxis = topUnifiedWinner || inObj;

        // 1マーク展開の分かりやすい自然文ジェネレーター（note用・X用）
        const activeArr = arr.filter(x => !x.isAbsent && !pubMarks.absent.has(x.boatId));
        const fastestStObj = [...activeArr].sort((a, b) => (a.expectedSt || 0.15) - (b.expectedSt || 0.15))[0] || inObj;
        const slowestInObj = [inObj, c2Obj].filter(x => x && !x.isAbsent).sort((a, b) => (b.expectedSt || 0.15) - (a.expectedSt || 0.15))[0];
        const fmtSt = (v) => `.${Math.round((v || 0.15) * 100).toString().padStart(2, "0")}`;

        // スリット描写
        let slitSentence = "";
        const stSpread = Math.abs((fastestStObj.expectedSt || 0.15) - (inObj.expectedSt || 0.15));
        if (fastestStObj.boatId === inObj.boatId && stSpread >= 0.015) {
          slitSentence = `スリットは1号艇・${shortName(inObj)}(${fmtSt(inObj.expectedSt)})が踏み込み、内から主導権を握る隊形。`;
        } else if (fastestStObj.boatId !== inObj.boatId && stSpread >= 0.015) {
          slitSentence = `スリットは${fastestStObj.courseNo}C${fastestStObj.boatId}号艇・${shortName(fastestStObj)}(${fmtSt(fastestStObj.expectedSt)})が覗き、内枠へプレッシャーをかける隊形。`;
        } else {
          slitSentence = `スリットは横一線に近く、${kadoCourse}Cカドの${kadoObj.boatId}号艇・${shortName(kadoObj)}の出方がカギ。`;
        }

        // 気象・壁のニュアンス
        const wallStrong = (c2Obj?.b?.nigashi || 50) >= 52 && !c2Obj.isAbsent;
        const wallPhrase = wallStrong
          ? `${c2Obj.boatId}号艇がしっかり壁になり`
          : `${c2Obj.boatId}号艇の壁がやや甘く`;
        const windHint = (windLabel && windLabel.includes("向かい") && wave >= 3)
          ? "向かい風と波でインが流れやすく、"
          : (windLabel && windLabel.includes("追い") && wave >= 3)
            ? "追い風で1マークの差しが効きやすく、"
            : "";

        // 攻め艇の戦法表現
        const atkRole = (nonIn1.roleText || "").includes("まくり差し")
          ? "まくり差し"
          : (nonIn1.roleText || "").includes("差し")
            ? "差し"
            : "まくり";

        // 1M展開ストーリー（note用：3文で情景が浮かぶ）
        let m1StoryFull = "";
        let m1StoryShort = "";
        if (kimariteStats.inEscapePct >= 58) {
          m1StoryFull = [
            slitSentence,
            `${wallPhrase}、1号艇・${shortName(inObj)}が落ち着いて1マークを先マイすればイン逃げが本線。追走は${inP1.boatId}号艇・${shortName(inP1)}と${inP2.boatId}号艇・${shortName(inP2)}が中心。`,
            `逆転があるなら${windHint}${nonIn1.courseNo}C${nonIn1.boatId}号艇・${shortName(nonIn1)}の${atkRole}から、空いた懐を${nf1.boatId}・${nf2.boatId}号艇が突く形。`
          ].join("\n");
          m1StoryShort = `1号艇が${c2Obj.boatId}号艇を壁に先マイすれば逃げ濃厚。${nonIn1.boatId}号艇の${atkRole}が決まれば${nf1.boatId}・${nf2.boatId}号艇浮上まで。`;
        } else if (kimariteStats.inEscapePct >= 42) {
          m1StoryFull = [
            slitSentence,
            `${windHint}${wallPhrase}、1号艇・${shortName(inObj)}の先マイに対して${nonIn1.courseNo}C${nonIn1.boatId}号艇・${shortName(nonIn1)}が${atkRole}で迫る五分の攻防。`,
            `逃げ切れば${inP1.boatId}・${inP2.boatId}号艇が相手、攻めが決まれば展開を突く${nf1.boatId}・${nf2.boatId}号艇まで連動する流れ。`
          ].join("\n");
          m1StoryShort = `1号艇の先マイに${nonIn1.boatId}号艇が${atkRole}で迫る攻防。逃げなら${inP1.boatId}・${inP2.boatId}、攻め決まれば${nf1.boatId}・${nf2.boatId}連動。`;
        } else {
          m1StoryFull = [
            slitSentence,
            `${windHint}${nonIn1.courseNo}C${nonIn1.boatId}号艇・${shortName(nonIn1)}が一気に${atkRole}を仕掛け、1号艇・${shortName(inObj)}が引き波に飲まれる波乱シナリオが有力。`,
            `攻めに乗って${nf1.boatId}号艇・${shortName(nf1)}と${nf2.boatId}号艇・${shortName(nf2)}が連動し、イン残しは${inObj.boatId}-${inP1.boatId}の抑えまで。`
          ].join("\n");
          m1StoryShort = `${nonIn1.boatId}号艇の${atkRole}から波乱気配。展開を突く${nf1.boatId}・${nf2.boatId}号艇の連動が本線、1号艇残しは抑え。`;
        }

        // オッズ3レンジ（1行でスッキリ）
        const rData = window.lastOddsRangeBets;
        const rangeShortLines = [];
        if (rData && Array.isArray(rData.ranges)) {
          rData.ranges.forEach(r => {
            if (r.picked && r.picked.length > 0) {
              const fStr = r.formation || r.picked.slice(0, 3).map(x => x.combo).join("/");
              rangeShortLines.push(`${r.title}：${fStr}（合成${r.synthOdds}倍）`);
            }
          });
        }

        // トーン別（シンプル＆短文）
        const tone = document.getElementById("reportToneSelect")?.value || "student";
        const toneDict = {
          student: {
            head: `🎓 ${venue.name}${raceNo}R【自信度${pubConf.rank}】`,
            cta: `厳選${bets.length}点＆フォーメーションはnote👇`,
            closing: `⏰ ${venue.name}${raceNo}R 締切直前`,
          },
          hype: {
            head: `🔥 ${venue.name}${raceNo}R 勝負！【自信度${pubConf.rank}】`,
            cta: `勝負の${bets.length}点はこちら👇`,
            closing: `🚨 ${venue.name}${raceNo}R 締切5分前`,
          },
          analyst: {
            head: `🔬 ${venue.name}${raceNo}R（自信度${pubConf.rank}/${pubConf.score}pt）`,
            cta: `確率・EV解析＆${bets.length}点はnote👇`,
            closing: `📊 ${venue.name}${raceNo}R 直前EV速報`,
          }
        }[tone] || {};

        // 自動ハッシュタグ（最小限＋コピー用）
        const tagSet = new Set(["#ボートレース", `#${venue.name}競艇`, "#競艇予想", "#ぼーとだいがくせい"]);
        if (raceGrade !== "ippan") tagSet.add(`#${raceGrade}`);
        const autoHashtags = Array.from(tagSet).join(" ");
        const compactTags = `#ボートレース #${venue.name}競艇`;

        // note タイトル案3選（簡潔・キャッチー）
        const topScLabel = pubScenarios[0]?.label || pubConf.targetScenarioLabel || "イン逃げ";
        const noteTitles = [
          { badge: "👑 王道", text: `【自信度${pubConf.rank}】${venue.name}${raceNo}R｜${topAxis.boatId}号艇${shortName(topAxis)}中心の厳選${bets.length}点` },
          { badge: "⚡ 展開", text: `${venue.name}${raceNo}R｜「${topScLabel}」から絞る推奨フォーメーション${bets.length}点` },
          { badge: "💎 穴・レンジ", text: `${venue.name}${raceNo}R｜本命〜万舟3レンジ別フォーメーション予想` }
        ];

        // 1. note無料パート（要点だけスッキリ）
        const freePartText = [
          `${toneDict.head}（${gradeDisp}）`,
          `・水面：${windLabel}／波${wave}cm${condFlags ? "（" + condFlags + "）" : ""}`,
          `・進入：${arr.map(x => x.boatId).join("-")}（${kadoCourse}Cカド）`,
          `・展示1番：${exBest.boatId}号艇 ${shortName(exBest)}(${exBest.b.exTime.toFixed(2)}) ／ 機力1位：${motorBest.boatId}号艇(${motorBest.b.motorBi.toFixed(1)}%)`,
          `・展開：イン逃げ${kimariteStats.inEscapePct}% vs 非イン${kimariteStats.nonInPct}%`,
          markLine ? `・${markLine}` : "",
          g1ReportLine ? `・${g1ReportLine}` : "",
          ``,
          `▼ 有料エリア：1M展開ストーリー・推奨フォーメーション・厳選${bets.length}点・3レンジ買い目`
        ].filter(Boolean).join("\n");

        // 2. note有料パート（分かりやすい1M展開ストーリー＋買い目）
        const conciseBets = bets.map(x => `・${x.combo}（${Number(x.prob).toFixed(1)}%${liveOddsMap[x.combo] ? "／" + liveOddsMap[x.combo].toFixed(1) + "倍" : ""}）`).join("\n");
        const paidPartText = [
          `■ 1マークの展開イメージ`,
          m1StoryFull,
          ``,
          `■ 厳選買い目（${bets.length}点）`,
          `📐 推奨フォーメーション：${mainFormStr}`,
          conciseBets,
          rangeShortLines.length ? `\n■ オッズ3レンジ別\n${rangeShortLines.join("\n")}` : "",
          ``,
          `※舟券購入は自己責任でお願いします。`,
          `X: @Boatrace__daisu ｜ note.com/boatrace__daisu`
        ].filter(x => x !== "").join("\n");

        // 3. X note誘導（1Mの展開1文入り・140字以内）
        const xPromoText = [
          toneDict.head,
          m1StoryShort,
          ``,
          toneDict.cta,
          `https://note.com/boatrace__daisu`,
          compactTags
        ].join("\n");

        // 4. X 無料先出し・買い目公開（1M展開＋フォーメーション＋買い目・140字以内）
        const shortCombos = bets.slice(0, 6).map(x => x.combo).join(" / ");
        const xFreeText = [
          toneDict.head,
          m1StoryShort,
          `📐 ${mainFormStr}`,
          `🎯 ${shortCombos}${bets.length > 6 ? ` 他${bets.length - 6}点` : ""}`,
          compactTags
        ].join("\n");

        // 5. X 3連ツリー（各ポスト140字以内・2/3に分かりやすい1M展開ストーリー）
        const thread1 = [
          `(1/3) ${toneDict.head}`,
          `水面：${windLabel}・波${wave}cm${condFlags ? "（" + condFlags + "）" : ""}`,
          `展示1番：${exBest.boatId}号艇 ${shortName(exBest)}(${exBest.b.exTime.toFixed(2)})`,
          `逃げ${kimariteStats.inEscapePct}% vs 非イン${kimariteStats.nonInPct}%`,
          `👇1M展開と買い目`
        ].join("\n");

        const thread2 = [
          `(2/3) 1マークの展開`,
          m1StoryFull,
          `👇厳選${bets.length}点`
        ].join("\n");

        const thread3 = [
          `(3/3) 結論（${bets.length}点）`,
          `📐 ${mainFormStr}`,
          `🎯 ${shortCombos}${bets.length > 6 ? ` 他${bets.length - 6}点` : ""}`,
          `https://note.com/boatrace__daisu`,
          compactTags
        ].join("\n");

        const xThreadCombined = `${thread1}\n\n---\n\n${thread2}\n\n---\n\n${thread3}`;

        // 6. X オッズ3レンジ別（140字以内）
        const xRangeText = [
          `💎 ${venue.name}${raceNo}R｜3レンジ推奨`,
          ...(rangeShortLines.length ? rangeShortLines : [`📐 ${mainFormStr}`]),
          compactTags
        ].join("\n");

        // 7. X 締切直前・追いリプ（140字以内）
        const bestEv = pubConf.bestEvItem;
        const xClosingText = [
          toneDict.closing,
          bestEv
            ? `🔥 妙味目：${bestEv.combo}（EV${bestEv.ev}%）`
            : `🔥 本命：${bets[0]?.combo || "1-2-3"}（${Number(bets[0]?.prob || 0).toFixed(1)}%）`,
          `📐 ${mainFormStr}`,
          `展示1番：${exBest.boatId}号艇(${exBest.b.exTime.toFixed(2)})`,
          compactTags
        ].join("\n");

        const fullPaywallText = `${freePartText}\n\n--- 🔒 ここから有料エリア ---\n\n${paidPartText}`;
        const fullCombinedText = `${freePartText.split("▼ 有料エリア")[0].trim()}\n\n${paidPartText}`;

        latestReportParts = {
          free: freePartText,
          paid: paidPartText,
          full: fullCombinedText,
          paywall: fullPaywallText,
          x_promo: xPromoText,
          x_free: xFreeText,
          x_thread: xThreadCombined,
          x_thread_list: [thread1, thread2, thread3],
          x_range_hit: xRangeText,
          x_closing: xClosingText,
          titles: noteTitles,
          hashtags: autoHashtags,
          cardContext: {
            venueName: venue.name,
            raceNo,
            gradeDisp,
            windLabel,
            wave,
            condFlags,
            conf: pubConf,
            arr,
            inEscapePct: kimariteStats.inEscapePct,
            nonInPct: kimariteStats.nonInPct,
            scenarios: pubScenarios,
            bets,
            mainFormStr,
            marks: pubMarks.marks,
            ranges: rData?.ranges || []
          }
        };

        renderPublishStudioUI();
      }

      function parseUserBetsString(rawStr) {
        if (!rawStr) return [];
        const tokens = rawStr.replace(/、|，|\n|\r|\t/g, ",").split(/[,\s]+/).map(s => s.trim()).filter(Boolean);
        const comboSet = new Set();
        const expandDigits = (part) => {
          if (part === "全" || part === "9" || part.toUpperCase() === "ALL") return [1, 2, 3, 4, 5, 6];
          return [...part.matchAll(/[1-6]/g)].map(m => Number(m[0]));
        };
        tokens.forEach(tok => {
          const parts = tok.split(/[-=→>]/);
          if (parts.length === 3) {
            const p1 = expandDigits(parts[0]), p2 = expandDigits(parts[1]), p3 = expandDigits(parts[2]);
            p1.forEach(a => p2.forEach(b => p3.forEach(c => {
              if (a !== b && b !== c && a !== c) comboSet.add(`${a}-${b}-${c}`);
            })));
          } else if (/^[1-6]{3}$/.test(tok)) {
            const a = Number(tok[0]), b = Number(tok[1]), c = Number(tok[2]);
            if (a !== b && b !== c && a !== c) comboSet.add(`${a}-${b}-${c}`);
          }
        });
        return Array.from(comboSet);
      }

      function addPresetUserFormation(str) {
        const el = document.getElementById("userBetsInput");
        if (el) { el.value = str; evaluateUserPredictions(); }
      }

      function insertScenarioTemplate(tplType) {
        const el = document.getElementById("userScenarioMemo");
        if (!el || !latestSimContext) return;
        const { inObj, c2Obj, kadoObj, nonIn1, nf1, inFollowers } = latestSimContext;
        if (tplType === "in_escape") {
          el.value = `1コース${inObj.boatId}号艇(${inObj.b.name})がスタート互角から1マークを先マイ押し切り。2コース${c2Obj.boatId}号艇(${c2Obj.b.name})の差し追走と、外から握って回る${inFollowers[1].boatId}号艇(${inFollowers[1].b.name})を連対軸にしたイン逃げ本線シナリオ。`;
        } else if (tplType === "kado_makuri") {
          el.value = `${kadoObj.courseNo}コースカドの${kadoObj.boatId}号艇(${kadoObj.b.name})がスリットから覗いて1Mまくり敢行！内枠が引き波にハマる展開を突き、外隣からまくり差し連動する${nf1.boatId}号艇(${nf1.b.name})と最内展開待ち勢への高配当スジを狙い撃つ。`;
        } else if (tplType === "sashi_wait") {
          el.value = `1マークで1号艇(${inObj.b.name})とセンター攻め艇(${nonIn1.boatId}号艇)がやり合って外へ流れる展開を想定。ブイ際を冷静に差し抜ける${c2Obj.boatId}号艇・展開待ちから浮上する${nf1.boatId}号艇を軸にイン残しまでケア。`;
        }
        evaluateUserPredictions();
      }

      function applyUserScenarioToReport() {
        const memo = (document.getElementById("userScenarioMemo")?.value || "").trim();
        const rawBets = document.getElementById("userBetsInput")?.value || "";
        const userCombos = parseUserBetsString(rawBets);
        if (!memo && userCombos.length === 0) return;
        const nameOf = (id) => (boatsData[id]?.name || `${id}`).split(" ")[0];
        const formattedUserBets = userCombos.map(c => {
          const [a, b, d] = c.split("-").map(Number);
          const od = liveOddsMap[c] ? ` (${liveOddsMap[c].toFixed(1)}倍)` : "";
          return `${c} (${nameOf(a)}→${nameOf(b)}→${nameOf(d)})${od}`;
        }).join("\n  ・");

        const customPaidSection = [
          `■ 3. 1マークの攻防（✍️ ぼーとだいがくせいの勝負展開シナリオ）`,
          memo || "スリット隊形と1マークのスジ連動から算出した勝負シナリオです。",
          ``,
          `🎯 4. 推奨3連単買い目（計${userCombos.length}点）`,
          `  ・${formattedUserBets || "買い目未入力"}`,
          `※直前オッズでEV(期待値)105%以上の目を厚めに推奨。舟券の購入は自己責任でお楽しみください。`,
          `🎓 ぼーとだいがくせい｜X: https://x.com/Boatrace__daisu ｜ note: https://note.com/boatrace__daisu`,
          `━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━`
        ].join("\n");

        latestReportParts.paid = customPaidSection;
        latestReportParts.paywall = `${latestReportParts.free}\n\n--- 🔒 ここから先は有料エリア（noteの有料ラインをここに設定） ---\n\n${customPaidSection}`;
        latestReportParts.full = `${latestReportParts.free.split("▼ ここから先の有料パートでは")[0].trim()}\n\n${customPaidSection}`;

        const reportFmt = document.getElementById("reportFormatSelect")?.value || "note_paywall";
        const outEl = document.getElementById("noteReportTextarea");
        if (outEl) outEl.value = reportFmt === "note_paywall" ? latestReportParts.paywall : (reportFmt === "x_promo" ? latestReportParts.x_promo : latestReportParts.full);
        if (typeof updateXCharCounter === "function") updateXCharCounter();
        const toast = document.getElementById("copyNoteToast");
        if (toast) {
          toast.textContent = "✅ あなたが書いたシナリオと入力買い目を、下のnote/Xレポートに反映しました！";
          toast.classList.remove("hidden");
          setTimeout(() => toast.classList.add("hidden"), 3000);
        }
      }

      function clearUserBetsInput() {
        const el = document.getElementById("userBetsInput");
        if (el) { el.value = ""; evaluateUserPredictions(); }
      }

      function loadAiBetsToUserInput() {
        if (!latestSimContext || !latestSimContext.selectedBets) return;
        const el = document.getElementById("userBetsInput");
        if (el) { el.value = latestSimContext.selectedBets.map(b => b.combo).join(", "); evaluateUserPredictions(); }
      }

      function evaluateUserPredictions() {
        const box = document.getElementById("userEvalResultBox");
        if (!box || !latestSimContext) return;
        const rawInput = document.getElementById("userBetsInput")?.value || "";
        const userCombos = parseUserBetsString(rawInput);
        const userScenario = document.getElementById("userScenarioSelect")?.value || "auto";

        if (userCombos.length === 0) {
          box.innerHTML = `<div class="text-xs text-slate-400 bg-slate-950/60 border border-slate-800 rounded p-2.5">💡 上の入力欄にあなたの買い目（例: <code>1-2-3, 1-2-4</code> や <code>1-23-2345</code>）を入力すると、AIが100点満点で展開整合性・スジ・死角（抜け目）を診断します。</div>`;
          return;
        }

        const { courseEval, inObj, c2Obj, c3Obj, c4Obj, nonIn1, inFollowers, patternABetsPool, patternBBetsPool } = latestSimContext;
        const boatToCourse = {};
        Object.values(courseEval).forEach(obj => { boatToCourse[obj.boatId] = obj; });
        const allAiMap = {};
        [...patternABetsPool, ...patternBBetsPool].forEach(b => { allAiMap[`${b.l1}-${b.l2}-${b.l3}`] = b; });
        const nameOf = (id) => (boatsData[id]?.name || `${id}`).split(" ")[0];

        let sumFitScore = 0, sumProb = 0, inCount = 0, nonInCount = 0;
        const headBoatsSet = new Set();
        const secondBoatsByHead = {};

        const evaluatedItems = userCombos.map(combo => {
          const [b1, b2, b3] = combo.split("-").map(Number);
          const o1 = boatToCourse[b1], o2 = boatToCourse[b2], o3 = boatToCourse[b3];
          headBoatsSet.add(b1);
          if (!secondBoatsByHead[b1]) secondBoatsByHead[b1] = new Set();
          secondBoatsByHead[b1].add(b2);
          if (o1.courseNo === 1) inCount++; else nonInCount++;

          const aiHit = allAiMap[combo];
          let sujiBadge = "□ 標準連動", sujiCls = "bg-slate-800 text-slate-300", itemScore = 60, sujiComment = "";

          if (o1.courseNo === 1) {
            const fRank2 = inFollowers.findIndex(x => x.boatId === b2);
            const fRank3 = inFollowers.findIndex(x => x.boatId === b3);
            if (fRank2 <= 1 && fRank3 <= 2) {
              sujiBadge = "◎ 王道イン鉄板スジ"; sujiCls = "bg-sky-950 text-sky-300 border border-sky-600/40"; itemScore = 92;
              sujiComment = `イン先マイから連対上位(${nameOf(b2)}・${nameOf(b3)})の王道本線`;
            } else if (o2.attackType === "tenkaimachi" || o3.attackType === "tenkaimachi") {
              sujiBadge = "⏳ イン＋展開待ち好妙味"; sujiCls = "bg-purple-950 text-purple-300 border border-purple-600/40"; itemScore = 85;
              sujiComment = `1Mもつれを最内展開待ちで拾う高配当スジ`;
            } else if (o2.attackType === "hekomi") {
              sujiBadge = "⚠️ 壁崩壊・2着凹み懸念"; sujiCls = "bg-rose-950 text-rose-300 border border-rose-600/40"; itemScore = 45;
              sujiComment = `${b2}号艇はスリット劣勢・被弾懸念があり2着軸にはリスク大`;
            } else {
              sujiBadge = "○ イン逃げ押さえ"; sujiCls = "bg-slate-800 text-sky-200"; itemScore = 74;
              sujiComment = `イン逃げ時のヒモ穴ケア`;
            }
          } else {
            if (o1.attackType === "makuri") {
              if (o2.courseNo === o1.courseNo + 1 || o2.attackType === "tenkaimachi") {
                sujiBadge = "🔥 まくり×外連動 絶好スジ"; sujiCls = "bg-amber-500/20 text-amber-300 border border-amber-500/50"; itemScore = 94;
                sujiComment = `${o1.courseNo}Cまくり(${o1.effMakuriRate.toFixed(1)}%)から外隣・展開待ちが連動する黄金スジ！`;
              } else if (o2.courseNo < o1.courseNo) {
                sujiBadge = "⚠️ まくり被弾・逆スジ注意"; sujiCls = "bg-rose-950 text-rose-300 border border-rose-600/40"; itemScore = 52;
                sujiComment = `${b1}号艇がまくると内側の${b2}号艇は引き波に沈みやすく、まくり差しなら成立`;
              } else {
                sujiBadge = "○ まくり一撃目"; sujiCls = "bg-slate-800 text-amber-200"; itemScore = 76;
                sujiComment = `${o1.courseNo}Cまくり突破からの連対構成`;
              }
            } else if (o1.attackType === "makuri_nosqueeze") {
              if (o2.courseNo === 2 || (o2.courseNo > 2 && o2.courseNo < o1.courseNo)) {
                sujiBadge = "🌊 絞らない捲×内差 絶好スジ"; sujiCls = "bg-cyan-950 text-cyan-300 border border-cyan-500/50"; itemScore = 93;
                sujiComment = `絞らないツケマイで内枠(${nameOf(b2)})が潰されず差し残す王道スジ！`;
              } else {
                sujiBadge = "○ ツケマイ一撃目"; sujiCls = "bg-slate-800 text-cyan-200"; itemScore = 76;
                sujiComment = `外全速ツケマイ突破からの連対構成`;
              }
            } else if (o1.attackType === "sashi" || o1.attackType === "makurisashi") {
              if (o2.courseNo === 1) {
                sujiBadge = "📐 差し×イン残し 王道スジ"; sujiCls = "bg-emerald-950 text-emerald-300 border border-emerald-600/40"; itemScore = 91;
                sujiComment = `${o1.courseNo}Cの${o1.attackType === "sashi" ? "差し" : "まくり差し"}が決まり1コースが残る鉄板スジ！`;
              } else {
                sujiBadge = "⚡ センター攻め連動"; sujiCls = "bg-slate-800 text-emerald-200"; itemScore = 79;
                sujiComment = `差し・まくり差しからの波乱連動目`;
              }
            } else {
              sujiBadge = "⏳ 展開待ち一撃大穴"; sujiCls = "bg-purple-950 text-purple-300 border border-purple-600/40"; itemScore = 75;
              sujiComment = `1M激戦の隙を突く展開待ち高配当狙い`;
            }
          }

          const estProb = aiHit ? aiHit.prob : Math.max(0.4, Math.round(((o1.firstScore / 220) * (o2.placeScore / 180) * (o3.placeScore / 190) * 6.5) * 10) / 10);
          sumFitScore += itemScore;
          sumProb += estProb;
          const itemOdds = liveOddsMap[combo] || (aiHit ? aiHit.odds : Math.round((100 / Math.max(0.8, estProb)) * 0.75 * 10) / 10);
          const itemEv = Math.round((estProb / 100) * itemOdds * 100);
          return { combo, runners: `${nameOf(b1)}→${nameOf(b2)}→${nameOf(b3)}`, estProb, itemOdds, itemEv, sujiBadge, sujiCls, itemScore, sujiComment, isAiRecommended: Boolean(aiHit) };
        });

        const avgFit = sumFitScore / evaluatedItems.length;
        const coverageBonus = Math.min(15, sumProb * 0.32);
        const countPenalty = evaluatedItems.length > 16 ? (evaluatedItems.length - 16) * 1.5 : 0;
        const totalScore = Math.max(35, Math.min(99, Math.round(avgFit * 0.85 + coverageBonus - countPenalty)));
        const gradeRank = totalScore >= 88 ? "S" : totalScore >= 78 ? "A" : totalScore >= 66 ? "B" : "C";
        const rankColor = gradeRank === "S" ? "bg-amber-400 text-slate-950" : gradeRank === "A" ? "bg-sky-400 text-slate-950" : gradeRank === "B" ? "bg-emerald-400 text-slate-950" : "bg-slate-700 text-white";

        const advices = [];
        headBoatsSet.forEach(hBoat => {
          const hObj = boatToCourse[hBoat];
          if (!hObj) return;
          const secs = secondBoatsByHead[hBoat] || new Set();
          if (hObj.courseNo === 1) {
            if (!secs.has(inFollowers[0].boatId)) {
              advices.push(`⚠️ <strong>【イン逃げの抜け目警告】</strong> 1コース${hBoat}号艇のアタマを買っていますが、連対スコア1位の<strong>${inFollowers[0].boatId}号艇（${inFollowers[0].b.name}・${inFollowers[0].roleText}）</strong>が2着から抜けています。「<strong>${hBoat}-${inFollowers[0].boatId}-${inFollowers[1].boatId}</strong>」の追加を強く推奨します。`);
            }
          } else if (hObj.attackType === "makuri" && hObj.courseNo < 6) {
            const outNeighbor = courseEval[hObj.courseNo + 1];
            if (outNeighbor && !secs.has(outNeighbor.boatId)) {
              advices.push(`🔥 <strong>【まくりスジの死角警告】</strong> ${hObj.courseNo}コース${hBoat}号艇（${hObj.b.name}）のまくり（まくり率${hObj.effMakuriRate.toFixed(1)}%）を狙っていますが、まくった際に一番展開が向く外隣<strong>${outNeighbor.courseNo}コース${outNeighbor.boatId}号艇（${outNeighbor.b.name}）</strong>が2着に入っていません！スジ舟券の鉄則として「<strong>${hBoat}-${outNeighbor.boatId}</strong>」ラインは必見です。`);
            }
          } else if ((hObj.attackType === "sashi" || hObj.attackType === "makurisashi") && !secs.has(inObj.boatId)) {
            advices.push(`📐 <strong>【差し・イン残しの死角警告】</strong> ${hObj.courseNo}コース${hBoat}号艇の差し/まくり差し1着を狙っていますが、差された1コース<strong>${inObj.boatId}号艇（${inObj.b.name}）の2着残り（「${hBoat}-${inObj.boatId}」スジ）</strong>が抜けています。`);
          }
        });

        if (userScenario === "c2_sashi" && c2Obj.effSashiRate < 10.0) {
          advices.push(`💡 <strong>【2コース差し率チェック】</strong> 2コース差しを想定されていますが、本日の風・水面補正後の2コース差し成功率は<strong>${c2Obj.effSashiRate.toFixed(1)}%</strong>とやや低めです。3・4コースの攻め（${nonIn1.boatId}号艇）も併せて押さえると安定します。`);
        }
        if (userScenario === "c2_makuri" && c2Obj.effMakuriRate >= 6.0) {
          advices.push(`🔥 <strong>【2コースジカまくり妙味】</strong> 2コース${c2Obj.boatId}号艇のまくり率は<strong>${c2Obj.effMakuriRate.toFixed(1)}%</strong>。2コースがまくると1コースが引き波に沈み、3コース<strong>${c3Obj.boatId}号艇</strong>・4コース<strong>${c4Obj.boatId}号艇</strong>の差し連動（${c2Obj.boatId}-${c3Obj.boatId}-${c4Obj.boatId}）が特大万舟スジになります！`);
        }
        const memoText = (document.getElementById("userScenarioMemo")?.value || "").trim();
        if (memoText) {
          let memoCheckMsg = `📖 <strong>【あなたの記述シナリオ診断】</strong> 「<em>${memoText.slice(0, 75)}${memoText.length > 75 ? "..." : ""}</em>」`;
          if (memoText.includes("まくり") && !memoText.includes("まくり差") && inCount === evaluatedItems.length) {
            memoCheckMsg += ` → ⚠️ シナリオ文章で「まくり」に言及されていますが、買い目が1コース1着（イン逃げ）のみになっています。まくった艇のアタマ（非イン目）も追加するとシナリオと一致します！`;
          } else if (memoText.includes("逃げ") && nonInCount === evaluatedItems.length) {
            memoCheckMsg += ` → ⚠️ シナリオ文章に「逃げ」とありますが、買い目に1コース1着が入っていません。`;
          } else {
            memoCheckMsg += ` → ✅ <strong>シナリオのストーリーと買い目のスジ構成がしっかり一致しています！</strong>（「📝 このシナリオ＆買い目をnote/Xレポートに反映」ボタンでそのまま記事化できます）`;
          }
          advices.unshift(memoCheckMsg);
        }
        if (advices.length === 0) {
          advices.push(`✅ <strong>【スジ整合性◎】</strong> 狙っている1着艇の決まり手（逃げ・差し・まくり）に対して、2・3着の連動艇（外隣やイン残し・展開待ち）が的確に押さえられた完成度の高いフォーメーションです！`);
        }

        const rowsHtml = evaluatedItems.map(item => `
          <div class="flex flex-wrap items-center justify-between bg-slate-950 border border-slate-800 px-2 py-1 rounded text-[11px] gap-1">
            <div class="flex items-center gap-1.5">
              <span class="font-mono font-black text-white text-xs">${item.combo}</span>
              <span class="text-slate-400 text-[10px]">(${item.runners})</span>
              <span class="px-1.5 py-0.5 rounded text-[10px] font-bold ${item.sujiCls}">${item.sujiBadge}</span>
              ${item.isAiRecommended ? '<span class="text-[9px] bg-amber-500/20 text-amber-300 border border-amber-500/40 px-1 rounded">AI推奨一致</span>' : ""}
            </div>
            <div class="flex items-center gap-2">
              <span class="text-[10px] text-slate-300">${item.sujiComment}</span>
              <span class="font-mono text-sky-300 font-bold">確率 ${item.estProb.toFixed(1)}%</span>
              <span class="font-mono text-amber-300">オッズ ${item.itemOdds.toFixed(1)}倍</span>
              <span class="font-mono px-1.5 py-0.5 rounded text-[10px] font-bold ${item.itemEv >= 105 ? "bg-amber-400 text-slate-950" : "bg-slate-800 text-slate-400"}">EV ${item.itemEv}%</span>
            </div>
          </div>
        `).join("");

        box.innerHTML = `
          <div class="bg-slate-950 border border-pink-500/40 rounded-lg p-2.5 space-y-2">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
              <div class="flex items-center gap-2">
                <span class="${rankColor} font-black text-sm px-2.5 py-1 rounded shadow">総合判定 ${gradeRank}ランク (${totalScore}点 / 100点)</span>
                <div class="text-[11px] text-slate-200">
                  <div>入力点数: <strong>${evaluatedItems.length}点</strong> （イン逃げ ${inCount}点 ／ 非イン逆転 ${nonInCount}点）</div>
                  <div class="text-sky-300">推定合計カバー確率: <strong>約${Math.min(89.0, sumProb).toFixed(1)}%</strong></div>
                </div>
              </div>
            </div>
            <div class="space-y-1 text-xs leading-relaxed text-slate-200">${advices.map(a => `<p>${a}</p>`).join("")}</div>
            <div class="space-y-1 max-h-[240px] overflow-y-auto pr-1 pt-1 border-t border-slate-800/80">${rowsHtml}</div>
          </div>
        `;
      }

      function updateEv(idx, prob, oddsVal, comboKey = "", triggerRealloc = false) {
        const parsedOdds = parseFloat(oddsVal) || 0;
        if (comboKey && parsedOdds > 0) liveOddsMap[comboKey] = parsedOdds;
        const ev = Math.round((prob / 100) * parsedOdds * 100);
        const badge = document.getElementById(`ev_badge_${idx}`);
        if (badge) {
          const plus = ev >= 105;
          badge.className = `text-[10px] font-bold px-1.5 py-0.5 rounded ${plus ? "bg-amber-500 text-slate-950" : "bg-slate-800 text-slate-400"}`;
          badge.textContent = `EV ${ev}%${plus ? " ★" : ""}`;
        }
        if (triggerRealloc) runSimulation();
        else evaluateUserPredictions();
      }

      async function refreshLiveOddsInBrowser() {
        const vCode = document.getElementById("venueSelect").value || "04";
        const rno = document.getElementById("raceNoSelect").value || "12";
        const now = new Date();
        const hd = INITIAL_SERVER_DATA?.meta?.hd || `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, "0")}${String(now.getDate()).padStart(2, "0")}`;
        const statusEl = document.getElementById("oddsUpdateStatus");
        if (statusEl) {
          statusEl.classList.remove("hidden");
          statusEl.textContent = `⏳ BOAT RACE公式から ${hd} 場コード:${vCode} ${rno}R の最新3連単オッズを取得中...`;
        }
        const targetUrl = `https://www.boatrace.jp/owpc/pc/race/odds3t?rno=${rno}&jcd=${vCode}&hd=${hd}`;
        const proxies = [
          (u) => `https://api.allorigins.win/raw?url=${encodeURIComponent(u)}`,
          (u) => `https://api.codetabs.com/v1/proxy?quest=${encodeURIComponent(u)}`
        ];
        let htmlTxt = null;
        for (const makeUrl of proxies) {
          try {
            const res = await fetch(makeUrl(targetUrl));
            if (res.ok) {
              const t = await res.text();
              if (t && t.includes("oddsPoint")) { htmlTxt = t; break; }
            }
          } catch (e) {}
        }
        if (!htmlTxt) {
          if (statusEl) statusEl.textContent = `💡 ブラウザ直接通信がブロックされたため、画面最上部の「💹 最新オッズ更新」ボタンを押すか「📋 オッズ貼付」をご利用ください。`;
          return;
        }
        const parser = new DOMParser();
        const doc = parser.parseFromString(htmlTxt, "text/html");
        const cells = Array.from(doc.querySelectorAll("td.oddsPoint")).map(td => td.textContent.trim());
        let updatedCount = 0;
        if (cells.length === 120) {
          for (let col = 0; col < 6; col++) {
            const fst = col + 1;
            const colVals = [];
            for (let row = 0; row < 20; row++) colVals.push(cells[row * 6 + col]);
            let idxV = 0;
            for (let snd = 1; snd <= 6; snd++) {
              if (snd === fst) continue;
              for (let trd = 1; trd <= 6; trd++) {
                if (trd === fst || trd === snd) continue;
                const val = parseFloat(colVals[idxV]); idxV++;
                if (Number.isFinite(val) && val > 0) { liveOddsMap[`${fst}-${snd}-${trd}`] = val; updatedCount++; }
              }
            }
          }
        }
        if (statusEl) statusEl.textContent = `✅ 最新3連単オッズ（${updatedCount}通り / ${new Date().toLocaleTimeString()}時点）を更新し、EV・配分を再計算しました！`;
        runSimulation();
      }

      function applyPastedOdds() {
        const raw = (document.getElementById("rawOddsPasteInput")?.value || "").trim();
        if (!raw) return;
        let cnt = 0;
        const pairMatches = [...raw.matchAll(/([1-6])\s*[-=]\s*([1-6])\s*[-=]\s*([1-6])[^\d\n]{1,15}(\d+\.\d+)/g)];
        pairMatches.forEach(m => {
          const val = parseFloat(m[4]);
          if (val > 0) { liveOddsMap[`${m[1]}-${m[2]}-${m[3]}`] = val; cnt++; }
        });
        if (cnt < 6) {
          const allFloats = [...raw.matchAll(/(\d{1,4}\.\d)/g)].map(m => parseFloat(m[1]));
          if (allFloats.length >= 120) {
            const cells = allFloats.slice(0, 120);
            for (let col = 0; col < 6; col++) {
              const fst = col + 1;
              const colVals = [];
              for (let row = 0; row < 20; row++) colVals.push(cells[row * 6 + col]);
              let idxV = 0;
              for (let snd = 1; snd <= 6; snd++) {
                if (snd === fst) continue;
                for (let trd = 1; trd <= 6; trd++) {
                  if (trd === fst || trd === snd) continue;
                  const val = colVals[idxV++];
                  if (Number.isFinite(val) && val > 0) { liveOddsMap[`${fst}-${snd}-${trd}`] = val; cnt++; }
                }
              }
            }
          }
        }
        const statusEl = document.getElementById("oddsUpdateStatus");
        if (statusEl) {
          statusEl.classList.remove("hidden");
          statusEl.textContent = `✅ 貼り付けテキストから ${cnt} 件の3連単オッズを反映しました！`;
        }
        document.getElementById("oddsPasteBox").classList.add("hidden");
        runSimulation();
      }

      function copyBetsList() {
        const rows = Array.from(document.querySelectorAll("#recommendationsContainer .bet-row")).map(r => r.innerText.replace(/\s+/g, " "));
        const txt = `【推奨3連単買い目（全データ一本化）】\n${rows.join("\n")}`;
        try {
          const ta = document.createElement("textarea");
          ta.value = txt; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); document.body.removeChild(ta);
        } catch (e) {}
        const toast = document.getElementById("copyBetsToast");
        toast.classList.remove("hidden");
        setTimeout(() => toast.classList.add("hidden"), 2200);
      }

      function calcXWeightedLength(text) {
        if (!text) return 0;
        // URLはX公式仕様で23ウェイト(=全角11.5文字)換算
        const urlRegex = /https?:\/\/[^\s]+/g;
        let urls = 0;
        const stripped = text.replace(urlRegex, () => { urls++; return ""; });
        let weight = urls * 23;
        for (const ch of stripped) {
          const cp = ch.codePointAt(0);
          // ASCII基本文字は1ウェイト(=0.5字)、日本語・絵文字等は2ウェイト(=1.0字)
          weight += (cp <= 0x007f) ? 1 : 2;
        }
        return Math.round((weight / 2) * 10) / 10;
      }

      function updateXCharCounter() {
        const badge = document.getElementById("xCharCounterBadge");
        const ta = document.getElementById("noteReportTextarea");
        if (!badge || !ta) return;
        const len = calcXWeightedLength(ta.value || "");
        const fmt = document.getElementById("reportFormatSelect")?.value || "note_paywall";
        const isXSingle = (fmt === "x_promo" || fmt === "x_free" || fmt === "x_range_hit" || fmt === "x_closing");
        if (isXSingle) {
          if (len <= 140) {
            badge.className = "text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-emerald-950/80 text-emerald-300 border border-emerald-600/40";
            badge.textContent = `✅ X換算: ${len} / 140字`;
          } else {
            badge.className = "text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-rose-950/90 text-rose-300 border border-rose-500/60";
            badge.textContent = `⚠️ X超過: ${len} / 140字 (+${(len - 140).toFixed(1)}字)`;
          }
        } else {
          badge.className = "text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700";
          badge.textContent = `文字数: ${(ta.value || "").length}字（X換算 ${len}字）`;
        }
      }

      function showPublishToast(msg) {
        const toast = document.getElementById("copyNoteToast");
        if (!toast) return;
        toast.textContent = msg;
        toast.classList.remove("hidden");
        setTimeout(() => toast.classList.add("hidden"), 2600);
      }

      function copyTextReliable(txt) {
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(txt).catch(() => {});
          }
        } catch (e) {}
        try {
          const ta = document.createElement("textarea");
          ta.value = txt;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          document.execCommand("copy");
          document.body.removeChild(ta);
        } catch (e) {}
      }

      function onPublishSettingChange() {
        runSimulation();
      }

      function regeneratePublishReport() {
        runSimulation();
        showPublishToast("🔄 最新の解析結果から発信テキストを再生成しました！");
      }

      function renderPublishStudioUI() {
        const reportFmt = document.getElementById("reportFormatSelect")?.value || "note_paywall";
        const outEl = document.getElementById("noteReportTextarea");
        if (outEl) {
          const map = {
            note_paywall: latestReportParts.paywall,
            x_promo: latestReportParts.x_promo,
            x_free: latestReportParts.x_free,
            x_thread: latestReportParts.x_thread,
            x_range_hit: latestReportParts.x_range_hit,
            x_closing: latestReportParts.x_closing,
            full_report: latestReportParts.full
          };
          outEl.value = map[reportFmt] || latestReportParts.paywall || "";
        }

        // note タイトル案3選描画
        const titleBox = document.getElementById("noteTitleSuggestions");
        if (titleBox && Array.isArray(latestReportParts.titles)) {
          titleBox.innerHTML = latestReportParts.titles.map((t, idx) => `
            <div class="bg-slate-950/90 border border-slate-800 hover:border-emerald-500/50 rounded p-1.5 flex flex-col justify-between gap-1">
              <div>
                <span class="text-[9px] font-bold text-emerald-300">${t.badge}</span>
                <p class="text-[10px] text-slate-200 leading-snug mt-0.5">${t.text}</p>
              </div>
              <button onclick="copyNoteTitle(${idx})" class="self-end bg-slate-800 hover:bg-emerald-600 hover:text-slate-950 text-emerald-300 font-bold px-1.5 py-0.5 rounded text-[9px]">
                タイトルコピー
              </button>
            </div>
          `).join("");
        }

        // ハッシュタグバー更新
        const tagEl = document.getElementById("autoHashtagBar");
        if (tagEl && latestReportParts.hashtags) {
          tagEl.textContent = latestReportParts.hashtags;
        }

        // 3連ツリー個別パネル表示切替
        const threadPanel = document.getElementById("xThreadPanel");
        const threadCards = document.getElementById("xThreadCards");
        if (threadPanel && threadCards) {
          if (reportFmt === "x_thread" && Array.isArray(latestReportParts.x_thread_list)) {
            threadPanel.classList.remove("hidden");
            threadCards.innerHTML = latestReportParts.x_thread_list.map((txt, idx) => {
              const wLen = calcXWeightedLength(txt);
              const okCls = wLen <= 140 ? "text-emerald-300" : "text-rose-300";
              return `
                <div class="bg-slate-950/90 border border-sky-500/30 rounded-lg p-2 flex flex-col justify-between gap-1.5">
                  <div class="flex items-center justify-between text-[10px]">
                    <span class="font-black text-sky-300">ポスト ${idx + 1}/3</span>
                    <span class="font-mono font-bold ${okCls}">${wLen}/140字</span>
                  </div>
                  <pre class="text-[10px] font-mono text-slate-200 whitespace-pre-wrap leading-snug">${txt}</pre>
                  <div class="flex items-center gap-1 pt-1 border-t border-slate-800">
                    <button onclick="copyThreadPost(${idx})" class="flex-1 bg-slate-800 hover:bg-slate-700 text-sky-200 font-bold py-1 rounded text-[10px]">📋 コピー</button>
                    <button onclick="openXIntent(${idx})" class="flex-1 bg-slate-900 hover:bg-slate-700 text-white border border-slate-600 font-black py-1 rounded text-[10px]">𝕏 投稿</button>
                  </div>
                </div>
              `;
            }).join("");
          } else {
            threadPanel.classList.add("hidden");
          }
        }

        updateXCharCounter();
        drawSnsSummaryCard();
      }

      function copyNoteTitle(idx) {
        const t = latestReportParts.titles?.[idx];
        if (!t) return;
        copyTextReliable(t.text);
        showPublishToast(`✅ noteタイトル案（${t.badge}）をコピーしました！`);
      }

      function copyAutoHashtags() {
        const tags = latestReportParts.hashtags || "";
        if (!tags) return;
        copyTextReliable(tags);
        showPublishToast("✅ 自動最適化ハッシュタグをコピーしました！");
      }

      function copyThreadPost(idx) {
        const txt = latestReportParts.x_thread_list?.[idx];
        if (!txt) return;
        copyTextReliable(txt);
        showPublishToast(`✅ ツリー投稿（${idx + 1}/3）をクリップボードにコピーしました！`);
      }

      function openXIntent(threadIdx) {
        let txt = "";
        if (typeof threadIdx === "number" && latestReportParts.x_thread_list?.[threadIdx]) {
          txt = latestReportParts.x_thread_list[threadIdx];
        } else {
          const fmt = document.getElementById("reportFormatSelect")?.value || "note_paywall";
          if (fmt === "note_paywall" || fmt === "full_report") {
            txt = latestReportParts.x_promo || "";
          } else if (fmt === "x_thread") {
            txt = latestReportParts.x_thread_list?.[0] || "";
          } else {
            txt = document.getElementById("noteReportTextarea")?.value || "";
          }
        }
        if (!txt) return;
        const url = `https://x.com/intent/tweet?text=${encodeURIComponent(txt)}`;
        try { window.open(url, "_blank", "noopener,noreferrer"); } catch (e) {}
        showPublishToast("𝕏 Xの投稿画面を開きました！（画像もコピーして貼り付けると反応率UP）");
      }

      function drawSnsSummaryCard() {
        const canvas = document.getElementById("snsCardCanvas");
        const ctxData = latestReportParts?.cardContext;
        if (!canvas || !ctxData) return;
        const ctx = canvas.getContext("2d");
        if (!ctx) return;

        const W = canvas.width || 1200;
        const H = canvas.height || 675;
        const mode = document.getElementById("snsCardModeSelect")?.value || "paid_mask";

        // 背景グラデーション
        const bgGrad = ctx.createLinearGradient(0, 0, W, H);
        bgGrad.addColorStop(0, "#090f1d");
        bgGrad.addColorStop(0.55, "#0f172a");
        bgGrad.addColorStop(1, "#0b1325");
        ctx.fillStyle = bgGrad;
        ctx.fillRect(0, 0, W, H);

        // 上部アクセントライン
        const topGrad = ctx.createLinearGradient(0, 0, W, 0);
        topGrad.addColorStop(0, "#38bdf8");
        topGrad.addColorStop(0.5, "#f59e0b");
        topGrad.addColorStop(1, "#f43f5e");
        ctx.fillStyle = topGrad;
        ctx.fillRect(0, 0, W, 8);

        // ヘッダー
        ctx.fillStyle = "#f8fafc";
        ctx.font = "900 36px sans-serif";
        ctx.fillText(`🎓 ${ctxData.venueName} ${ctxData.raceNo}R`, 36, 62);

        // グレードバッジ
        ctx.fillStyle = "#1e293b";
        ctx.fillRect(360, 28, 120, 42);
        ctx.strokeStyle = "#f59e0b";
        ctx.lineWidth = 2;
        ctx.strokeRect(360, 28, 120, 42);
        ctx.fillStyle = "#fcd34d";
        ctx.font = "bold 20px sans-serif";
        ctx.fillText(ctxData.gradeDisp, 380, 56);

        // 気象サブ行
        ctx.fillStyle = "#94a3b8";
        ctx.font = "bold 17px sans-serif";
        ctx.fillText(`${ctxData.windLabel} ／ 波${ctxData.wave}cm${ctxData.condFlags ? " ／ " + ctxData.condFlags : ""}`, 36, 94);

        // 右上：予想自信度バッジ
        const rank = ctxData.conf?.rank || "B";
        const score = ctxData.conf?.score || 50;
        const rankCol = rank === "S" ? "#f59e0b" : rank === "A" ? "#38bdf8" : rank === "B" ? "#10b981" : "#94a3b8";
        ctx.fillStyle = "#0f172a";
        ctx.fillRect(W - 310, 24, 274, 78);
        ctx.strokeStyle = rankCol;
        ctx.lineWidth = 3;
        ctx.strokeRect(W - 310, 24, 274, 78);
        ctx.fillStyle = "#94a3b8";
        ctx.font = "bold 15px sans-serif";
        ctx.fillText("AI 予想自信度", W - 292, 48);
        ctx.fillStyle = rankCol;
        ctx.font = "900 38px sans-serif";
        ctx.fillText(`RANK ${rank}`, W - 292, 88);
        ctx.fillStyle = "#e2e8f0";
        ctx.font = "bold 22px monospace";
        ctx.fillText(`${score}pt`, W - 115, 84);

        // 左パネル：6艇ラインナップ（枠色バー＋印＋想定ST）
        ctx.fillStyle = "#111c33";
        ctx.fillRect(36, 118, 540, 476);
        ctx.strokeStyle = "#1e293b";
        ctx.lineWidth = 2;
        ctx.strokeRect(36, 118, 540, 476);

        ctx.fillStyle = "#38bdf8";
        ctx.font = "bold 18px sans-serif";
        ctx.fillText("🚤 想定進入 ＆ 6艇評価（印・想定ST・勝率）", 54, 150);

        const boatColors = { 1: "#f8fafc", 2: "#334155", 3: "#ef4444", 4: "#3b82f6", 5: "#eab308", 6: "#22c55e" };
        const boatTextColors = { 1: "#0f172a", 2: "#f8fafc", 3: "#ffffff", 4: "#ffffff", 5: "#0f172a", 6: "#ffffff" };
        const markBadge = { honmei: "◎", taikou: "○", tana: "▲", renka: "△", elim: "×", absent: "欠" };

        const sortedArr = [...(ctxData.arr || [])].sort((a, b) => a.courseNo - b.courseNo);
        sortedArr.slice(0, 6).forEach((item, idx) => {
          const y = 172 + idx * 68;
          const bId = item.boatId;
          const isAbs = item.isAbsent || ctxData.marks?.[bId] === "absent";
          ctx.fillStyle = isAbs ? "#1e1b2e" : "#0b1222";
          ctx.fillRect(52, y, 508, 58);

          // 枠番ボックス
          ctx.fillStyle = boatColors[bId] || "#64748b";
          ctx.fillRect(52, y, 48, 58);
          ctx.fillStyle = boatTextColors[bId] || "#ffffff";
          ctx.font = "900 28px monospace";
          ctx.fillText(String(bId), 68, y + 40);

          // 印
          const mk = markBadge[ctxData.marks?.[bId] || ""] || "";
          ctx.fillStyle = mk === "◎" ? "#f59e0b" : mk === "○" ? "#38bdf8" : mk === "×" || mk === "欠" ? "#f43f5e" : "#94a3b8";
          ctx.font = "900 24px sans-serif";
          ctx.fillText(mk || "・", 112, y + 38);

          // 選手名
          ctx.fillStyle = isAbs ? "#94a3b8" : "#f8fafc";
          ctx.font = "bold 22px sans-serif";
          const nm = (item.b?.name || `${bId}号艇`).slice(0, 8);
          ctx.fillText(isAbs ? `${nm}（欠場）` : nm, 148, y + 36);

          // 進入・ST・1着率
          ctx.fillStyle = "#94a3b8";
          ctx.font = "bold 15px monospace";
          const stStr = isAbs ? "---" : `.${Math.round((item.expectedSt || 0.15) * 100).toString().padStart(2, "0")}`;
          const winStr = isAbs ? "0%" : `${Math.round(item.unifiedWinPct || 0)}%`;
          ctx.fillText(`${item.courseNo}C  ST${stStr}`, 332, y + 35);
          ctx.fillStyle = "#fcd34d";
          ctx.font = "bold 18px monospace";
          ctx.fillText(winStr, 488, y + 36);
        });

        // 右上パネル：決まり手バランス＆上位シナリオ
        ctx.fillStyle = "#111c33";
        ctx.fillRect(600, 118, 564, 178);
        ctx.strokeStyle = "#1e293b";
        ctx.lineWidth = 2;
        ctx.strokeRect(600, 118, 564, 178);

        ctx.fillStyle = "#fcd34d";
        ctx.font = "bold 18px sans-serif";
        ctx.fillText("📊 1マーク決まり手バランス ＆ 展開シナリオ", 620, 150);

        const inPct = Math.max(0, Math.min(100, Number(ctxData.inEscapePct || 50)));
        const barW = 524;
        const inW = Math.round(barW * (inPct / 100));
        ctx.fillStyle = "#0284c7";
        ctx.fillRect(620, 166, inW, 30);
        ctx.fillStyle = "#e11d48";
        ctx.fillRect(620 + inW, 166, barW - inW, 30);
        ctx.fillStyle = "#ffffff";
        ctx.font = "900 16px sans-serif";
        ctx.fillText(`イン逃げ ${inPct}%`, 630, 187);
        ctx.fillText(`非イン ${100 - inPct}%`, 620 + barW - 118, 187);

        (ctxData.scenarios || []).slice(0, 2).forEach((sc, idx) => {
          ctx.fillStyle = idx === 0 ? "#f8fafc" : "#cbd5e1";
          ctx.font = "bold 18px sans-serif";
          ctx.fillText(`${idx === 0 ? "🥇" : "🥈"} ${sc.label || ""}（推定 ${Math.round((sc.prob || 0) * 100)}%）`, 620, 232 + idx * 34);
        });

        // 右下パネル：買い目＆フォーメーション（3モード切替）
        ctx.fillStyle = "#111c33";
        ctx.fillRect(600, 314, 564, 280);
        ctx.strokeStyle = mode === "paid_mask" ? "#f59e0b" : "#10b981";
        ctx.lineWidth = 2.5;
        ctx.strokeRect(600, 314, 564, 280);

        if (mode === "paid_mask") {
          ctx.fillStyle = "#fcd34d";
          ctx.font = "900 22px sans-serif";
          ctx.fillText("🔒 有料note 公開コンテンツ", 624, 356);

          ctx.fillStyle = "#1e293b";
          ctx.fillRect(624, 376, 516, 130);
          ctx.strokeStyle = "#f59e0b";
          ctx.lineWidth = 2;
          ctx.strokeRect(624, 376, 516, 130);

          ctx.fillStyle = "#f8fafc";
          ctx.font = "900 24px sans-serif";
          ctx.fillText(`🎯 厳選3連単 ${(ctxData.bets || []).length}点 ＆ 推奨フォーメーション`, 646, 424);
          ctx.fillStyle = "#fcd34d";
          ctx.font = "bold 19px sans-serif";
          ctx.fillText("💎 本命・中穴・万舟 3レンジ別買い目も収録！", 646, 462);
          ctx.fillStyle = "#38bdf8";
          ctx.font = "bold 17px monospace";
          ctx.fillText("👇 記事URLはポスト本文をチェック（note.com/boatrace__daisu）", 624, 550);
        } else if (mode === "range_card") {
          ctx.fillStyle = "#34d399";
          ctx.font = "900 20px sans-serif";
          ctx.fillText("💎 オッズ3レンジ別 推奨フォーメーション", 620, 348);
          const ranges = ctxData.ranges || [];
          ranges.slice(0, 3).forEach((r, idx) => {
            const ry = 366 + idx * 72;
            ctx.fillStyle = "#0b1222";
            ctx.fillRect(620, ry, 524, 62);
            ctx.fillStyle = idx === 0 ? "#38bdf8" : idx === 1 ? "#f59e0b" : "#fb7185";
            ctx.font = "900 17px sans-serif";
            ctx.fillText(`${r.title} ${r.rangeLabel}（合成${r.synthOdds}倍）`, 634, ry + 24);
            ctx.fillStyle = "#f8fafc";
            ctx.font = "bold 18px monospace";
            ctx.fillText(r.formation || (r.picked || []).slice(0, 4).map(x => x.combo).join(" / "), 634, ry + 50);
          });
        } else {
          ctx.fillStyle = "#34d399";
          ctx.font = "900 20px sans-serif";
          ctx.fillText(`🎯 厳選推奨買い目（計${(ctxData.bets || []).length}点）`, 620, 348);

          ctx.fillStyle = "#064e3b";
          ctx.fillRect(620, 362, 524, 44);
          ctx.fillStyle = "#a7f3d0";
          ctx.font = "900 20px monospace";
          ctx.fillText(`📐 ${(ctxData.mainFormStr || "").slice(0, 34)}`, 634, 391);

          const showBets = (ctxData.bets || []).slice(0, 8);
          showBets.forEach((b, idx) => {
            const col = idx % 2;
            const row = Math.floor(idx / 2);
            const bx = 620 + col * 266;
            const by = 420 + row * 40;
            ctx.fillStyle = idx === 0 ? "#f59e0b" : "#1e293b";
            ctx.fillRect(bx, by, 256, 34);
            ctx.fillStyle = idx === 0 ? "#0f172a" : "#f8fafc";
            ctx.font = "900 18px monospace";
            ctx.fillText(`${b.combo}  (${Number(b.prob || 0).toFixed(1)}%)`, bx + 14, by + 23);
          });
        }

        // フッター
        ctx.fillStyle = "#020617";
        ctx.fillRect(0, H - 56, W, 56);
        ctx.fillStyle = "#f8fafc";
        ctx.font = "bold 18px sans-serif";
        ctx.fillText("🎓 ぼーとだいがくせい｜BOAT RACE 展開シミュレーター PHASE 3 PRO", 36, H - 22);
        ctx.fillStyle = "#38bdf8";
        ctx.font = "bold 17px monospace";
        ctx.fillText("X: @Boatrace__daisu   ｜   note.com/boatrace__daisu", W - 510, H - 22);
      }

      async function copySnsSummaryCard() {
        await copyCanvasToClipboard("snsCardCanvas", "16:9 予想サマリーカード画像");
        showPublishToast("✅ 16:9 予想サマリーカード画像をコピーしました！Xやnoteにそのまま貼り付けできます！");
      }

      function downloadSnsSummaryCard() {
        const canvas = document.getElementById("snsCardCanvas");
        if (!canvas) return;
        const a = document.createElement("a");
        const vCode = document.getElementById("venueSelect")?.value || "04";
        const rno = document.getElementById("raceNoSelect")?.value || "12";
        const mode = document.getElementById("snsCardModeSelect")?.value || "paid_mask";
        a.href = canvas.toDataURL("image/png");
        a.download = `boatrace_${vCode}_${rno}R_card_${mode}.png`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        showPublishToast("💾 16:9 予想サマリーカード画像(PNG)を保存しました！");
      }

      function copyNotePart(partType) {
        const txt = partType === "free" ? latestReportParts.free : latestReportParts.paid;
        copyTextReliable(txt || "");
        showPublishToast(partType === "free" ? "✅ noteの【無料公開パート】をコピーしました！" : "✅ noteの【🔒有料パート（結論＆買い目）】をコピーしました！");
      }

      function copyNoteReport() {
        const txt = document.getElementById("noteReportTextarea")?.value || "";
        copyTextReliable(txt);
        showPublishToast("✅ 表示中のレポート全文をクリップボードにコピーしました！");
      }

      function applyRawPaste() {
        const raw = (document.getElementById("rawPasteTextarea").value || "").trim();
        if (!raw) return;
        if (raw.startsWith("[") || raw.startsWith("{")) {
          try {
            const parsed = JSON.parse(raw);
            if (parsed.type === "BOATRACE_LEARNED_PARAMS" && parsed.weights) {
              localStorage.setItem("BOATRACE_LEARNED_PARAMS", JSON.stringify(parsed));
              applyLearnedFeedbackParams();
              document.getElementById("pasteImportBox").classList.add("hidden");
              return;
            }
            const arr = Array.isArray(parsed) ? parsed : Object.values(parsed.boats || parsed);
            arr.slice(0, 6).forEach((item, idx) => {
              const b = idx + 1;
              if (item.name) boatsData[b].name = item.name;
              if (item.grade) boatsData[b].grade = item.grade;
              if (typeof item.fCount === "number") boatsData[b].fCount = item.fCount;
              if (typeof item.weight === "number") boatsData[b].weight = item.weight;
              if (typeof item.winRate === "number") boatsData[b].winRate = item.winRate;
              if (typeof item.localWin === "number") boatsData[b].localWin = item.localWin;
              if (typeof item.motorBi === "number") boatsData[b].motorBi = item.motorBi;
              if (typeof item.exTime === "number") boatsData[b].exTime = item.exTime;
              if (typeof item.exhibitTime === "number") boatsData[b].exTime = item.exhibitTime;
              if (typeof item.avgSt === "number") boatsData[b].avgSt = item.avgSt;
              if (typeof item.seriesSt === "number") boatsData[b].seriesSt = item.seriesSt;
              Object.assign(boatsData[b], computeEstimatedG1Fields(boatsData[b], b));
            });
            recalculateExRanksFromTime();
            renderBoatCards();
            runSimulation();
            document.getElementById("pasteImportBox").classList.add("hidden");
            return;
          } catch (e) {}
        }

        const tobanMatches = [...raw.matchAll(/(\d{4})\s*\/\s*(A1|A2|B1|B2)/g)];
        if (tobanMatches.length >= 2) {
          tobanMatches.slice(0, 6).forEach((m, idx) => {
            const b = idx + 1;
            const start = m.index;
            const end = idx + 1 < tobanMatches.length ? tobanMatches[idx + 1].index : raw.length;
            const block = raw.slice(start, end).split(/スタート展示|部品交換凡例/)[0];
            boatsData[b].grade = m[2];
            const afterG = block.slice(m[0].length).replace(/^[\s\u3000.]+/, "");
            const nameLine = afterG.split(/[\n\r\t]+/)[0].trim();
            if (nameLine) {
              const cleanName = nameLine.split(/[\s\u3000]+/).slice(0, 2).join(" ");
              if (cleanName) boatsData[b].name = cleanName;
            }
            const fM = block.match(/F([0-3])/);
            if (fM) boatsData[b].fCount = parseInt(fM[1], 10);
            const wM = block.match(/(\d{2}\.\d)kg/);
            if (wM) boatsData[b].weight = parseFloat(wM[1]);
            const lSplit = block.split(/L[0-3]/);
            const afterL = lSplit.length > 1 ? lSplit.slice(1).join(" ") : block;
            const decs = [...afterL.matchAll(/\b(\d+\.\d{2})\b/g)].map(x => parseFloat(x[1]));
            if (decs.length >= 1) boatsData[b].avgSt = decs[0];
            if (decs.length >= 2) boatsData[b].winRate = decs[1];
            if (decs.length >= 5 && decs[4] > 0) boatsData[b].localWin = decs[4];
            if (decs.length >= 8) boatsData[b].motorBi = decs[7];
            Object.assign(boatsData[b], computeEstimatedG1Fields(boatsData[b], b));
          });
        }

        const beforeMatches = [...raw.matchAll(/(\d{2}\.\d)kg[\s\t]+([67]\.\d{2})[\s\t]+(-?[0-3]\.[05])/g)];
        if (beforeMatches.length >= 2) {
          beforeMatches.slice(0, 6).forEach((m, idx) => {
            const b = idx + 1;
            boatsData[b].weight = parseFloat(m[1]);
            boatsData[b].exTime = parseFloat(m[2]);
            boatsData[b].tilt = parseFloat(m[3]);
          });
          recalculateExRanksFromTime();
        }
        renderBoatCards();
        runSimulation();
        document.getElementById("pasteImportBox").classList.add("hidden");
      }

      function switchUIMode(mode) {
        const btnBeg = document.getElementById("btnModeBeginner");
        const btnPro = document.getElementById("btnModePro");
        if (btnBeg && btnPro) {
          if (mode === "beginner") {
            btnBeg.className = "px-3 py-1 text-xs font-black rounded-md transition-colors bg-teal-600 text-white shadow";
            btnPro.className = "px-3 py-1 text-xs font-bold rounded-md transition-colors text-slate-400 hover:text-white";
          } else {
            btnPro.className = "px-3 py-1 text-xs font-black rounded-md transition-colors bg-sky-600 text-white shadow";
            btnBeg.className = "px-3 py-1 text-xs font-bold rounded-md transition-colors text-slate-400 hover:text-white";
          }
        }
        UIManager.applyUIMode(mode);
      }

      function initAppEventListeners() {
        document.getElementById("btnModeBeginner")?.addEventListener("click", () => switchUIMode("beginner"));
        document.getElementById("btnModePro")?.addEventListener("click", () => switchUIMode("pro"));
        document.getElementById("btnRunSimTop")?.addEventListener("click", () => runSimulation());
        document.getElementById("manualSlitFormation")?.addEventListener("change", () => runSimulation());
        document.getElementById("manual1MScenario")?.addEventListener("change", () => runSimulation());
        const savedMode = StorageManager.getUIMode();
        switchUIMode(savedMode || "pro");
      }

      function getCourseLayout() {
        const layout = [];
        for (let c = 1; c <= 6; c++) {
          const el = document.getElementById("course_" + c);
          layout.push(el ? Number(el.value || c) : c);
        }
        return layout;
      }

      function renderCourseTacticsGrid() {
        const grid = document.getElementById("courseTacticsControlGrid");
        if (!grid) return;
        grid.innerHTML = "";
        const courses = getCourseLayout();
        for (let c = 1; c <= 6; c++) {
          const bId = courses[c - 1] || c;
          const bData = boatsData[bId] || {};
          const curTactic = bData.manualTactic || "auto";
          const isManual = curTactic !== "auto";
          const bColor = BOAT_COLORS[bId] || BOAT_COLORS[1];
          const cleanName = (bData.name || `${bId}号艇`).split(" ")[0];

          grid.innerHTML += `
            <div class="bg-slate-950 border ${isManual ? "border-pink-500 shadow-md shadow-pink-500/20" : "border-slate-800"} rounded-lg p-2 text-center space-y-1">
              <div class="flex items-center justify-center gap-1">
                <span class="text-[11px] font-bold text-slate-400">${c}コース</span>
                <span class="w-4 h-4 rounded text-[10px] font-black flex items-center justify-center" style="background:${bColor.body};color:${bColor.text};border:1px solid ${bColor.border}">${bId}</span>
              </div>
              <div class="text-[11px] font-bold text-white truncate">${cleanName}</div>
              <select onchange="updateCourseManualTactic(${c}, this.value)" class="w-full text-[10px] font-bold py-1 px-1 rounded ${isManual ? "bg-pink-950 text-pink-200 border-pink-500" : "bg-slate-900 text-slate-300 border-slate-700"}">
                <option value="auto" ${curTactic === "auto" ? "selected" : ""}>🤖 AI自動判定</option>
                <option value="nige" ${curTactic === "nige" ? "selected" : ""}>🛡️ 逃げ(先マイ)</option>
                <option value="sashi" ${curTactic === "sashi" ? "selected" : ""}>📐 差し(1M差し)</option>
                <option value="makuri" ${curTactic === "makuri" ? "selected" : ""}>🔥 絞りまくり(内潰し)</option>
                <option value="makuri_nosqueeze" ${curTactic === "makuri_nosqueeze" ? "selected" : ""}>🌊 ツケマイ・外マイ(絞らない捲)</option>
                <option value="makurisashi" ${curTactic === "makurisashi" ? "selected" : ""}>⚡ まくり差し</option>
                <option value="tenkaimachi" ${curTactic === "tenkaimachi" ? "selected" : ""}>⏳ 展開待ち(内差)</option>
                <option value="sotomai" ${curTactic === "sotomai" ? "selected" : ""}>🌀 外マイ(追走)</option>
                <option value="hekomi" ${curTactic === "hekomi" ? "selected" : ""}>⚠️ スタート後手(壁不安)</option>
              </select>
              ${isManual ? '<div class="text-[9px] text-pink-400 font-bold">🎯 手動指定中</div>' : '<div class="text-[9px] text-slate-500">AIおまかせ</div>'}
            </div>
          `;
        }
      }

      function updateCourseManualTactic(c, tacticVal) {
        const courses = getCourseLayout();
        const bId = courses[c - 1] || c;
        if (boatsData[bId]) boatsData[bId].manualTactic = tacticVal;
        renderCourseTacticsGrid();
        renderBoatCards();
        runSimulation();
      }

      function setTacticsPreset(type) {
        const courses = getCourseLayout();
        const presets = {
          in_nige: { 1: "nige", 2: "sashi", 3: "auto", 4: "auto", 5: "auto", 6: "auto" },
          c2_sashi: { 1: "nige", 2: "sashi", 3: "auto", 4: "auto", 5: "auto", 6: "auto" },
          c2_makuri: { 1: "auto", 2: "makuri", 3: "sashi", 4: "auto", 5: "tenkaimachi", 6: "tenkaimachi" },
          c3_attack: { 1: "nige", 2: "auto", 3: "makurisashi", 4: "auto", 5: "auto", 6: "auto" },
          c4_makuri: { 1: "auto", 2: "auto", 3: "hekomi", 4: "makuri", 5: "makurisashi", 6: "tenkaimachi" },
          nosqueeze_makuri: { 1: "nige", 2: "sashi", 3: "makuri_nosqueeze", 4: "sashi", 5: "tenkaimachi", 6: "tenkaimachi" },
          out_wait: { 1: "nige", 2: "auto", 3: "makuri", 4: "makuri", 5: "tenkaimachi", 6: "tenkaimachi" },
          reset: { 1: "auto", 2: "auto", 3: "auto", 4: "auto", 5: "auto", 6: "auto" }
        };
        const target = presets[type] || presets.reset;
        for (let c = 1; c <= 6; c++) {
          const bId = courses[c - 1] || c;
          if (boatsData[bId]) boatsData[bId].manualTactic = target[c] || "auto";
        }
        renderCourseTacticsGrid();
        renderBoatCards();
        runSimulation();
      }

      window.addEventListener("DOMContentLoaded", () => {
        initCourseSelectors();
        loadHeiwajimaPreset();
        renderCourseTacticsGrid();
        applyLearnedFeedbackParams(false);
        if (typeof INITIAL_SERVER_DATA !== "undefined" && INITIAL_SERVER_DATA && INITIAL_SERVER_DATA.status === "ok") {
          applyServerData(INITIAL_SERVER_DATA);
        }
        initAppEventListeners();
      });
    </script>
  </body>
</html>"""

EMBEDDED_REVIEWER_HTML = r"""<!doctype html>
<html lang="ja">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>🎓 ぼーとだいがくせい｜レース結果×予想 振り返りアナライザー (POST-RACE REVIEW LAB)</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <style>
      body { background: #090d16; color: #f8fafc; font-family: sans-serif; margin: 0; }
      .boat-1 { background: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; }
      .boat-2 { background: #1e293b; color: #ffffff; border: 1px solid #64748b; }
      .boat-3 { background: #ef4444; color: #ffffff; }
      .boat-4 { background: #3b82f6; color: #ffffff; }
      .boat-5 { background: #eab308; color: #0f172a; }
      .boat-6 { background: #22c55e; color: #ffffff; }
      input[type="number"], select, input[type="date"], input[type="text"], textarea {
        background: #131c2e; border: 1px solid #2dd4bf40; color: #f8fafc;
        border-radius: 0.375rem; padding: 0.25rem 0.45rem; font-size: 0.78rem;
      }
      .slit-lane {
        position: relative; height: 42px; border-bottom: 1px dashed #1e293b;
        display: flex; align-items: center;
      }
      .kado-line { border-top: 2px dashed #f43f5e !important; }
    </style>
  </head>
  <body class="pb-14">
    <!-- Header -->
    <header class="sticky top-0 z-30 bg-slate-950/95 border-b border-teal-500/30 px-3 py-2.5 shadow-lg backdrop-blur">
      <div class="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <span class="bg-teal-400 text-slate-950 font-black px-2 py-0.5 rounded text-xs">POST-RACE REVIEW LAB</span>
          <h1 class="text-sm md:text-base font-bold text-white">
            🎓 ぼーとだいがくせい｜レース結果×予想 答え合わせ＆敗因解剖アナライザー
          </h1>
          <span id="headerStatusBadge" class="text-[11px] font-bold text-teal-300 ml-1"></span>
        </div>

        <div class="flex flex-wrap items-center gap-1.5 text-xs">
          <!-- もう1個のサイト（予想シミュレーター）への直通リンク -->
          <a href="https://bdkzgfy4igpjbzjachuzwu.streamlit.app/" target="_blank" rel="noopener" class="bg-sky-500 hover:bg-sky-400 text-slate-950 font-black px-3 py-1 rounded shadow flex items-center gap-1">
            🚤 予想シミュレーター(本サイト)へ移動 ↗
          </a>
          <button onclick="document.getElementById('pasteResultModal').classList.toggle('hidden')" class="bg-teal-700 hover:bg-teal-600 text-white font-bold px-2.5 py-1 rounded shadow">
            📥 結果テキスト貼付
          </button>
          <button onclick="loadSampleCase('makuri_hit')" class="bg-slate-800 hover:bg-slate-700 text-amber-300 border border-amber-500/40 px-2 py-1 rounded">
            例①: 4カドまくり的中
          </button>
          <button onclick="loadSampleCase('sashi_miss')" class="bg-slate-800 hover:bg-slate-700 text-rose-300 border border-rose-500/40 px-2 py-1 rounded">
            例②: イン買い→2差抜け
          </button>
          <button onclick="loadSampleCase('in_hit')" class="bg-slate-800 hover:bg-slate-700 text-sky-300 border border-sky-500/40 px-2 py-1 rounded">
            例③: イン逃げ的中
          </button>
          <button onclick="loadSampleCase('makurisashi_hit')" class="bg-slate-800 hover:bg-slate-700 text-fuchsia-300 border border-fuchsia-500/40 px-2 py-1 rounded">
            例④: 3Cまくり差し的中
          </button>
          <a href="https://x.com/Boatrace__daisu" target="_blank" rel="noopener" class="bg-slate-900 hover:bg-slate-800 text-white border border-slate-600 px-2 py-1 rounded font-bold">
            𝕏 @Boatrace__daisu
          </a>
          <a href="https://note.com/boatrace__daisu" target="_blank" rel="noopener" class="bg-emerald-950 hover:bg-emerald-900 text-emerald-300 border border-emerald-600/50 px-2 py-1 rounded font-bold">
            📓 note
          </a>
        </div>
      </div>
    </header>

    <main class="max-w-7xl mx-auto px-3 pt-3 space-y-3">
      <!-- 取得ステータスバー（公式結果の取得はStreamlit上部バーからサーバー直結で実行） -->
      <section class="bg-slate-900 border border-slate-800 rounded-xl px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span id="autoFetchMsg" class="font-bold text-teal-300">💡 上のStreamlitバーで日付・場・Rを選んで「🏁 公式結果・配当・実ST 自動取得」→「💾 サーバー学習DBに蓄積」を押すと確実に反映されます。</span>
        <input type="hidden" id="fetchDateInput" />
        <input type="hidden" id="fetchVenueCode" value="04" />
        <input type="hidden" id="fetchRno" value="12" />
      </section>

      <!-- 公式結果テキストコピペ取込ボックス -->
      <section id="pasteResultModal" class="hidden bg-slate-900 border-2 border-teal-500/50 rounded-xl p-3 space-y-2">
        <div class="flex items-center justify-between border-b border-slate-800 pb-1">
          <h2 class="text-xs font-bold text-teal-300">📥 BOAT RACE公式「レース結果」ページの全文コピペ一括取込</h2>
          <button onclick="document.getElementById('pasteResultModal').classList.add('hidden')" class="text-xs text-slate-400 hover:text-white">✕ 閉じる</button>
        </div>
        <textarea id="rawResultPasteInput" rows="4" placeholder="BOAT RACE公式の「結果（raceresult）」ページを全選択コピー（Ctrl+A → Ctrl+C）してここに貼り付けると、1〜6着順・選手名・本番進入・本番ST・決まり手・3連単配当・2連単配当・人気順を自動で読み取ります。" class="w-full bg-slate-950 border border-slate-700 rounded p-2 text-xs font-mono text-slate-200"></textarea>
        <div class="flex justify-end gap-2">
          <button onclick="parsePastedOfficialResult()" class="bg-teal-400 hover:bg-teal-300 text-slate-950 font-black text-xs px-4 py-1.5 rounded shadow">⚡ 結果テキストを解析して反映する</button>
        </div>
      </section>

      <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <!-- 左カラム (6 cols): ①実際のレース結果入力 ＋ ②あなたの事前予想入力 ＋ ③展示ST vs 本番ST比較 -->
        <section class="lg:col-span-6 space-y-3">
          <!-- ① 確定したレース結果データ -->
          <div class="bg-slate-900 border border-teal-500/30 rounded-xl p-3 space-y-2.5">
            <div class="flex flex-wrap items-center justify-between gap-1 border-b border-slate-800 pb-1.5">
              <h2 class="text-xs font-bold text-teal-300">🏁 ① 確定したレース結果（着順・決まり手・3連単/2連単配当・人気）</h2>
              <span id="payoutPopularBadge" class="text-[10px] bg-amber-950 text-amber-300 border border-amber-600/40 px-2 py-0.5 rounded font-bold">3連単配当 自動連動</span>
            </div>

            <div class="grid grid-cols-2 sm:grid-cols-6 gap-2 text-xs">
              <div>
                <label class="block text-slate-400 text-[10px]">レース場</label>
                <select id="revVenue" onchange="runReviewAnalysis()" class="w-full font-bold">
                  <option value="桐生">01 桐生</option><option value="戸田">02 戸田</option><option value="江戸川">03 江戸川</option>
                  <option value="平和島" selected>04 平和島</option><option value="多摩川">05 多摩川</option><option value="浜名湖">06 浜名湖</option>
                  <option value="蒲郡">07 蒲郡</option><option value="常滑">08 常滑</option><option value="津">09 津</option>
                  <option value="三国">10 三国</option><option value="びわこ">11 びわこ</option><option value="住之江">12 住之江</option>
                  <option value="尼崎">13 尼崎</option><option value="鳴門">14 鳴門</option><option value="丸亀">15 丸亀</option>
                  <option value="児島">16 児島</option><option value="宮島">17 宮島</option><option value="徳山">18 徳山</option>
                  <option value="下関">19 下関</option><option value="若松">20 若松</option><option value="芦屋">21 芦屋</option>
                  <option value="福岡">22 福岡</option><option value="唐津">23 唐津</option><option value="大村">24 大村</option>
                </select>
              </div>
              <div>
                <label class="block text-slate-400 text-[10px]">R / グレード</label>
                <div class="flex gap-1">
                  <select id="revRaceNo" onchange="runReviewAnalysis()" class="w-1/2 font-bold text-amber-300">
                    <option value="1">1R</option><option value="2">2R</option><option value="3">3R</option><option value="4">4R</option>
                    <option value="5">5R</option><option value="6">6R</option><option value="7">7R</option><option value="8">8R</option>
                    <option value="9">9R</option><option value="10">10R</option><option value="11">11R</option><option value="12" selected>12R</option>
                  </select>
                  <select id="revGrade" onchange="runReviewAnalysis()" class="w-1/2 font-bold text-amber-200">
                    <option value="一般">一般</option><option value="G3">G3</option><option value="G2">G2</option>
                    <option value="G1" selected>G1</option><option value="PG1">PG1</option><option value="SG">SG</option>
                  </select>
                </div>
              </div>
              <div>
                <label class="block text-teal-300 font-bold text-[10px]">確定 1着-2着-3着</label>
                <div class="flex gap-1">
                  <select id="fin1" onchange="runReviewAnalysis()" class="w-1/3 font-black text-amber-300"><option value="1">1</option><option value="2">2</option><option value="3">3</option><option value="4" selected>4</option><option value="5">5</option><option value="6">6</option></select>
                  <select id="fin2" onchange="runReviewAnalysis()" class="w-1/3 font-black text-slate-200"><option value="1">1</option><option value="2">2</option><option value="3">3</option><option value="4">4</option><option value="5" selected>5</option><option value="6">6</option></select>
                  <select id="fin3" onchange="runReviewAnalysis()" class="w-1/3 font-black text-amber-600"><option value="1" selected>1</option><option value="2">2</option><option value="3">3</option><option value="4">4</option><option value="5">5</option><option value="6">6</option></select>
                </div>
              </div>
              <div>
                <label class="block text-teal-300 font-bold text-[10px]">実際の決まり手</label>
                <select id="actualKimarite" onchange="runReviewAnalysis()" class="w-full font-bold text-rose-300">
                  <option value="nige">🛡️ 逃げ</option>
                  <option value="sashi">📐 差し</option>
                  <option value="makuri" selected>🔥 まくり</option>
                  <option value="makurisashi">⚡ まくり差し</option>
                  <option value="nuki">🌀 抜き(道中逆転)</option>
                  <option value="megumare">⚠️ 恵まれ(F/事故)</option>
                </select>
              </div>
              <div>
                <label class="block text-amber-300 font-bold text-[10px]">3連単配当(円)/人気</label>
                <div class="flex gap-1">
                  <input type="number" id="payoutYen" value="4820" step="10" min="100" onchange="runReviewAnalysis()" class="w-2/3 font-mono font-bold text-amber-300" title="3連単払戻金(円)" />
                  <input type="number" id="payoutPop" value="18" min="1" max="120" onchange="runReviewAnalysis()" class="w-1/3 font-mono text-slate-300" title="人気順" />
                </div>
              </div>
              <div>
                <label class="block text-slate-400 text-[10px]">2連単配当 / 風速(m)</label>
                <div class="flex gap-1">
                  <input type="number" id="payout2tYen" value="1450" step="10" min="100" onchange="runReviewAnalysis()" class="w-1/2 font-mono text-sky-300" title="2連単払戻金(円)" />
                  <select id="actualWindDir" onchange="runReviewAnalysis()" class="w-1/4" title="風向">
                    <option value="向かい風" selected>向</option><option value="追い風">追</option><option value="横風">横</option><option value="無風">無</option>
                  </select>
                  <input type="number" id="actualWindSpeed" value="4" min="0" max="15" onchange="runReviewAnalysis()" class="w-1/4" title="風速(m)" />
                </div>
              </div>
            </div>

            <!-- 節名・開催タイトル（節ごと蓄積＆適用キー） -->
            <div class="flex flex-wrap items-center gap-2 bg-slate-950/70 border border-indigo-500/30 rounded-lg px-2.5 py-1.5 text-xs">
              <label for="revSeriesName" class="text-[11px] font-bold text-indigo-300 whitespace-nowrap">🏆 節名（節ごと学習キー）</label>
              <input type="text" id="revSeriesName" value="G1トーキョー・ベイ・カップ" placeholder="例: SGチャレンジカップ / 2026年11月一般戦" onchange="runReviewAnalysis()" class="flex-1 min-w-[200px] font-bold text-indigo-100" />
              <span class="text-[10px] text-slate-400">※ 全体・レース場ごと・節ごとの3層で自動蓄積されます</span>
            </div>

            <!-- 6艇の展示ST vs 本番ST ＆ 1M実際の動きテーブル -->
            <div class="pt-2 border-t border-slate-800">
              <div class="flex items-center justify-between mb-1">
                <span class="text-[11px] font-bold text-slate-300">⏱️ コース別【事前想定(展示)ST vs 本番実ST】＆ 1マーク実際の動き</span>
                <span class="text-[10px] text-slate-400">カド位置(標準4カド): <select id="actualKado" onchange="runReviewAnalysis()" class="text-[10px] py-0 px-1 font-bold text-rose-400"><option value="3">3カド</option><option value="4" selected>4カド(標準)</option><option value="5">5カド</option></select></span>
              </div>
              <div class="overflow-x-auto">
                <table class="w-full text-xs text-left">
                  <thead class="text-[10px] text-slate-400 border-b border-slate-800">
                    <tr>
                      <th class="py-1">進入</th>
                      <th class="py-1">艇・選手名</th>
                      <th class="py-1 text-center">展示時計</th>
                      <th class="py-1 text-center">事前/展示ST</th>
                      <th class="py-1 text-center text-teal-300">本番実ST</th>
                      <th class="py-1 text-center">ST変化</th>
                      <th class="py-1 text-center text-amber-300">1Mの実際の攻め/動き</th>
                      <th class="py-1 text-center text-sky-300">1M出口順</th>
                      <th class="py-1 text-center text-teal-300">確定着順</th>
                    </tr>
                  </thead>
                  <tbody id="boatStInputTable" class="divide-y divide-slate-800/60"></tbody>
                </table>
              </div>
            </div>

            <!-- 🌀 新設：1周1マークの実際の攻防プロセス ＆ 道中（2M以降）の逆転・推移 -->
            <div class="pt-2.5 border-t border-slate-800 space-y-2">
              <div class="flex flex-wrap items-center justify-between gap-1">
                <span class="text-[11px] font-bold text-amber-300">🌀 1マークの実際の攻防プロセス ＆ 道中逆転（映像なし・数値逆算エンジン搭載）</span>
                <button onclick="infer1MProcessFromNumbers(true)" class="text-[10px] bg-amber-400 hover:bg-amber-300 text-slate-950 font-black px-2 py-0.5 rounded shadow">
                  🤖 ST差×着順×タイムから1M攻防＆道中逆転を自動逆算
                </button>
              </div>
              <div class="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
                <div>
                  <label class="block text-slate-400 text-[10px]">① 1マークの展開トリガー(実際の攻防)</label>
                  <select id="firstMarkPattern" onchange="runReviewAnalysis()" class="w-full font-bold text-amber-200">
                    <option value="clean_in">🛡️ インが完璧先マイ・壁機能</option>
                    <option value="in_flow">🌊 インが先マイもターン膨らみ/流れ</option>
                    <option value="c2_sashi_atk">📐 2コースが鋭く差し切り/肉薄</option>
                    <option value="c2_makuri_atk">🔥 2コースがジカまくり仕掛け</option>
                    <option value="center_makuri_atk" selected>🔥 3・4コースが絞りまくり仕掛け(内被弾)</option>
                    <option value="center_nosqueeze_atk">🌊 3・4コースが絞らないまくり(ツケマイ)</option>
                    <option value="center_ms_atk">⚡ 3・4コースがまくり差し突き抜け</option>
                    <option value="outer_ms_atk">⚡ 5・6コースが外からまくり差し突き抜け</option>
                    <option value="clash_wait">💥 1Mで内と攻め艇がやり合い(展開待ち浮上)</option>
                  </select>
                </div>
                <div>
                  <label class="block text-slate-400 text-[10px]">② 道中（1周2M以降）の着順変動・逆転</label>
                  <select id="dochuOvertakeType" onchange="runReviewAnalysis()" class="w-full font-bold text-sky-200">
                    <option value="none" selected>✅ 1M出口隊形のまま確定(道中逆転なし)</option>
                    <option value="overtake_1st">🔄 1着が道中逆転(2M差し返し・抜き)</option>
                    <option value="overtake_2nd">🔄 2着が道中逆転(2番手競り・2M逆転)</option>
                    <option value="overtake_3rd">🔄 3着が道中逆転(道中追い上げ・3番手逆転)</option>
                    <option value="overtake_both">🔄 2・3着ともに道中で入れ替わり(混戦)</option>
                    <option value="accident_freeze">🚩 転覆・落水等で航走規制（追い越し禁止・着順変わらず確定）</option>
                    <option value="accident">⚠️ キャビり・不良航法・転覆等で着順変動</option>
                  </select>
                </div>
                <div>
                  <label class="block text-slate-400 text-[10px]">③ 道中逆転・浮上の主な要因</label>
                  <select id="dochuReason" onchange="runReviewAnalysis()" class="w-full font-bold text-emerald-200">
                    <option value="none" selected>ー (1Mスジ通り決着)</option>
                    <option value="turn_power">⚙️ 出足・回り足(周回気配・機力)の圧倒的差</option>
                    <option value="2m_mistake">🌊 2マークで先行艇がツケマイ失敗・流れ</option>
                    <option value="racer_skill">🎓 選手の道中さばき・実力(G1勝率)差</option>
                    <option value="bad_water">💨 波・うねり・強風でのターン乱れ</option>
                    <option value="capsize_freeze">🚩 転覆・落水・アクシデントによる航走規制（追い越し禁止・着順固定）</option>
                  </select>
                </div>
              </div>
            </div>
          </div>

          <!-- ② 事前予想の想定展開・買い目（答え合わせ＆学習用） -->
          <div class="bg-slate-900 border border-pink-500/40 rounded-xl p-3 space-y-2.5">
            <div class="flex flex-wrap items-center justify-between gap-1 border-b border-slate-800 pb-1.5">
              <h2 class="text-xs font-bold text-pink-300">🎯 ② 事前予想の想定展開・買い目（答え合わせ＆学習用）</h2>
              <span class="text-[10px] text-slate-400">単発 `1-2-3` やフォーメーション `1-23-2345` に対応</span>
            </div>

            <div class="grid grid-cols-1 gap-2 text-xs">
              <div>
                <label class="block text-slate-400 text-[10px]">事前の本命シナリオ</label>
                <select id="preExpectedScenario" onchange="runReviewAnalysis()" class="w-full font-bold text-pink-200">
                  <option value="nige">🛡️ 1コースイン逃げ本線</option>
                  <option value="sashi">📐 2・3コース差し逆転</option>
                  <option value="makuri" selected>🔥 4カド・センターまくり</option>
                  <option value="makurisashi">⚡ センターまくり差し</option>
                  <option value="tenkaimachi">⏳ 展開待ち高配当狙い</option>
                  <option value="two_pattern">🔄 イン逃げ＋非インの2パターン</option>
                </select>
              </div>
            </div>

            <div>
              <label class="block text-slate-400 text-[10px] mb-1">事前購入・予想していた3連単買い目（カンマ・スペース・フォーメーション可）</label>
              <textarea id="preBetsInput" rows="2" oninput="runReviewAnalysis()" class="w-full bg-slate-950 border border-pink-500/40 rounded p-2 text-xs font-mono text-white">1-2-4, 1-4-2, 4-5-1, 4-1-5, 4-5-2, 3-4-5</textarea>
            </div>
          </div>

          <!-- ③ 事前想定スリット vs 本番実スリット 比較ビジュアルマップ -->
          <div class="bg-slate-900 border border-slate-800 rounded-xl p-3 space-y-2">
            <div class="flex items-center justify-between">
              <h2 class="text-xs font-bold text-teal-400">📊 ③ 事前想定スリット vs 本番実スリット 比較マップ（赤破線＝4カド標準）</h2>
              <span class="text-[10px] text-slate-400">半透明＝展示/事前ST ／ 実線バッジ＝本番実ST</span>
            </div>
            <div class="bg-slate-950 border border-slate-800 rounded-lg p-2 relative overflow-hidden">
              <div class="absolute right-10 top-0 bottom-0 w-0.5 bg-teal-400 shadow-[0_0_8px_#2dd4bf] z-10"></div>
              <div class="absolute right-11 top-1 text-[9px] text-teal-300 font-bold">START</div>
              <div id="slitComparisonLanes"></div>
            </div>
          </div>
        </section>

        <!-- 右カラム (6 cols): ④結果×予想 答え合わせ総合判定 ＋ ⑤シミュレーター設定フィードバック処方箋 ＋ ⑥X/note振り返り投稿生成 ＋ ⑦レース結果・学習データ蓄積ログ -->
        <section class="lg:col-span-6 space-y-3">
          <!-- ④ 答え合わせ総合ジャッジ＆5段階敗因/勝因解剖 -->
          <div class="bg-slate-900 border-2 border-teal-500/40 rounded-xl p-3 space-y-2.5">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
              <div class="flex items-center gap-2">
                <span id="hitOrMissBadge" class="px-3 py-1 rounded font-black text-sm">解析中</span>
                <div>
                  <div id="resultSummaryTitle" class="text-xs font-bold text-white"></div>
                  <div id="roiSummaryText" class="text-[11px] font-mono text-amber-300"></div>
                </div>
              </div>
              <button onclick="saveCurrentReviewToLog()" class="bg-teal-500 hover:bg-teal-400 text-slate-950 font-black text-xs px-3 py-1.5 rounded shadow">
                💾 レース結果を学習データに蓄積
              </button>
            </div>
            <div id="saveReviewToast" class="hidden text-[11px] font-bold text-emerald-200 bg-emerald-950/80 border border-emerald-500/60 rounded px-2.5 py-1.5"></div>

            <!-- 🔍 Phase 3: ハズレ理由自動分析（Miss Reason Analysis） -->
            <div id="missReasonAnalysisBox" class="hidden text-xs bg-rose-950/40 border border-rose-500/50 rounded-lg p-2.5 space-y-1.5"></div>

            <!-- 5段階解剖レポート -->
            <div id="retrospectiveDetailBox" class="text-xs leading-relaxed text-slate-200 bg-slate-950/90 border border-slate-800 rounded-lg p-3 space-y-2.5"></div>
          </div>

          <!-- ⑤ 予想シミュレーター（PHASE 2 PRO）への改善フィードバック処方箋 -->
          <div class="bg-slate-900 border border-amber-500/40 rounded-xl p-3 space-y-2">
            <div class="flex items-center justify-between">
              <h2 class="text-xs font-bold text-amber-300">🛠️ ⑤ 次レースに向けた「予想シミュレーター」設定調整処方箋</h2>
              <a href="https://bdkzgfy4igpjbzjachuzwu.streamlit.app/" target="_blank" rel="noopener" class="text-[10px] bg-sky-500 hover:bg-sky-400 text-slate-950 font-black px-2 py-0.5 rounded">🚤 予想シミュレーターを開く ↗</a>
            </div>
            <div id="simulatorPrescriptionBox" class="text-xs leading-relaxed text-slate-200 bg-slate-950/80 border border-slate-800 rounded-lg p-2.5 space-y-1.5"></div>
          </div>

          <!-- ⑥ X (@Boatrace__daisu) & note 振り返り・的中報告／検証レポート出力 -->
          <div class="bg-slate-900 border-2 border-sky-500/40 rounded-xl p-3 space-y-2">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 class="text-xs font-bold text-sky-300">📝 ⑥ X (旧Twitter) ＆ note用「レース後振り返り・的中/検証レポート」自動生成</h2>
                <span class="text-[10px] text-slate-400">的中時は「展開読みの的中報告」、不的中時はフォロワーの信頼を高める「1M原因検証ログ」を出力</span>
              </div>
              <div class="flex items-center gap-1.5 text-xs">
                <select id="postReportMode" onchange="runReviewAnalysis()" class="font-bold text-sky-200">
                  <option value="auto" selected>🤖 的中/不的中に応じて自動切替</option>
                  <option value="x_hit">🎉 X用：的中＆展開完全一致報告</option>
                  <option value="x_verify">🔬 X用：1Mスリット＆展開検証ログ</option>
                  <option value="note_retro">📓 note追記・振り返り記事用(長文)</option>
                </select>
                <button onclick="copyRetroReport()" class="bg-sky-500 hover:bg-sky-400 text-slate-950 font-black px-2.5 py-1 rounded text-[11px] shadow">
                  📋 コピー
                </button>
                <button onclick="openRetroXIntent()" class="bg-slate-950 hover:bg-slate-800 text-white border border-slate-500 font-black px-2.5 py-1 rounded text-[11px] shadow">
                  𝕏 Xで投稿
                </button>
                <span id="retroXCharBadge" class="text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">0字</span>
              </div>
            </div>
            <div id="copyRetroToast" class="hidden text-[11px] text-emerald-300 bg-emerald-950/70 border border-emerald-700/50 rounded px-2 py-1">
              振り返りレポートをクリップボードにコピーしました！
            </div>
            <textarea id="retroReportTextarea" rows="13" oninput="updateRetroXCharCounter()" class="w-full bg-slate-950 border border-slate-700 focus:border-sky-400 rounded-lg p-2.5 text-[11px] font-mono text-slate-100 leading-relaxed focus:outline-none"></textarea>
          </div>

          <!-- ⑦ 累計レース結果ログ ＆ シミュレーター学習データ蓄積 -->
          <div class="bg-slate-900 border border-slate-800 rounded-xl p-3 space-y-2">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-1.5">
              <div>
                <h2 class="text-xs font-bold text-emerald-400">📈 ⑦ 累計レース結果ログ ＆ シミュレーター学習データ蓄積</h2>
                <span id="logStatsSummary" class="text-[11px] font-mono text-slate-300">保存履歴: 0件</span>
              </div>
              <div class="flex items-center gap-1.5">
                <button onclick="exportLearnedParamsToSimulator()" class="text-[11px] bg-amber-400 hover:bg-amber-300 text-slate-950 font-black px-2.5 py-1 rounded shadow">
                  🧠 蓄積データから学習パラメータを生成・コピー
                </button>
                <button onclick="clearReviewLogs()" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-400 px-2 py-0.5 rounded">履歴クリア</button>
              </div>
            </div>
            <div id="learnedFeedbackBanner" class="bg-indigo-950/70 border border-indigo-500/40 rounded-lg p-2 text-[11px] text-indigo-200 space-y-1">
              <div class="font-bold text-amber-300">🧠 蓄積データ自動学習ステータス（シミュレーター連携）</div>
              <div id="learnedParamsPreview">レース履歴を保存すると、決まり手傾向・STズレ・3着抜けパターンを統計処理し、予想シミュレーター用の最適パラメータを自動算出します。</div>
            </div>
            <div id="reviewLogsContainer" class="space-y-1.5 max-h-[220px] overflow-y-auto text-xs"></div>
          </div>
        </section>
      </div>
    </main>

    <script>
      let reviewBoats = {};
      let reviewLogs = [];
      const INJECTED_SERVER_LOGS = []; // __INJECTED_SERVER_LOGS_MARKER__

      function safeGetStorage(key) {
        try { const v = window.localStorage.getItem(key); if (v !== null) return v; } catch (e) {}
        try { if (window.parent && window.parent !== window && window.parent.localStorage) { const v = window.parent.localStorage.getItem(key); if (v !== null) return v; } } catch (e) {}
        try { const v = window.sessionStorage.getItem(key); if (v !== null) return v; } catch (e) {}
        try { if (window.parent && window.parent.__BOATRACE_MEM_STORE__ && key in window.parent.__BOATRACE_MEM_STORE__) return window.parent.__BOATRACE_MEM_STORE__[key]; } catch (e) {}
        try { if (window.__BOATRACE_MEM_STORE__ && key in window.__BOATRACE_MEM_STORE__) return window.__BOATRACE_MEM_STORE__[key]; } catch (e) {}
        return null;
      }

      function safeSetStorage(key, val) {
        try { window.localStorage.setItem(key, val); } catch (e) {}
        try { if (window.parent && window.parent !== window && window.parent.localStorage) window.parent.localStorage.setItem(key, val); } catch (e) {}
        try { window.sessionStorage.setItem(key, val); } catch (e) {}
        try {
          if (window.parent) {
            window.parent.__BOATRACE_MEM_STORE__ = window.parent.__BOATRACE_MEM_STORE__ || {};
            window.parent.__BOATRACE_MEM_STORE__[key] = val;
          }
        } catch (e) {}
        window.__BOATRACE_MEM_STORE__ = window.__BOATRACE_MEM_STORE__ || {};
        window.__BOATRACE_MEM_STORE__[key] = val;
      }

      function safeRemoveStorage(key) {
        try { window.localStorage.removeItem(key); } catch (e) {}
        try { if (window.parent && window.parent !== window && window.parent.localStorage) window.parent.localStorage.removeItem(key); } catch (e) {}
        try { window.sessionStorage.removeItem(key); } catch (e) {}
        try { if (window.parent && window.parent.__BOATRACE_MEM_STORE__) delete window.parent.__BOATRACE_MEM_STORE__[key]; } catch (e) {}
        if (window.__BOATRACE_MEM_STORE__) delete window.__BOATRACE_MEM_STORE__[key];
      }

      const VENUE_CODE_TO_NAME = {
        "01": "桐生", "02": "戸田", "03": "江戸川", "04": "平和島", "05": "多摩川", "06": "浜名湖",
        "07": "蒲郡", "08": "常滑", "09": "津", "10": "三国", "11": "びわこ", "12": "住之江",
        "13": "尼崎", "14": "鳴門", "15": "丸亀", "16": "児島", "17": "宮島", "18": "徳山",
        "19": "下関", "20": "若松", "21": "芦屋", "22": "福岡", "23": "唐津", "24": "大村"
      };

      const KIMARITE_LABELS = {
        nige: "逃げ",
        sashi: "差し",
        makuri: "まくり",
        makurisashi: "まくり差し",
        nuki: "抜き",
        megumare: "恵まれ"
      };

      function loadSampleCase(mode) {
        if (mode === "makuri_hit") {
          document.getElementById("revVenue").value = "平和島";
          if (document.getElementById("revSeriesName")) document.getElementById("revSeriesName").value = "G1トーキョー・ベイ・カップ";
          document.getElementById("revRaceNo").value = "12";
          document.getElementById("revGrade").value = "G1";
          document.getElementById("fin1").value = "4";
          document.getElementById("fin2").value = "5";
          document.getElementById("fin3").value = "1";
          document.getElementById("actualKimarite").value = "makuri";
          document.getElementById("payoutYen").value = "4820";
          document.getElementById("payoutPop").value = "18";
          document.getElementById("payout2tYen").value = "1450";
          document.getElementById("actualWindDir").value = "向かい風";
          document.getElementById("actualWindSpeed").value = "4";
          document.getElementById("actualKado").value = "4";
          document.getElementById("preExpectedScenario").value = "two_pattern";
          document.getElementById("preBetsInput").value = "1-2-4, 1-4-2, 4-5-1, 4-1-5, 4-5-2, 3-4-5";

          document.getElementById("firstMarkPattern").value = "center_makuri_atk";
          document.getElementById("dochuOvertakeType").value = "overtake_3rd";
          document.getElementById("dochuReason").value = "turn_power";
          reviewBoats = {
            1: { id: 1, course: 1, name: "白井 英治", exTime: 6.75, preSt: 0.11, actualSt: 0.14, m1Action: "被弾・残し", m1Rank: 4, rank: 3 },
            2: { id: 2, course: 2, name: "瓜生 正義", exTime: 6.79, preSt: 0.14, actualSt: 0.16, m1Action: "引き波被弾", m1Rank: 5, rank: 4 },
            3: { id: 3, course: 3, name: "澤田 尚也", exTime: 6.77, preSt: 0.14, actualSt: 0.21, m1Action: "凹み・壁崩壊", m1Rank: 6, rank: 5 },
            4: { id: 4, course: 4, name: "大峯 豊", exTime: 6.71, preSt: 0.12, actualSt: 0.08, m1Action: "まくり敢行", m1Rank: 1, rank: 1 },
            5: { id: 5, course: 5, name: "篠崎 仁志", exTime: 6.75, preSt: 0.13, actualSt: 0.11, m1Action: "まくり差し連動", m1Rank: 2, rank: 2 },
            6: { id: 6, course: 6, name: "吉田 裕平", exTime: 6.82, preSt: 0.15, actualSt: 0.15, m1Action: "展開待ち最内", m1Rank: 3, rank: 6 }
          };
        } else if (mode === "sashi_miss") {
          document.getElementById("revVenue").value = "福岡";
          document.getElementById("revRaceNo").value = "11";
          document.getElementById("revGrade").value = "G1";
          document.getElementById("fin1").value = "2";
          document.getElementById("fin2").value = "1";
          document.getElementById("fin3").value = "5";
          document.getElementById("actualKimarite").value = "sashi";
          document.getElementById("payoutYen").value = "3640";
          document.getElementById("payoutPop").value = "14";
          document.getElementById("payout2tYen").value = "920";
          document.getElementById("actualWindDir").value = "追い風";
          document.getElementById("actualWindSpeed").value = "5";
          document.getElementById("actualKado").value = "4";
          document.getElementById("preExpectedScenario").value = "nige";
          document.getElementById("preBetsInput").value = "1-2-3, 1-2-4, 1-3-2, 1-3-4, 1-4-2, 1-4-3";

          document.getElementById("firstMarkPattern").value = "c2_sashi_atk";
          document.getElementById("dochuOvertakeType").value = "none";
          document.getElementById("dochuReason").value = "none";
          reviewBoats = {
            1: { id: 1, course: 1, name: "峰 竜太", exTime: 6.78, preSt: 0.12, actualSt: 0.13, m1Action: "先マイ膨らみ", m1Rank: 2, rank: 2 },
            2: { id: 2, course: 2, name: "毒島 誠", exTime: 6.74, preSt: 0.13, actualSt: 0.11, m1Action: "1M差し抜け", m1Rank: 1, rank: 1 },
            3: { id: 3, course: 3, name: "馬場 貴也", exTime: 6.76, preSt: 0.14, actualSt: 0.14, m1Action: "外マイ流れ", m1Rank: 4, rank: 4 },
            4: { id: 4, course: 4, name: "桐生 順平", exTime: 6.79, preSt: 0.15, actualSt: 0.16, m1Action: "差し届かず", m1Rank: 5, rank: 5 },
            5: { id: 5, course: 5, name: "茅原 悠紀", exTime: 6.75, preSt: 0.14, actualSt: 0.13, m1Action: "展開待ち最内", m1Rank: 3, rank: 3 },
            6: { id: 6, course: 6, name: "池田 浩二", exTime: 6.81, preSt: 0.16, actualSt: 0.17, m1Action: "展開待ち", m1Rank: 6, rank: 6 }
          };
        } else if (mode === "makurisashi_hit") {
          document.getElementById("revVenue").value = "尼崎";
          if (document.getElementById("revSeriesName")) document.getElementById("revSeriesName").value = "G1尼崎センプルカップ";
          document.getElementById("revRaceNo").value = "12";
          document.getElementById("revGrade").value = "G1";
          document.getElementById("fin1").value = "3";
          document.getElementById("fin2").value = "1";
          document.getElementById("fin3").value = "5";
          document.getElementById("actualKimarite").value = "makurisashi";
          document.getElementById("payoutYen").value = "5420";
          document.getElementById("payout2tYen").value = "1680";
          document.getElementById("payoutPop").value = "18";
          document.getElementById("actualWindDir").value = "向かい風";
          document.getElementById("actualWindSpeed").value = "3";
          document.getElementById("actualKado").value = "4";
          document.getElementById("preExpectedScenario").value = "makurisashi";
          document.getElementById("preBetsInput").value = "3-1-2, 3-1-4, 3-1-5, 3-4-1, 3-4-5, 1-3-5";
          document.getElementById("firstMarkPattern").value = "center_ms_atk";
          document.getElementById("dochuOvertakeType").value = "none";
          document.getElementById("dochuReason").value = "none";
          reviewBoats = {
            1: { id: 1, course: 1, name: "峰 竜太", exTime: 6.77, preSt: 0.13, actualSt: 0.14, m1Action: "先マイ膨らみ", m1Rank: 2, rank: 2 },
            2: { id: 2, course: 2, name: "毒島 誠", exTime: 6.80, preSt: 0.16, actualSt: 0.18, m1Action: "差し追走", m1Rank: 4, rank: 4 },
            3: { id: 3, course: 3, name: "桐生 順平", exTime: 6.71, preSt: 0.11, actualSt: 0.10, m1Action: "まくり差し一閃", m1Rank: 1, rank: 1 },
            4: { id: 4, course: 4, name: "池田 浩二", exTime: 6.76, preSt: 0.14, actualSt: 0.15, m1Action: "外マイ", m1Rank: 5, rank: 5 },
            5: { id: 5, course: 5, name: "茅原 悠紀", exTime: 6.73, preSt: 0.13, actualSt: 0.12, m1Action: "展開待ち最内", m1Rank: 3, rank: 3 },
            6: { id: 6, course: 6, name: "丸野 一樹", exTime: 6.83, preSt: 0.18, actualSt: 0.19, m1Action: "引き波被弾", m1Rank: 6, rank: 6 }
          };
        } else {
          document.getElementById("revVenue").value = "大村";
          if (document.getElementById("revSeriesName")) document.getElementById("revSeriesName").value = "SGグランプリシリーズ";
          document.getElementById("revRaceNo").value = "12";
          document.getElementById("revGrade").value = "SG";
          document.getElementById("fin1").value = "1";
          document.getElementById("fin2").value = "2";
          document.getElementById("fin3").value = "4";
          document.getElementById("actualKimarite").value = "nige";
          document.getElementById("payoutYen").value = "980";
          document.getElementById("payoutPop").value = "2";
          document.getElementById("payout2tYen").value = "380";
          document.getElementById("actualWindDir").value = "無風";
          document.getElementById("actualWindSpeed").value = "1";
          document.getElementById("actualKado").value = "4";
          document.getElementById("preExpectedScenario").value = "nige";
          document.getElementById("preBetsInput").value = "1-2-4, 1-4-2, 1-2-3, 1-3-2";

          document.getElementById("firstMarkPattern").value = "clean_in";
          document.getElementById("dochuOvertakeType").value = "none";
          document.getElementById("dochuReason").value = "none";
          reviewBoats = {
            1: { id: 1, course: 1, name: "白井 英治", exTime: 6.72, preSt: 0.11, actualSt: 0.09, m1Action: "先マイ逃走", m1Rank: 1, rank: 1 },
            2: { id: 2, course: 2, name: "瓜生 正義", exTime: 6.76, preSt: 0.13, actualSt: 0.12, m1Action: "差し追走", m1Rank: 2, rank: 2 },
            3: { id: 3, course: 3, name: "澤田 尚也", exTime: 6.79, preSt: 0.14, actualSt: 0.15, m1Action: "外マイ", m1Rank: 4, rank: 4 },
            4: { id: 4, course: 4, name: "大峯 豊", exTime: 6.74, preSt: 0.13, actualSt: 0.12, m1Action: "二番差し", m1Rank: 3, rank: 3 },
            5: { id: 5, course: 5, name: "篠崎 仁志", exTime: 6.80, preSt: 0.15, actualSt: 0.15, m1Action: "展開待ち", m1Rank: 5, rank: 5 },
            6: { id: 6, course: 6, name: "吉田 裕平", exTime: 6.82, preSt: 0.16, actualSt: 0.17, m1Action: "最内差し", m1Rank: 6, rank: 6 }
          };
        }

        renderBoatStTable();
        runReviewAnalysis();
      }

      async function fetchViaCorsProxy(targetUrl) {
        const proxies = [
          async (u) => {
            const r = await fetch(`https://corsproxy.io/?url=${encodeURIComponent(u)}`, { signal: AbortSignal.timeout(7000) });
            return r.ok ? await r.text() : null;
          },
          async (u) => {
            const r = await fetch(`https://api.allorigins.win/get?url=${encodeURIComponent(u)}`, { signal: AbortSignal.timeout(7000) });
            if (!r.ok) return null;
            const j = await r.json();
            return j && j.contents ? j.contents : null;
          },
          async (u) => {
            const r = await fetch(`https://api.allorigins.win/raw?url=${encodeURIComponent(u)}`, { signal: AbortSignal.timeout(7000) });
            return r.ok ? await r.text() : null;
          },
          async (u) => {
            const r = await fetch(`https://api.codetabs.com/v1/proxy?quest=${encodeURIComponent(u)}`, { signal: AbortSignal.timeout(7000) });
            return r.ok ? await r.text() : null;
          }
        ];
        for (const fn of proxies) {
          try {
            const txt = await fn(targetUrl);
            if (txt && txt.length > 500) return txt;
          } catch (e) {}
        }
        return null;
      }

      async function autoFetchOfficialResultFromWeb() {
        const dateVal = (document.getElementById("fetchDateInput").value || "").replace(/-/g, "");
        const jcd = document.getElementById("fetchVenueCode").value || "04";
        const rno = document.getElementById("fetchRno").value || "12";
        const msgEl = document.getElementById("autoFetchMsg");
        const vName = VENUE_CODE_TO_NAME[jcd] || "平和島";

        msgEl.textContent = `⏳ BOAT RACE公式から ${dateVal} ${vName} ${rno}R の確定結果・配当を取得中...`;
        document.getElementById("revVenue").value = vName;
        document.getElementById("revRaceNo").value = String(rno);

        const resUrl = `https://www.boatrace.jp/owpc/pc/race/raceresult?rno=${rno}&jcd=${jcd}&hd=${dateVal}`;
        const befUrl = `https://www.boatrace.jp/owpc/pc/race/beforeinfo?rno=${rno}&jcd=${jcd}&hd=${dateVal}`;

        const [resHtml, befHtml] = await Promise.all([
          fetchViaCorsProxy(resUrl),
          fetchViaCorsProxy(befUrl)
        ]);

        if (!resHtml) {
          msgEl.textContent = `⚠️ ブラウザ経由の取得がブロックされました。上のStreamlitバーの「🏁 公式結果・配当・実ST 自動取得」ボタン（サーバー直結）を押すと確実に取得できます！`;
          return;
        }

        const parser = new DOMParser();
        if (befHtml) {
          const befDoc = parser.parseFromString(befHtml, "text/html");
          befDoc.querySelectorAll("div.table1 table tbody.is-fs12").forEach(tb => {
            const firstRow = tb.querySelector("tr");
            if (!firstRow) return;
            const tds = firstRow.querySelectorAll("td");
            if (tds.length >= 5) {
              const bNo = parseInt(tds[0].textContent.trim(), 10);
              const nm = tds[2].textContent.replace(/\s+/g, " ").trim();
              const exM = tds[4].textContent.match(/[67]\.\d{2}/);
              if (reviewBoats[bNo]) {
                if (nm) reviewBoats[bNo].name = nm;
                if (exM) reviewBoats[bNo].exTime = parseFloat(exM[0]);
              }
            }
          });
          befDoc.querySelectorAll("div.table1_boatImage1").forEach(box => {
            const nEl = box.querySelector(".table1_boatImage1Number");
            const tEl = box.querySelector(".table1_boatImage1Time");
            if (nEl && tEl) {
              const bNo = parseInt(nEl.textContent.trim(), 10);
              const stM = tEl.textContent.replace(/[FL]/g, "").trim().match(/\.?\d{2}/);
              if (reviewBoats[bNo] && stM) {
                const raw = stM[0];
                reviewBoats[bNo].preSt = parseFloat(raw.startsWith(".") ? "0" + raw : raw);
              }
            }
          });
        }

        const resDoc = parser.parseFromString(resHtml, "text/html");
        const h2Title = resDoc.querySelector("div.heading2_title h2");
        if (h2Title && document.getElementById("revSeriesName")) {
          const t = h2Title.textContent.replace(/\s+/g, " ").trim();
          if (t) document.getElementById("revSeriesName").value = t;
        }
        const fullText = resDoc.body.textContent.replace(/\s+/g, " ");
        if (fullText.includes("データがありません")) {
          msgEl.textContent = `⚠️ ${dateVal} ${vName} ${rno}R は結果未確定または非開催です。`;
          return;
        }

        // 着順・選手名解析
        const finishOrders = [];
        resDoc.querySelectorAll("div.table1 table tbody tr").forEach(tr => {
          const tds = Array.from(tr.querySelectorAll("td")).map(td => td.textContent.replace(/\s+/g, " ").trim());
          const td0 = tds[0] ? tds[0].normalize("NFKC") : ""; const td1 = tds[1] ? tds[1].normalize("NFKC") : "";
          if (tds.length >= 4 && /^[1-6]$/.test(td0) && /^[1-6]$/.test(td1)) {
            const rk = parseInt(td0, 10);
            const bNo = parseInt(td1, 10);
            finishOrders.push({ rk, bNo });
            if (reviewBoats[bNo]) {
              reviewBoats[bNo].rank = rk;
              const nmParts = tds[2].split(/\s+/).filter(x => !/^\d{4}$/.test(x));
              if (nmParts.length > 0) reviewBoats[bNo].name = nmParts.join(" ");
            }
          }
        });
        finishOrders.sort((a, b) => a.rk - b.rk);
        if (finishOrders.length >= 3) {
          document.getElementById("fin1").value = String(finishOrders[0].bNo);
          document.getElementById("fin2").value = String(finishOrders[1].bNo);
          document.getElementById("fin3").value = String(finishOrders[2].bNo);
        }

        // 本番スリットST解析
        resDoc.querySelectorAll("div.table1_boatImage1").forEach((box, idx) => {
          const nEl = box.querySelector(".table1_boatImage1Number");
          const tEl = box.querySelector(".table1_boatImage1Time");
          if (nEl) {
            const bNo = parseInt(nEl.textContent.trim(), 10);
            if (reviewBoats[bNo]) {
              reviewBoats[bNo].course = idx + 1;
              if (tEl) {
                const stM = tEl.textContent.match(/0?\.\d{2}/);
                if (stM) {
                  const s = stM[0];
                  reviewBoats[bNo].actualSt = parseFloat(s.startsWith(".") ? "0" + s : s);
                }
              }
            }
          }
        });

        // 決まり手解析
        if (fullText.includes("まくり差し")) document.getElementById("actualKimarite").value = "makurisashi";
        else if (fullText.includes("まくり")) document.getElementById("actualKimarite").value = "makuri";
        else if (fullText.includes("差し")) document.getElementById("actualKimarite").value = "sashi";
        else if (fullText.includes("抜き")) document.getElementById("actualKimarite").value = "nuki";
        else if (fullText.includes("恵まれ")) document.getElementById("actualKimarite").value = "megumare";
        else document.getElementById("actualKimarite").value = "nige";

        // 払戻金（3連単・2連単・人気）の確実な抽出
        const payoutSpans = Array.from(resDoc.querySelectorAll("span.is-payout1"))
          .map(el => parseInt(el.textContent.replace(/[^\d]/g, ""), 10))
          .filter(n => Number.isFinite(n) && n >= 100);
        if (payoutSpans.length >= 1) {
          document.getElementById("payoutYen").value = payoutSpans[0];
        } else {
          const m3 = fullText.match(/3連単[\s\S]{1,80}?¥\s*([\d,]+)/);
          if (m3) document.getElementById("payoutYen").value = parseInt(m3[1].replace(/,/g, ""), 10);
        }
        const m2 = fullText.match(/2連単[\s\S]{1,80}?¥\s*([\d,]+)/);
        if (m2) document.getElementById("payout2tYen").value = parseInt(m2[1].replace(/,/g, ""), 10);

        const popM = fullText.match(/3連単[\s\S]{1,80}?¥\s*[\d,]+\s+(\d{1,3})\b/);
        if (popM) document.getElementById("payoutPop").value = parseInt(popM[1], 10);

        const windM = fullText.match(/風速\s*(\d+)\s*m/);
        if (windM) document.getElementById("actualWindSpeed").value = parseInt(windM[1], 10);

        infer1MProcessFromNumbers(false);
        renderBoatStTable();
        runReviewAnalysis();
        msgEl.textContent = `✅ 公式結果＆配当を自動反映しました！（確定: ${document.getElementById("fin1").value}-${document.getElementById("fin2").value}-${document.getElementById("fin3").value} ／ 3連単 ${Number(document.getElementById("payoutYen").value).toLocaleString()}円）`;
      }


      function infer1MProcessFromNumbers(triggerRun = true) {
        const f1 = Number(document.getElementById("fin1").value);
        const f2 = Number(document.getElementById("fin2").value);
        const f3 = Number(document.getElementById("fin3").value);
        const kim = document.getElementById("actualKimarite").value;
        const arr = Object.values(reviewBoats);
        if (arr.length < 6) return;

        // 1. 本番STと着順の乖離から「仕掛け不発（やり合い）」「壁崩壊」「引き波被弾」を数値逆算
        const c1 = arr.find(x => x.course === 1) || reviewBoats[1];
        const c2 = arr.find(x => x.course === 2) || reviewBoats[2];
        const c3 = arr.find(x => x.course === 3) || reviewBoats[3];
        const c4 = arr.find(x => x.course === 4) || reviewBoats[4];
        const wBoat = reviewBoats[f1];

        // センター勢がST踏み込んだのに4〜6着に沈み、差し・まくり差し決着になった場合＝「1Mやり合い（抵抗）発生」
        const centerChargedAndSank = [c3, c4].some(x => x && x.actualSt <= c1.actualSt - 0.02 && x.rank >= 4 && c1.rank >= 3);

        if (kim === "nige") {
          document.getElementById("firstMarkPattern").value = "clean_in";
        } else if (kim === "sashi" && wBoat?.course === 2) {
          document.getElementById("firstMarkPattern").value = c1.rank === 2 ? "in_flow" : "c2_sashi_atk";
        } else if (kim === "makuri" && wBoat?.course === 2) {
          document.getElementById("firstMarkPattern").value = "c2_makuri_atk";
        } else if (centerChargedAndSank) {
          document.getElementById("firstMarkPattern").value = "clash_wait";
        } else if (kim === "makuri") {
          document.getElementById("firstMarkPattern").value = "center_makuri_atk";
        } else if (kim === "makurisashi") {
          document.getElementById("firstMarkPattern").value = (wBoat && wBoat.course >= 5) ? "outer_ms_atk" : "center_ms_atk";
        } else if (kim === "nuki") {
          document.getElementById("firstMarkPattern").value = "in_flow";
        }

        // 2. 道中逆転の自動推論（決まり手が「抜き」または展示時計上位艇がスジ外から2・3着に食い込んだ場合）
        if (kim === "nuki") {
          document.getElementById("dochuOvertakeType").value = "overtake_1st";
          document.getElementById("dochuReason").value = "turn_power";
        } else {
          const b3Obj = reviewBoats[f3];
          const exSorted = [...arr].sort((a, b) => a.exTime - b.exTime);
          if (b3Obj && (b3Obj.exTime <= exSorted[1].exTime || b3Obj.course === 1 && kim === "makuri")) {
            document.getElementById("dochuOvertakeType").value = "overtake_3rd";
            document.getElementById("dochuReason").value = "turn_power";
          } else {
            document.getElementById("dochuOvertakeType").value = "none";
            document.getElementById("dochuReason").value = "none";
          }
        }

        // 3. 6艇それぞれの1Mアクションと1M出口順位をST・コース・確定着順から自動推定
        arr.forEach(d => {
          const prevCourseBoat = arr.find(x => x.course === d.course - 1);
          const allActualSts = arr.map(x => x.actualSt).filter(v => Number.isFinite(v));
          const fieldAvgSt = allActualSts.length ? allActualSts.reduce((s, v) => s + v, 0) / allActualSts.length : 0.15;
          const isDoka = d.actualSt >= 0.23 || (d.actualSt >= 0.19 && (d.actualSt - fieldAvgSt) >= 0.05);

          if (d.id === f1) {
            if (kim === "nige") d.m1Action = "先マイ逃走";
            else if (kim === "makuri") d.m1Action = "まくり敢行";
            else if (kim === "makurisashi") d.m1Action = "まくり差し一閃";
            else if (kim === "sashi") d.m1Action = "1M差し抜け";
            else d.m1Action = "差し追走";
            d.m1Rank = kim === "nuki" ? 2 : 1;
          } else if (isDoka && d.rank >= 4) {
            d.m1Action = "凹み・壁崩壊";
            d.m1Rank = d.rank;
          } else if (d.course >= 3 && d.actualSt <= c1.actualSt - 0.02 && d.rank >= 4) {
            d.m1Action = "まくり不発(抵抗被弾)";
            d.m1Rank = 4;
          } else if (d.course === 1 && d.rank >= 2) {
            d.m1Action = kim === "makuri" ? "引き波被弾" : "先マイ膨らみ";
            d.m1Rank = kim === "nuki" ? 1 : (kim === "makuri" && d.rank === 3 ? 4 : d.rank);
          } else if (d.rank <= 3) {
            if (d.course >= 5 || (kim === "makuri" && d.course > wBoat.course + 1)) {
              d.m1Action = "展開待ち最内";
            } else if (kim === "makuri" && d.course === wBoat.course + 1) {
              d.m1Action = "まくり差し連動";
            } else if (d.course === 2) {
              d.m1Action = "差し追走";
            } else {
              d.m1Action = "二番差し";
            }
            d.m1Rank = d.rank;
          } else {
            d.m1Action = d.course < (wBoat?.course || 1) ? "引き波被弾" : "外マイ";
            d.m1Rank = d.rank;
          }
        });

        renderBoatStTable();
        if (triggerRun) runReviewAnalysis();
      }

      function renderBoatStTable() {
        const tbody = document.getElementById("boatStInputTable");
        tbody.innerHTML = "";
        for (let b = 1; b <= 6; b++) {
          const d = reviewBoats[b];
          const diff = d.actualSt - d.preSt;
          const diffStr = (diff >= 0 ? "+" : "") + diff.toFixed(2);
          const diffCls = diff <= -0.02 ? "text-amber-300 font-bold" : diff >= 0.03 ? "text-rose-400 font-bold" : "text-slate-400";
          const fieldStArr = Object.values(reviewBoats).map(x => x.actualSt).filter(v => Number.isFinite(v));
          const fAvg = fieldStArr.length ? fieldStArr.reduce((s, v) => s + v, 0) / fieldStArr.length : 0.15;
          const isTrueDoka = d.actualSt >= 0.23 || (d.actualSt >= 0.19 && (d.actualSt - fAvg) >= 0.05);
          const diffLabel = isTrueDoka ? "⚠️ドカ遅れ" : diff <= -0.03 ? "🚀踏み込み" : diff >= 0.04 ? "📉展示より慎重" : "展示通り";

          tbody.innerHTML += `
          <tr>
            <td class="py-1 font-bold text-slate-300">${d.course}C</td>
            <td class="py-1 flex items-center gap-1.5">
              <span class="boat-${b} w-5 h-5 rounded text-[11px] font-black flex items-center justify-center">${b}</span>
              <input type="text" value="${d.name}" onchange="updateRevBoat(${b},'name',this.value)" class="w-24 bg-slate-950 px-1 py-0.5 text-xs font-bold" />
            </td>
            <td class="py-1 text-center"><input type="number" step="0.01" value="${d.exTime.toFixed(2)}" onchange="updateRevBoat(${b},'exTime',parseFloat(this.value))" class="w-14 text-center font-mono" /></td>
            <td class="py-1 text-center"><input type="number" step="0.01" value="${d.preSt.toFixed(2)}" onchange="updateRevBoat(${b},'preSt',parseFloat(this.value))" class="w-14 text-center font-mono text-slate-300" /></td>
            <td class="py-1 text-center"><input type="number" step="0.01" value="${d.actualSt.toFixed(2)}" onchange="updateRevBoat(${b},'actualSt',parseFloat(this.value))" class="w-14 text-center font-mono text-teal-300 font-bold" /></td>
            <td class="py-1 text-center font-mono text-[10px] ${diffCls}">${diffStr} (${diffLabel})</td>
            <td class="py-1 text-center">
              <select onchange="updateRevBoat(${b},'m1Action',this.value)" class="text-[10px] py-0.5 px-1 text-amber-200">
                ${["先マイ逃走","先マイ膨らみ","まくり敢行","まくり不発(抵抗被弾)","まくり差し一閃","まくり差し連動","1M差し抜け","差し追走","二番差し","外マイ","展開待ち最内","引き波被弾","凹み・壁崩壊"].map(act => `<option value="${act}" ${(d.m1Action || "差し追走") === act ? "selected" : ""}>${act}</option>`).join("")}
              </select>
            </td>
            <td class="py-1 text-center"><input type="number" min="1" max="6" value="${d.m1Rank ?? d.rank}" onchange="updateRevBoat(${b},'m1Rank',parseInt(this.value,10))" class="w-10 text-center font-bold text-sky-300" title="1周1M出口時点の順位" /></td>
            <td class="py-1 text-center"><input type="number" min="1" max="6" value="${d.rank}" onchange="updateRevBoat(${b},'rank',parseInt(this.value,10))" class="w-10 text-center font-bold text-teal-300" title="最終確定着順" /></td>
          </tr>`;
        }
      }

      function updateRevBoat(b, key, val) {
        reviewBoats[b][key] = val;
        renderBoatStTable();
        runReviewAnalysis();
      }

      function parseUserBets(rawStr) {
        if (!rawStr) return [];
        const tokens = rawStr.replace(/、|，|\n|\r|\t/g, ",").split(/[,\s]+/).map(s => s.trim()).filter(Boolean);
        const comboSet = new Set();
        const expandDigits = (part) => {
          if (part === "全" || part === "9" || part.toUpperCase() === "ALL") return [1, 2, 3, 4, 5, 6];
          return [...part.matchAll(/[1-6]/g)].map(m => Number(m[0]));
        };
        tokens.forEach(tok => {
          const parts = tok.split(/[-=→>]/);
          if (parts.length === 3) {
            const p1 = expandDigits(parts[0]), p2 = expandDigits(parts[1]), p3 = expandDigits(parts[2]);
            p1.forEach(a => p2.forEach(b => p3.forEach(c => {
              if (a !== b && b !== c && a !== c) comboSet.add(`${a}-${b}-${c}`);
            })));
          } else if (/^[1-6]{3}$/.test(tok)) {
            const a = Number(tok[0]), b = Number(tok[1]), c = Number(tok[2]);
            if (a !== b && b !== c && a !== c) comboSet.add(`${a}-${b}-${c}`);
          }
        });
        return Array.from(comboSet);
      }

      function renderSlitComparison() {
        const container = document.getElementById("slitComparisonLanes");
        const kado = Number(document.getElementById("actualKado").value || 4);
        container.innerHTML = "";
        for (let b = 1; b <= 6; b++) {
          const d = reviewBoats[b];
          const preLeft = Math.max(12, Math.min(72, 42 + (0.16 - d.preSt) * 280));
          const actLeft = Math.max(12, Math.min(75, 42 + (0.16 - d.actualSt) * 280));
          const diff = d.actualSt - d.preSt;
          const badge = diff <= -0.02 ? "🚀本番踏み込み" : diff >= 0.03 ? "⚠️本番凹み" : "";
          container.innerHTML += `
          <div class="slit-lane ${d.course === kado ? "kado-line" : ""}">
            <span class="text-[10px] text-slate-400 w-12 pl-1 font-mono">${d.course}C</span>
            <div style="left:${preLeft}%;" class="absolute flex items-center opacity-35 pointer-events-none">
              <span class="boat-${b} px-1.5 py-0.5 rounded text-[10px] font-bold">${b}</span>
              <span class="text-[9px] text-slate-300 ml-1">展.${Math.round(d.preSt * 100).toString().padStart(2, "0")}</span>
            </div>
            <div style="left:${actLeft}%;" class="absolute flex items-center gap-1.5 z-10">
              <span class="boat-${b} px-2 py-0.5 rounded text-xs font-black shadow">${b}</span>
              <span class="text-[11px] font-bold text-white whitespace-nowrap">${d.name.replace(/\s+/g, "")} <span class="font-mono text-teal-300">(実.${Math.round(d.actualSt * 100).toString().padStart(2, "0")})</span> <span class="text-[10px] text-amber-300">${badge}</span></span>
            </div>
          </div>`;
        }
      }

      function runReviewAnalysis() {
        renderSlitComparison();

        const venue = document.getElementById("revVenue").value;
        const raceNo = document.getElementById("revRaceNo").value;
        const grade = document.getElementById("revGrade").value;
        const rawDate = document.getElementById("fetchDateInput")?.value || "";
        const ymFallback = rawDate ? rawDate.slice(0, 7) : `${new Date().getFullYear()}-${String(new Date().getMonth() + 1).padStart(2, "0")}`;
        const seriesName = (document.getElementById("revSeriesName")?.value || "").trim() || `${ymFallback} ${venue}節`;
        const seriesKey = `${venue}｜${seriesName}`;
        const f1 = Number(document.getElementById("fin1").value);
        const f2 = Number(document.getElementById("fin2").value);
        const f3 = Number(document.getElementById("fin3").value);
        const actualCombo = `${f1}-${f2}-${f3}`;
        const kimarite = document.getElementById("actualKimarite").value;
        const kimariteName = KIMARITE_LABELS[kimarite] || "逃げ";
        const payout = Number(document.getElementById("payoutYen").value || 0);
        const payoutPop = Number(document.getElementById("payoutPop")?.value || 1);
        const payout2t = Number(document.getElementById("payout2tYen")?.value || 0);
        const windDir = document.getElementById("actualWindDir").value;
        const windSpeed = Number(document.getElementById("actualWindSpeed").value || 0);
        const kado = Number(document.getElementById("actualKado").value || 4);

        const popBadge = document.getElementById("payoutPopularBadge");
        if (popBadge) {
          popBadge.textContent = `3連単 ${payout.toLocaleString()}円 (${payoutPop}番人気) ／ 2連単 ${payout2t.toLocaleString()}円`;
        }

        const preScenario = document.getElementById("preExpectedScenario").value;
        const userBets = parseUserBets(document.getElementById("preBetsInput").value);

        const isHit = userBets.includes(actualCombo);

        const has1stHit = userBets.some(c => Number(c.split("-")[0]) === f1);
        const has1st2ndHit = userBets.some(c => {
          const [a, b] = c.split("-").map(Number);
          return a === f1 && b === f2;
        });
        const hasUra = userBets.includes(`${f2}-${f1}-${f3}`) || userBets.includes(`${f1}-${f3}-${f2}`);

        const hitBadge = document.getElementById("hitOrMissBadge");
        if (isHit) {
          hitBadge.className = "bg-amber-400 text-slate-950 px-3 py-1 rounded font-black text-sm shadow";
          hitBadge.textContent = "🎯 的中！ (展開一致)";
        } else if (has1st2ndHit) {
          hitBadge.className = "bg-purple-500 text-white px-3 py-1 rounded font-black text-sm shadow";
          hitBadge.textContent = "惜敗：1・2着的中 (3着抜け)";
        } else if (hasUra) {
          hitBadge.className = "bg-rose-500 text-white px-3 py-1 rounded font-black text-sm shadow";
          hitBadge.textContent = "惜敗：裏目決着 (スジ合致)";
        } else if (has1stHit) {
          hitBadge.className = "bg-sky-600 text-white px-3 py-1 rounded font-black text-sm shadow";
          hitBadge.textContent = "惜敗：1着的中 (2着スジ抜け)";
        } else {
          hitBadge.className = "bg-slate-800 text-rose-300 border border-rose-500/40 px-3 py-1 rounded font-black text-sm";
          hitBadge.textContent = "不的中 (1M展開逆行)";
        }

        const b1 = reviewBoats[f1] || { name: `${f1}号艇`, actualSt: 0.13, preSt: 0.13, exTime: 6.75 };
        const b2 = reviewBoats[f2] || { name: `${f2}号艇`, actualSt: 0.14, preSt: 0.14, exTime: 6.77 };
        const b3 = reviewBoats[f3] || { name: `${f3}号艇`, actualSt: 0.15, preSt: 0.15, exTime: 6.79 };

        document.getElementById("resultSummaryTitle").textContent =
          `${venue} ${raceNo}R (${grade}) 確定結果：${actualCombo} （${b1.name} → ${b2.name} → ${b3.name} ／ 決まり手：${kimariteName}）`;
        document.getElementById("roiSummaryText").textContent =
          `3連単配当: ${payout.toLocaleString()}円(${payoutPop}人気) ／ 2連単: ${payout2t.toLocaleString()}円 ｜ 事前買い目 ${userBets.length}点と照合`;

        const boatsArr = Object.values(reviewBoats);
        const fieldAvgActualSt = boatsArr.reduce((s, x) => s + x.actualSt, 0) / Math.max(1, boatsArr.length);
        const dokaBoats = boatsArr.filter(x => x.actualSt >= 0.23 || (x.actualSt >= 0.19 && (x.actualSt - fieldAvgActualSt) >= 0.05));
        const cautiousBoats = boatsArr.filter(x => !dokaBoats.includes(x) && (x.actualSt - x.preSt >= 0.04));
        const topStBoat = [...boatsArr].sort((a, b) => a.actualSt - b.actualSt)[0];

        const dokaText = dokaBoats.length > 0
          ? dokaBoats.map(x => `${x.course}コース${x.id}号艇(${x.name})が本番.${Math.round(x.actualSt*100).toString().padStart(2,"0")}と大きく後手（全体平均.${Math.round(fieldAvgActualSt*100).toString().padStart(2,"0")}）`).join("、")
          : (cautiousBoats.length > 0
              ? `致命的なドカ遅れはなし（${cautiousBoats.map(x => `${x.course}C${x.id}号艇が展示.${Math.round(x.preSt*100).toString().padStart(2,"0")}→本番.${Math.round(x.actualSt*100).toString().padStart(2,"0")}へ慎重アジャスト`).join("、")}）`
              : `大きなスタート遅れはなく、全体平均ST .${Math.round(fieldAvgActualSt*100).toString().padStart(2,"0")}前後の揃ったスリット隊形`);

        let why2nd3rdText = "";
        if (kimarite === "makuri") {
          why2nd3rdText = `${f1}号艇（${b1.name}）が本番ST .${Math.round(b1.actualSt*100).toString().padStart(2,"0")}から豪快にまくったことで内枠勢が引き波に沈み、マーク外側から連動した<strong>${f2}号艇（${b2.name}）</strong>と、1マークのもつれ・引き波を最内「展開待ち」で突いた<strong>${f3}号艇（${b3.name}）</strong>が浮上する典型的な『まくり外連動スジ』で決着しました。`;
        } else if (kimarite === "makurisashi") {
          why2nd3rdText = `1マークで先マイした1コースと外へ握った攻め艇の間にできた懐を、<strong>${f1}号艇（${b1.name}）</strong>が本番ST .${Math.round(b1.actualSt*100).toString().padStart(2,"0")}から鋭く『まくり差し』で突き抜け。押し切られたイン残し・連動艇の<strong>${f2}号艇（${b2.name}）</strong>が2着に踏みとどまり、3着には引き波を避けて小回り追走した<strong>${f3}号艇（${b3.name}）</strong>が入る典型的な『まくり差しスジ』で決着しました。`;
        } else if (kimarite === "sashi") {
          why2nd3rdText = `1マークで先マイを図ったインに対し、<strong>${f1}号艇（${b1.name}）</strong>がブイ際を鋭く差し突破。差された${f2}号艇（${b2.name}）が2着に踏みとどまり、3着には引き波を避けて展開待ちから差した<strong>${f3}号艇（${b3.name}）</strong>が食い込みました。`;
        } else if (kimarite === "nige") {
          why2nd3rdText = `1コース<strong>${f1}号艇（${b1.name}）</strong>が本番ST .${Math.round(b1.actualSt*100).toString().padStart(2,"0")}から完璧な先マイで押し切り。2着には順当に差し・外マイ追走した<strong>${f2}号艇（${b2.name}）</strong>、3着には道中連絡みした<strong>${f3}号艇（${b3.name}）</strong>が入りました。`;
        } else {
          why2nd3rdText = `1マークの攻防からバックストレッチ・2マークでの逆転（${kimariteName}）が発生し、出足・回り足に勝る<strong>${f1}号艇→${f2}号艇→${f3}号艇</strong>の順で決着しました。`;
        }

        let reflectionAdvice = "";
        if (isHit) {
          reflectionAdvice = `✅ <strong>【勝因の解剖】</strong> 事前のスジ読み（${actualCombo}）と本番の1マーク展開（${kimariteName}）が完全に一致しています。特に2着${f2}号艇・3着${f3}号艇の連動ルートを正確に網羅できていた点が最大の勝因です。`;
        } else if (has1st2ndHit) {
          reflectionAdvice = `🔍 <strong>【3着抜けの原因解剖】</strong> 1着${f1}号艇・2着${f2}号艇の本線ラインは完璧に読めていましたが、3着に入った<strong>${f3}号艇（${b3.name}）</strong>が抜けています。1マークで${kimariteName}が起きた際、外枠や展開待ちの艇（${f3}号艇）が最内を小回りして3着に浮上するパターンを「展開待ち連対率」でケアするのが次回の改善ポイントです。`;
        } else if (has1stHit) {
          reflectionAdvice = `🔍 <strong>【2着スジ抜けの原因解剖】</strong> 1着アタマ（${f1}号艇・${kimariteName}）の狙いは的中していましたが、2着に入った<strong>${f2}号艇（${b2.name}）</strong>へのスジ連動が抜けていました。${kimarite === "makuri" ? "まくり決着時は内枠ではなく『まくった艇の1つ外（" + f2 + "号艇）』を2着筆頭に置くスジ鉄則" : (kimarite === "makurisashi" ? "まくり差し決着時は『1コースの2着残り』と『外連動艇』を2着筆頭に置くスジ鉄則" : "差し決着時は『1コースの2着残り』を最優先するスジ鉄則")}を徹底すると取りこぼしがなくなります。`;
        } else {
          reflectionAdvice = `🔍 <strong>【展開逆行の原因解剖】</strong> 事前は「${preScenario === "nige" ? "イン逃げ本線" : "別展開"}」を想定していましたが、本番は<strong>${dokaText}</strong>したことでスリット隊形が一変し、<strong>${f1}号艇の「${kimariteName}」</strong>が決まりました。${windDir}${windSpeed}mの水面条件と壁役の信頼度を再点検する必要があります。`;
        }

        const m1Sorted = [...boatsArr].sort((a, b) => (a.m1Rank ?? a.rank) - (b.m1Rank ?? b.rank));
        const m1Combo = `${m1Sorted[0].id}-${m1Sorted[1].id}-${m1Sorted[2].id}`;
        const isM1Hit = userBets.includes(m1Combo);
        const firstMarkPat = document.getElementById("firstMarkPattern")?.value || "clean_in";
        const dochuType = document.getElementById("dochuOvertakeType")?.value || "none";
        const dochuReason = document.getElementById("dochuReason")?.value || "none";

        const dochuChangedBoats = boatsArr.filter(x => (x.m1Rank ?? x.rank) !== x.rank);
        const isAccidentFreeze = (dochuType === "accident_freeze" || dochuReason === "capsize_freeze");
        const dochuSummaryText = isAccidentFreeze
          ? `🚩 転覆・落水等による航走規制（追い越し禁止）のため、事故発生時点の隊形（${actualCombo}）のまま着順変動なしで確定しました（道中逆転の機会なし・参考外）。`
          : (dochuType === "none" && m1Combo === actualCombo)
          ? `1周1マーク出口隊形 <strong>[${m1Combo}]</strong> のまま道中逆転なく確定（純粋な1Mスジ決着）。`
          : `1周1マーク出口時点では <strong>[${m1Combo}]</strong> でしたが、道中（1周2M以降）で <strong>[${actualCombo}]</strong> へ着順が入れ替わりました（${dochuChangedBoats.map(x => `${x.id}号艇:${x.m1Rank ?? x.rank}番手→${x.rank}着`).join(" / ")}）。${isM1Hit && !isHit ? "<span class=\"text-amber-300 font-bold\">★あなたの事前買い目は『1マーク出口時点では的中』していたため、1M展開読み自体は正解です！道中の機力（出足・回り足）差のみ補正します。</span>" : ""}`;

        const _has1st2nd = userBets.some(c => { const [a, b] = c.split("-").map(Number); return a === f1 && b === f2; });
        const missDiag = analyzeMissReasons({
          f1, f2, f3, kimarite, isHit, isM1Hit, has1st2nd: _has1st2nd, firstMarkPat, dochuType, dochuReason, boatsArr, venue, raceNo
        });
        const missBoxEl = document.getElementById("missReasonAnalysisBox");
        if (missBoxEl) {
          if (missDiag.isHit) {
            missBoxEl.className = "text-xs bg-emerald-950/40 border border-emerald-500/50 rounded-lg p-2.5 space-y-1";
            missBoxEl.innerHTML = `<div class="font-bold text-emerald-300">✅ Phase 3 振り返り診断：的中（予想シナリオ・買い目一致）</div><p class="text-[11px] text-slate-300">今回の展開読みと着順が一致しました。学習DBに保存して再現性を蓄積してください。</p>`;
          } else {
            missBoxEl.className = "text-xs bg-rose-950/40 border border-rose-500/50 rounded-lg p-2.5 space-y-1.5";
            missBoxEl.innerHTML = `
              <div class="flex flex-wrap items-center justify-between gap-1">
                <span class="font-black text-rose-300">🔍 ハズレ理由自動分析（Miss Reason Analysis）</span>
                <div class="flex flex-wrap gap-1">${missDiag.reasons.map(r => `<span class="text-[10px] font-bold px-1.5 py-0.5 rounded bg-rose-500/20 text-rose-200 border border-rose-500/40">${r.label}</span>`).join("")}</div>
              </div>
              <ul class="list-disc list-inside text-[11px] text-slate-200 space-y-0.5">
                ${missDiag.reasons.map(r => `<li><strong>${r.label}</strong>：${r.detail}</li>`).join("")}
              </ul>
            `;
          }
        }

        document.getElementById("retrospectiveDetailBox").innerHTML = `
          <div class="space-y-1 border-b border-slate-800 pb-2">
            <div class="text-teal-300 font-bold">① スリット（展示ST vs 本番実ST）のズレ診断</div>
            <p>トップスタートは<strong>${topStBoat.course}コース${topStBoat.id}号艇（${topStBoat.name} / 実ST .${Math.round(topStBoat.actualSt*100).toString().padStart(2,"0")}）</strong>。全体としては「${dokaText}」というスリット結果でした。</p>
          </div>
          <div class="space-y-1 border-b border-slate-800 pb-2">
            <div class="text-amber-300 font-bold">② 1マーク実際の攻め方 ＆ 1M出口隊形 [${m1Combo}] の解剖</div>
            <p>各艇の1Mアクション：<strong>${boatsArr.map(x => `${x.course}C(${x.id}):${x.m1Action || "追走"}`).join(" ／ ")}</strong></p>
            <p>${why2nd3rdText}</p>
          </div>
          <div class="space-y-1 border-b border-slate-800 pb-2">
            <div class="text-sky-300 font-bold">③ 道中（1周2M〜3周）の逆転・着順変動の分離評価</div>
            <p>${dochuSummaryText}</p>
          </div>
          <div class="space-y-1">
            <div class="text-pink-300 font-bold">④ あなたの事前予想（${userBets.length}点）に対する答え合わせ結論</div>
            <p>${reflectionAdvice}</p>
          </div>
        `;

        let prescriptionHtml = "";
        if (kimarite === "makuri") {
          prescriptionHtml = `
            <p>🔧 <strong>1. 重み付けスライダー調整：</strong> 本日の${venue}水面（${windDir}${windSpeed}m）ではダッシュ・スリット攻めが強く決まっています。予想シミュレーターの<strong>「④ スリット＆戦法連動ボーナス比重」を 140%〜160%</strong> に引き上げてください。</p>
            <p>🔧 <strong>2. 手動1M攻め設定：</strong> カド受け（${kado - 1}コース）のSTが不安な番組では、カド（${kado}コース）に<strong>「🔥まくり」</strong>、その外隣に<strong>「⚡まくり差し」または「⏳展開待ち」</strong>を指定した【🟥パターンB（イン逃げ以外）】の比重を高めると高配当を仕留められます。</p>
          `;
        } else if (kimarite === "makurisashi") {
          prescriptionHtml = `
            <p>🔧 <strong>1. まくり差し水面への適合：</strong> センター〜外枠の「⚡まくり差し」が決まりやすい水面です。予想シミュレーターの<strong>「① コース別実績・攻め成功率比重」を 130%〜150%</strong>、<strong>「③ モーター機力比重（回り足・出足）」を 120%〜140%</strong> に引き上げてください。</p>
            <p>🔧 <strong>2. まくり差しスジ買い目設定：</strong> 3・4・5コースでまくり差し率＆周回タイムが良い選手に手動で<strong>「⚡まくり差し」</strong>を指定し、2着は<strong>イン残し（1号艇）＋外連動艇</strong>、3着は展開待ち広めのフォーメーションにすると${actualCombo}のような好配当を的確に捉えられます。</p>
          `;
        } else if (kimarite === "sashi") {
          prescriptionHtml = `
            <p>🔧 <strong>1. コース別攻め成功率の重視：</strong> ターンマーク際の「差し」が決まる水面です。予想シミュレーターの<strong>「① コース別実績・攻め成功率比重」を 130%〜150%</strong> に上げ、2コース差し率が高い選手を素直に狙ってください。</p>
            <p>🔧 <strong>2. 3着ヒモ穴対策：</strong> 差し決着の3着には<strong>「⏳展開待ち連対率」</strong>が50%を超える外枠選手を3着流しに加えると、${actualCombo}のような中穴〜万舟を取りこぼしません。</p>
          `;
        } else {
          prescriptionHtml = `
            <p>🔧 <strong>1. イン逃げ信頼度◎：</strong> 壁役の2コースがしっかり機能しインが押し切る水面です。<strong>【🟦パターンA：イン逃げ本線】</strong>を中心に、点数を6〜8点に絞って回収率（EV）を高める運用が有効です。</p>
          `;
        }
        document.getElementById("simulatorPrescriptionBox").innerHTML = prescriptionHtml;

        let mode = document.getElementById("postReportMode").value;
        if (mode === "auto") mode = isHit ? "x_hit" : "x_verify";

        let postText = "";
        if (mode === "x_hit") {
          postText = [
            `🎯【${venue}${raceNo}R (${grade}) 展開シミュレーション完全的中！】🎯`,
            ``,
            `🏁 結果：${actualCombo} (${kimariteName} / 3連単 ${payout.toLocaleString()}円・${payoutPop}番人気)`,
            `🥇 1着：${f1}号艇 ${b1.name} (実ST .${Math.round(b1.actualSt*100).toString().padStart(2,"0")})`,
            `🥈 2着：${f2}号艇 ${b2.name}`,
            `🥉 3着：${f3}号艇 ${b3.name}`,
            ``,
            `事前のシミュレーター解析通り、${windDir}${windSpeed}mのスリット攻防から1M「${kimariteName}」→2・3着スジ連動（${f2}号艇・${f3}号艇）がドンピシャで決まりました🚤🔥`,
            `この展開・水面データもシミュレーター学習DBへ蓄積完了💻`,
            ``,
            `次レースの2パターン展開解析＆勝負目もnoteで公開中です👇`,
            `https://note.com/boatrace__daisu`,
            `#ぼーとだいがくせい #ボートレース #競艇予想 #${venue}競艇`
          ].join("\n");
        } else if (mode === "x_verify") {
          postText = [
            `🔬【ぼーとだいがくせいの1M展開・答え合わせ研究室】${venue}${raceNo}R (${grade})`,
            ``,
            `🏁 確定結果：${actualCombo}（決まり手：${kimariteName} / 3連単 ${payout.toLocaleString()}円・${payoutPop}番人気）`,
            `⏱️ 本番スリット変化：${dokaText}`,
            ``,
            `【1マーク解剖ログ】`,
            `${f1}号艇(${b1.name})が実ST .${Math.round(b1.actualSt*100).toString().padStart(2,"0")}から${kimariteName}。引き波と展開の隙を突いて2着に${f2}号艇(${b2.name})、3着に${f3}号艇(${b3.name})が浮上するスジ決着でした。`,
            ``,
            `本日の${venue}の水面傾向とスタート変化データをシミュレーターの重み付けに反映完了💻 次Rの予想に活かします！👇`,
            `https://note.com/boatrace__daisu`,
            `#ぼーとだいがくせい #ボートレース #競艇検証 #${venue}競艇`
          ].join("\n");
        } else {
          postText = [
            `━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━`,
            `🎓 ぼーとだいがくせい｜${venue}${raceNo}R (${grade}) レース結果×予想 徹底振り返りレポート`,
            `━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━`,
            `■ 1. 確定結果・展開判定`,
            `・確定着順: ${actualCombo} （1着:${f1}号艇 ${b1.name} → 2着:${f2}号艇 ${b2.name} → 3着:${f3}号艇 ${b3.name}）`,
            `・決まり手: ${kimariteName} ／ 3連単配当: ${payout.toLocaleString()}円 (${payoutPop}番人気) ／ 2連単: ${payout2t.toLocaleString()}円`,
            `・水面気象: ${windDir}${windSpeed}m`,
            `・予想判定: ${isHit ? "🎯 展開＆買い目一致" : "🔍 検証完了（学習DB反映対象）"}`,
            ``,
            `■ 2. 展示ST vs 本番実STのズレ検証`,
            `・トップST: ${topStBoat.course}コース ${topStBoat.id}号艇 ${topStBoat.name} (実ST .${Math.round(topStBoat.actualSt*100).toString().padStart(2,"0")})`,
            `・スリット総括: ${dokaText}`,
            ``,
            `■ 3. 1マークの攻防と2・3着スジ連動の解剖`,
            why2nd3rdText.replace(/<[^>]+>/g, ""),
            ``,
            `■ 4. 次レースに向けたシミュレーター調整方針`,
            reflectionAdvice.replace(/<[^>]+>/g, ""),
            `🎓 ぼーとだいがくせい｜予想シミュレーター: https://bdkzgfy4igpjbzjachuzwu.streamlit.app/`,
            `X: https://x.com/Boatrace__daisu ｜ note: https://note.com/boatrace__daisu`,
            `━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━`
          ].join("\n");
        }
        document.getElementById("retroReportTextarea").value = postText; if (typeof updateRetroXCharCounter === "function") updateRetroXCharCounter();
      }

      function analyzeMissReasons(params) {
        const { f1, f2, f3, kimarite, isHit, isM1Hit, has1st2nd, firstMarkPat, dochuType, dochuReason, boatsArr, venue, raceNo } = params;
        const reasons = [];
        let lastPred = null;
        try {
          const rawPred = safeGetStorage("BOATRACE_LAST_PREDICTION");
          if (rawPred) {
            const parsed = JSON.parse(rawPred);
            if (parsed && (!venue || parsed.venue === venue) && (!raceNo || String(parsed.raceNo) === String(raceNo))) {
              lastPred = parsed;
            }
          }
        } catch (e) {}

        if (isHit) {
          return { reasons: [], isHit: true, summary: "🎯 予想的中（3連単完全一致）", lastPred };
        }

        // 1. ST予測ミス
        const b1 = reviewBoats[1];
        const bw = reviewBoats[f1];
        const stErr1 = b1 ? Math.abs((b1.actualSt || 0.15) - (b1.preSt || 0.15)) : 0;
        const stErrW = bw ? Math.abs((bw.actualSt || 0.15) - (bw.preSt || 0.15)) : 0;
        if (stErr1 >= 0.05 || stErrW >= 0.05) {
          reasons.push({
            code: "st_miss",
            label: "⏱️ ST予測ミス",
            detail: `1号艇ST誤差 ${(stErr1).toFixed(2)}秒 / 1着(${f1}号艇)ST誤差 ${(stErrW).toFixed(2)}秒（想定スリットと0.05秒以上乖離）`
          });
        }

        // 2. 進入変化
        const entryChanged = boatsArr.some(b => Number(b.course || b.id) !== Number(b.id));
        if (entryChanged) {
          reasons.push({
            code: "entry_change",
            label: "🔀 進入変化",
            detail: "枠なり以外の進入変化が発生し、コース別基礎確率・深イン前提が崩れた"
          });
        }

        // 3. 転覆・航走規制（着順変わらず）または道中逆転
        if (dochuType === "accident_freeze" || dochuReason === "capsize_freeze") {
          reasons.push({
            code: "accident_freeze",
            label: "🚩 転覆・航走規制（着順固定）",
            detail: "転覆・落水等による航走規制（追い越し禁止）のため事故時点の着順のまま確定（道中での逆転・追い上げ機会なし／参考外）"
          });
        } else if ((dochuType && dochuType !== "none") || (isM1Hit && !isHit)) {
          reasons.push({
            code: "dochu_reversal",
            label: "🔄 道中逆転",
            detail: isM1Hit
              ? "1M通過順は買い目内に一致していたが、2M以降の道中（差し返し・抜き・回り足差）で着順が入れ替わった"
              : `2M以降で道中逆転（${dochuType}）が発生し、1M隊形から着順が変動した`
          });
        }

        // 4. 展開読み違い
        const predInPct = lastPred?.inEscapePct ?? null;
        if ((predInPct !== null && predInPct >= 55 && kimarite !== "nige") || (predInPct !== null && predInPct < 45 && kimarite === "nige")) {
          reasons.push({
            code: "scenario_miss",
            label: "🌊 展開読み違い",
            detail: predInPct >= 55
              ? `イン逃げ優勢(${predInPct}%)と判定したが、実際は「${KIMARITE_LABELS[kimarite] || kimarite}」で非イン決着`
              : `非イン波乱優勢(イン${predInPct}%)と見たが、実際はイン逃げ決着`
          });
        } else if (["c2_makuri_atk", "center_makuri_atk", "center_nosqueeze_atk", "clash_wait"].includes(firstMarkPat) && !has1st2nd) {
          reasons.push({
            code: "scenario_miss",
            label: "🌊 展開読み違い",
            detail: `1Mの攻防（${KIMARITE_LABELS[kimarite] || kimarite}）に対する展開シナリオの重み付けがズレた`
          });
        }

        // 5. 展示・機力過信
        const topExBoat = lastPred?.topExBoatId || null;
        if (topExBoat && ![f1, f2, f3].includes(Number(topExBoat))) {
          reasons.push({
            code: "ex_overtrust",
            label: "📉 展示・機力過信",
            detail: `展示/攻め評価上位だった${topExBoat}号艇が3着外に沈み、直前展示を過大評価した可能性`
          });
        }

        // 6. 2・3着スジ漏れ
        if (has1st2nd || (lastPred && Number(lastPred.topWinBoatId) === f1)) {
          reasons.push({
            code: "follower_miss",
            label: "🎯 2・3着スジ漏れ",
            detail: has1st2nd
              ? `1-2着(${f1}-${f2})は本線通りだったが、3着(${f3}号艇)の展開待ち・道中力評価が抜けた`
              : `1着軸(${f1}号艇)の読みは的中したが、2・3着の連動スジ選定が外れた`
          });
        }

        if (reasons.length === 0) {
          reasons.push({
            code: "variance",
            label: "🎲 確率外れ・穴決着",
            detail: "大きなST誤差や進入変化はなく、低確率サイドの展開・ヒモ決着（分散の範囲内）"
          });
        }

        return {
          reasons,
          isHit: false,
          summary: reasons.map(r => r.label).join(" ／ "),
          lastPred
        };
      }

      function saveCurrentReviewToLog() {
        const venue = document.getElementById("revVenue").value;
        const raceNo = document.getElementById("revRaceNo").value;
        const grade = document.getElementById("revGrade").value;
        const rawDate = (document.getElementById("revRaceDate")?.value || new Date().toISOString().slice(0, 10)).trim();
        const seriesName = (document.getElementById("revSeriesName")?.value || "").trim() || `${venue} ${rawDate.slice(5)}`;
        const seriesKey = `${venue}｜${seriesName}`;
        const f1 = Number(document.getElementById("fin1").value);
        const f2 = Number(document.getElementById("fin2").value);
        const f3 = Number(document.getElementById("fin3").value);
        const actualCombo = `${f1}-${f2}-${f3}`;
        const kimarite = document.getElementById("actualKimarite").value;
        const payout = Number(document.getElementById("payoutYen").value || 0);
        const userBets = parseUserBets(document.getElementById("preBetsInput").value);
        const isHit = userBets.includes(actualCombo);

        const has1st2nd = userBets.some(c => {
          const [a, b] = c.split("-").map(Number);
          return a === f1 && b === f2;
        });
        const boatsArr = Object.values(reviewBoats);
        const m1Sorted = [...boatsArr].sort((a, b) => (a.m1Rank ?? a.rank) - (b.m1Rank ?? b.rank));
        const m1Combo = `${m1Sorted[0].id}-${m1Sorted[1].id}-${m1Sorted[2].id}`;
        const isM1Hit = userBets.includes(m1Combo);
        const firstMarkPat = document.getElementById("firstMarkPattern")?.value || "clean_in";
        const dochuType = document.getElementById("dochuOvertakeType")?.value || "none";
        const dochuReason = document.getElementById("dochuReason")?.value || "none";
        const stDiffKado = (reviewBoats[4]?.actualSt || 0.14) - (reviewBoats[4]?.preSt || 0.14);

        reviewLogs.unshift({
          venue,
          seriesName,
          seriesKey,
          raceDate: rawDate,
          raceNo,
          grade,
          actualCombo,
          m1Combo,
          kimarite,
          kimariteName: KIMARITE_LABELS[kimarite] || "逃げ",
          firstMarkPat,
          dochuType,
          dochuReason,
          payout,
          isHit,
          isM1Hit,
          missedThirdOnly: !isHit && has1st2nd,
          stDiffKado,
          missReasons: analyzeMissReasons({ f1, f2, f3, kimarite, isHit, isM1Hit, has1st2nd, firstMarkPat, dochuType, dochuReason, boatsArr, venue, raceNo }).reasons.map(r => r.code)
        });
        try {
          safeSetStorage("BOATRACE_REVIEW_LOGS", JSON.stringify(reviewLogs));
        } catch (e) {}
        computeAndSaveLearnedParams();
        renderReviewLogs();
        const toastEl = document.getElementById("saveReviewToast");
        if (toastEl) {
          toastEl.textContent = `✅ 蓄積完了！【${venue} ${raceNo}R（${seriesName}）確定:${actualCombo} / ${KIMARITE_LABELS[kimarite] || "逃げ"}】を全体・場別・節別の学習DBに保存しました（現在 ${reviewLogs.length}R 蓄積）`;
          toastEl.classList.remove("hidden");
        }
      }


      function calcLearnedPackFromList(list) {
        const total = list.length;
        const nigeCnt = list.filter(x => x.kimarite === "nige").length;
        const sashiCnt = list.filter(x => x.kimarite === "sashi").length;
        const makuriCnt = list.filter(x => x.kimarite === "makuri").length;
        const makurisashiCnt = list.filter(x => x.kimarite === "makurisashi" || ["center_ms_atk", "outer_ms_atk"].includes(x.firstMarkPat)).length;
        const thirdMissCnt = list.filter(x => x.missedThirdOnly).length;
        const dochuOvertakeCnt = list.filter(x => x.dochuType && x.dochuType !== "none" && x.dochuType !== "accident_freeze").length;
        const turnPowerCnt = list.filter(x => x.dochuReason === "turn_power" || x.dochuReason === "racer_skill").length;
        const clashWaitCnt = list.filter(x => x.firstMarkPat === "clash_wait").length;
        const m1MakuriAtkCnt = list.filter(x => ["center_makuri_atk", "center_nosqueeze_atk", "c2_makuri_atk", "clash_wait"].includes(x.firstMarkPat) || x.kimarite === "makuri").length;

        const nigeRatio = nigeCnt / total;
        const makuriRatio = m1MakuriAtkCnt / total;
        const sashiRatio = sashiCnt / total;
        const makurisashiRatio = makurisashiCnt / total;
        const dochuRatio = dochuOvertakeCnt / total;

        const w_course = Math.min(180, Math.max(70, Math.round((100 + (sashiRatio + makurisashiRatio - 0.25) * 85 + (nigeRatio - 0.50) * 35) / 5) * 5));
        const w_exhibit = Math.min(190, Math.max(80, Math.round((105 + dochuRatio * 55 + (turnPowerCnt / total) * 45) / 5) * 5));
        const w_motor = Math.min(190, Math.max(80, Math.round((100 + dochuRatio * 60 + (sashiRatio + makurisashiRatio) * 35) / 5) * 5));
        const w_slit = Math.min(190, Math.max(80, Math.round((100 + (makuriRatio - 0.20) * 130 + makurisashiRatio * 35) / 5) * 5));

        return {
          count: total,
          hitRate: Math.round((list.filter(x => x.isHit).length / total) * 100),
          m1HitRate: Math.round((list.filter(x => x.isM1Hit || x.isHit).length / total) * 100),
          dochuRate: Math.round(dochuRatio * 100),
          weights: { w_course, w_exhibit, w_motor, w_slit },
          inModAdj: Math.round((nigeRatio - 0.52) * 24),
          makuriModAdj: Math.round((makuriRatio - 0.22) * 28),
          sashiModAdj: Math.round((sashiRatio - 0.16) * 26),
          makurisashiModAdj: Math.round((makurisashiRatio - 0.14) * 30),
          waitBonusAdj: Math.min(22, thirdMissCnt * 5 + clashWaitCnt * 6 + dochuOvertakeCnt * 3),
          breakdown: { nige: nigeCnt, sashi: sashiCnt, makuri: makuriCnt, makurisashi: makurisashiCnt }
        };
      }

      function computeAndSaveLearnedParams() {
        if (reviewLogs.length === 0) return null;
        const globalPack = calcLearnedPackFromList(reviewLogs);

        const venueBiases = {};
        const byVenue = {};
        const seriesBiases = {};
        const bySeries = {};

        reviewLogs.forEach(item => {
          const v = item.venue || "平和島";
          if (!byVenue[v]) byVenue[v] = [];
          byVenue[v].push(item);

          const sName = (item.seriesName || "").trim() || `${v}節(未指定)`;
          const sKey = item.seriesKey || `${v}｜${sName}`;
          if (!bySeries[sKey]) bySeries[sKey] = { venue: v, seriesName: sName, seriesKey: sKey, list: [] };
          bySeries[sKey].list.push(item);
        });

        Object.keys(byVenue).forEach(v => {
          venueBiases[v] = calcLearnedPackFromList(byVenue[v]);
        });
        Object.keys(bySeries).forEach(sKey => {
          const entry = bySeries[sKey];
          seriesBiases[sKey] = {
            venue: entry.venue,
            seriesName: entry.seriesName,
            seriesKey: sKey,
            ...calcLearnedPackFromList(entry.list)
          };
        });

        const learnedObj = {
          type: "BOATRACE_LEARNED_PARAMS",
          sampleCount: globalPack.count,
          hitRate: globalPack.hitRate,
          m1HitRate: globalPack.m1HitRate,
          dochuRate: globalPack.dochuRate,
          weights: globalPack.weights,
          bias: {
            inModAdj: globalPack.inModAdj,
            makuriModAdj: globalPack.makuriModAdj,
            sashiModAdj: globalPack.sashiModAdj,
            makurisashiModAdj: globalPack.makurisashiModAdj,
            waitBonusAdj: globalPack.waitBonusAdj
          },
          venueBiases,
          seriesBiases,
          missReasonCounts: reviewLogs.reduce((acc, r) => {
            (r.missReasons || []).forEach(code => { acc[code] = (acc[code] || 0) + 1; });
            return acc;
          }, {}),
          recentLogs: reviewLogs.slice(0, 30),
          updatedAt: new Date().toLocaleTimeString()
        };

        try {
          safeSetStorage("BOATRACE_LEARNED_PARAMS", JSON.stringify(learnedObj));
        } catch (e) {}

        const prevEl = document.getElementById("learnedParamsPreview");
        if (prevEl) {
          const vCnt = Object.keys(venueBiases).length;
          const sCnt = Object.keys(seriesBiases).length;
          const w = globalPack.weights;
          prevEl.innerHTML =
            `🌐 <strong>全体 ${globalPack.count}R</strong> ／ 🏟️ <strong>場別 ${vCnt}場</strong> ／ 🏆 <strong>節別 ${sCnt}節</strong> を同時蓄積済！<br>` +
            `全体ベース重み: <strong>[①コース:${w.w_course}% / ②展示:${w.w_exhibit}% / ③機力:${w.w_motor}% / ④スリット:${w.w_slit}%]</strong> ｜ ` +
            `全体補正: <strong>[イン${globalPack.inModAdj >= 0 ? "+" : ""}${globalPack.inModAdj} / まくり${globalPack.makuriModAdj >= 0 ? "+" : ""}${globalPack.makuriModAdj} / まくり差し${globalPack.makurisashiModAdj >= 0 ? "+" : ""}${globalPack.makurisashiModAdj} / 差し${globalPack.sashiModAdj >= 0 ? "+" : ""}${globalPack.sashiModAdj} / 3着展開待ち+${globalPack.waitBonusAdj}]</strong>`;
        }
        return learnedObj;
      }

      function exportLearnedParamsToSimulator() {
        const obj = computeAndSaveLearnedParams();
        if (!obj) return;
        const jsonStr = JSON.stringify(obj);
        try {
          const ta = document.createElement("textarea");
          ta.value = jsonStr;
          document.body.appendChild(ta);
          ta.select();
          document.execCommand("copy");
          document.body.removeChild(ta);
        } catch (e) {}
        const prevEl = document.getElementById("learnedParamsPreview");
        if (prevEl) {
          prevEl.innerHTML += `<span class="ml-2 bg-emerald-500 text-slate-950 font-black px-2 py-0.5 rounded">✅ 学習パラメータをコピー＆同期しました！予想シミュレーターの「🧠 学習データ反映」で即適用できます</span>`;
        }
      }

      function clearReviewLogs() {
        reviewLogs = [];
        try {
          safeRemoveStorage("BOATRACE_REVIEW_LOGS");
          safeRemoveStorage("BOATRACE_LEARNED_PARAMS");
        } catch (e) {}
        const prevEl = document.getElementById("learnedParamsPreview");
        if (prevEl) prevEl.textContent = "蓄積データをリセットしました。";
        renderReviewLogs();
      }

      function renderReviewLogs() {
        const container = document.getElementById("reviewLogsContainer");
        const sumEl = document.getElementById("logStatsSummary");
        if (reviewLogs.length === 0) {
          sumEl.textContent = "蓄積レース: 0件";
          container.innerHTML = `<div class="text-slate-500 text-[11px]">まだ蓄積されたレース結果はありません。「💾 レース結果を学習データに蓄積」を押すとここに貯まり、シミュレーターの予測補正に活かされます。</div>`;
          return;
        }
        const totalRaces = reviewLogs.length;
        const hits = reviewLogs.filter(x => x.isHit).length;
        const m1Hits = reviewLogs.filter(x => x.isM1Hit || x.isHit).length;
        const nigeC = reviewLogs.filter(x => x.kimarite === "nige").length;
        const sashiC = reviewLogs.filter(x => x.kimarite === "sashi").length;
        const makuriC = reviewLogs.filter(x => x.kimarite === "makuri").length;
        const msC = reviewLogs.filter(x => x.kimarite === "makurisashi").length;

        sumEl.textContent = `蓄積 ${totalRaces}R ｜ 展開的中 ${hits}/${totalRaces} (${Math.round((hits/totalRaces)*100)}%) ｜ 1M一致 ${m1Hits}/${totalRaces} ｜ 逃${nigeC}・差${sashiC}・捲${makuriC}・捲差${msC}`;
        container.innerHTML = reviewLogs.map((item) => `
          <div class="flex items-center justify-between bg-slate-950 border border-slate-800 px-2.5 py-1.5 rounded">
            <div class="flex items-center gap-2">
              <span class="px-1.5 py-0.5 rounded text-[10px] font-bold ${item.isHit ? "bg-amber-400 text-slate-950" : "bg-slate-800 text-slate-400"}">${item.isHit ? "🎯一致" : "検証済"}</span>
              <span class="font-bold text-white">${item.venue} ${item.raceNo}R (${item.grade})</span>${item.seriesName ? `<span class="text-[10px] bg-indigo-950 text-indigo-300 border border-indigo-700/50 px-1.5 py-0.5 rounded">${item.seriesName}</span>` : ""}
              <span class="font-mono font-bold text-teal-300">${item.actualCombo}</span>
              <span class="text-[10px] text-slate-400">[${item.kimariteName}]</span>
            </div>
            <div class="font-mono text-[10px] ${item.dochuType && item.dochuType !== "none" ? "text-sky-300" : "text-slate-400"}">
              1M:${item.m1Combo || item.actualCombo} ｜ ${item.dochuType === "accident_freeze" ? "🚩転覆・着順固定" : (item.dochuType && item.dochuType !== "none" ? "道中逆転あり" : "1Mスジ通り")}
            </div>
          </div>
        `).join("");
      }

      function updateRetroXCharCounter() {
        const badge = document.getElementById("retroXCharBadge");
        const ta = document.getElementById("retroReportTextarea");
        if (!badge || !ta) return;
        const text = ta.value || "";
        const urlRegex = /https?:\/\/[^\s]+/g;
        let urls = 0;
        const stripped = text.replace(urlRegex, () => { urls++; return ""; });
        let w = urls * 23;
        for (const ch of stripped) w += (ch.codePointAt(0) <= 0x007f) ? 1 : 2;
        const len = Math.round((w / 2) * 10) / 10;
        const mode = document.getElementById("postReportMode")?.value || "auto";
        if (mode !== "note_retro") {
          badge.className = len <= 140
            ? "text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-emerald-950/80 text-emerald-300 border border-emerald-600/40"
            : "text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-rose-950/90 text-rose-300 border border-rose-500/60";
          badge.textContent = len <= 140 ? `✅ X換算 ${len}/140字` : `⚠️ X超過 ${len}/140字`;
        } else {
          badge.className = "text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700";
          badge.textContent = `${text.length}字`;
        }
      }

      function openRetroXIntent() {
        const txt = document.getElementById("retroReportTextarea")?.value || "";
        if (!txt) return;
        const url = `https://x.com/intent/tweet?text=${encodeURIComponent(txt)}`;
        try { window.open(url, "_blank", "noopener,noreferrer"); } catch (e) {}
      }

      function copyRetroReport() {
        const txt = document.getElementById("retroReportTextarea").value;
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt).catch(() => {});
          const ta = document.createElement("textarea");
          ta.value = txt; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); document.body.removeChild(ta);
        } catch (e) {}
        const toast = document.getElementById("copyRetroToast");
        toast.classList.remove("hidden");
        setTimeout(() => toast.classList.add("hidden"), 2300);
      }

      function parsePastedOfficialResult() {
        const raw = (document.getElementById("rawResultPasteInput").value || "").trim();
        if (!raw) return;

        if (raw.includes("まくり差し")) document.getElementById("actualKimarite").value = "makurisashi";
        else if (raw.includes("まくり")) document.getElementById("actualKimarite").value = "makuri";
        else if (raw.includes("差し")) document.getElementById("actualKimarite").value = "sashi";
        else if (raw.includes("逃げ")) document.getElementById("actualKimarite").value = "nige";
        else if (raw.includes("抜き")) document.getElementById("actualKimarite").value = "nuki";

        // スペースを含む「1 - 2 - 3」や改行を含む3連単組番＆配当の確実な抽出
        const triMatch = raw.match(/3連単[\s\S]{1,80}?([1-6])\s*[-=ー]\s*([1-6])\s*[-=ー]\s*([1-6])[\s\S]{1,80}?¥?\s*([\d,]+)/);
        if (triMatch) {
          document.getElementById("fin1").value = triMatch[1];
          document.getElementById("fin2").value = triMatch[2];
          document.getElementById("fin3").value = triMatch[3];
          document.getElementById("payoutYen").value = parseInt(triMatch[4].replace(/,/g, ""), 10);
        } else {
          const payOnly = raw.match(/3連単[\s\S]{1,80}?¥\s*([\d,]+)/);
          if (payOnly) document.getElementById("payoutYen").value = parseInt(payOnly[1].replace(/,/g, ""), 10);
        }

        const nirentanM = raw.match(/2連単[\s\S]{1,80}?¥\s*([\d,]+)/);
        if (nirentanM) {
          document.getElementById("payout2tYen").value = parseInt(nirentanM[1].replace(/,/g, ""), 10);
        }

        const stMatches = [...raw.matchAll(/\b0?\.(\d{2})\b/g)].map(m => parseFloat(`0.${m[1]}`));
        if (stMatches.length >= 6) {
          for (let b = 1; b <= 6; b++) {
            reviewBoats[b].actualSt = stMatches[b - 1];
          }
        }

        infer1MProcessFromNumbers(false);
        renderBoatStTable();
        runReviewAnalysis();
        document.getElementById("pasteResultModal").classList.add("hidden");
      }

      const INJECTED_REVIEW_DATA = null; // __INJECTED_REVIEW_DATA_MARKER__

      function applyServerReviewData(data) {
        if (!data || data.status !== "ok") return false;
        const meta = data.meta || {};
        if (meta.dateIso) {
          const dEl = document.getElementById("fetchDateInput");
          if (dEl) dEl.value = meta.dateIso;
        }
        if (meta.jcd) {
          const vSel = document.getElementById("fetchVenueCode");
          if (vSel) vSel.value = meta.jcd;
        }
        if (meta.rno) {
          const rSel = document.getElementById("fetchRno");
          if (rSel) rSel.value = String(meta.rno);
          const revR = document.getElementById("revRaceNo");
          if (revR) revR.value = String(meta.rno);
        }
        if (meta.venueName) {
          const revV = document.getElementById("revVenue");
          if (revV) revV.value = meta.venueName;
        }
        if (meta.seriesName) {
          const revS = document.getElementById("revSeriesName");
          if (revS) revS.value = meta.seriesName;
        }
        if (meta.grade) {
          const revG = document.getElementById("revGrade");
          if (revG) revG.value = meta.grade;
        }

        if (data.boats) {
          for (let b = 1; b <= 6; b++) {
            const src = data.boats[String(b)] || data.boats[b];
            if (src && reviewBoats[b]) {
              if (src.name) reviewBoats[b].name = src.name;
              if (Number.isFinite(Number(src.course))) reviewBoats[b].course = Number(src.course);
              if (Number.isFinite(Number(src.preSt))) reviewBoats[b].preSt = Number(src.preSt);
              if (Number.isFinite(Number(src.actualSt))) reviewBoats[b].actualSt = Number(src.actualSt);
              if (Number.isFinite(Number(src.exTime))) reviewBoats[b].exTime = Number(src.exTime);
              if (Number.isFinite(Number(src.rank))) reviewBoats[b].rank = Number(src.rank);
            }
          }
        }

        if (Array.isArray(data.finish) && data.finish.length >= 3) {
          document.getElementById("fin1").value = String(data.finish[0]);
          document.getElementById("fin2").value = String(data.finish[1]);
          document.getElementById("fin3").value = String(data.finish[2]);
        }
        if (data.kimarite) {
          const kEl = document.getElementById("actualKimarite");
          if (kEl) kEl.value = data.kimarite;
        }
        if (Number.isFinite(Number(data.payout3t)) && Number(data.payout3t) > 0) {
          document.getElementById("payoutYen").value = Number(data.payout3t);
        }
        if (Number.isFinite(Number(data.payout2t)) && Number(data.payout2t) > 0) {
          document.getElementById("payout2tYen").value = Number(data.payout2t);
        }
        if (Number.isFinite(Number(data.payoutPop)) && Number(data.payoutPop) > 0) {
          document.getElementById("payoutPop").value = Number(data.payoutPop);
        }
        if (Number.isFinite(Number(data.windSpeed))) {
          document.getElementById("actualWindSpeed").value = Number(data.windSpeed);
        }

        infer1MProcessFromNumbers(false);
        renderBoatStTable();
        runReviewAnalysis();

        const msgEl = document.getElementById("autoFetchMsg");
        if (msgEl) {
          const fStr = Array.isArray(data.finish) ? data.finish.slice(0, 3).join("-") : "";
          const pStr = Number(document.getElementById("payoutYen").value || 0).toLocaleString();
          msgEl.textContent = `✅ サーバー直結で公式結果を取得済【${meta.hd || ""} ${meta.venueName || ""} ${meta.rno || ""}R】（確定: ${fStr} ／ 3連単 ${pStr}円）`;
        }
        return true;
      }

      window.addEventListener("DOMContentLoaded", () => {
        const now = new Date();
        const yyyy = now.getFullYear();
        const mm = String(now.getMonth() + 1).padStart(2, "0");
        const dd = String(now.getDate()).padStart(2, "0");
        const dateEl = document.getElementById("fetchDateInput");
        if (dateEl) dateEl.value = `${yyyy}-${mm}-${dd}`;

        // 過去に保存した蓄積ログを復元（ブラウザ＋サーバー蓄積を統合・重複排除）
        let loadedFromStorage = false;
        try {
          const savedLogs = safeGetStorage("BOATRACE_REVIEW_LOGS");
          if (savedLogs) {
            const parsed = JSON.parse(savedLogs);
            if (Array.isArray(parsed) && parsed.length > 0) {
              reviewLogs = parsed;
              loadedFromStorage = true;
            }
          }
        } catch (e) {}
        if (Array.isArray(INJECTED_SERVER_LOGS) && INJECTED_SERVER_LOGS.length > 0) {
          const sig = (x) => `${x.raceDate || ""}_${x.venue}_${x.raceNo}_${x.actualCombo}`;
          const existing = new Set(reviewLogs.map(sig));
          INJECTED_SERVER_LOGS.forEach(item => {
            if (!existing.has(sig(item))) {
              reviewLogs.push(item);
              existing.add(sig(item));
            }
          });
          loadedFromStorage = reviewLogs.length > 0;
          safeSetStorage("BOATRACE_REVIEW_LOGS", JSON.stringify(reviewLogs));
        }

        loadSampleCase("makuri_hit");
        if (INJECTED_REVIEW_DATA && INJECTED_REVIEW_DATA.status === "ok") {
          applyServerReviewData(INJECTED_REVIEW_DATA);
        }

        if (!loadedFromStorage) {
          saveCurrentReviewToLog();
        } else {
          computeAndSaveLearnedParams();
          renderReviewLogs();
        }
      });
    </script>
  </body>
</html>
"""

SERVER_REVIEW_LOGS_FILE = "/tmp/boatrace_review_logs_db.json"


def load_server_review_logs() -> list:
    try:
        if os.path.exists(SERVER_REVIEW_LOGS_FILE):
            with open(SERVER_REVIEW_LOGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
    except Exception:
        pass
    return []


def save_server_review_logs(logs: list):
    try:
        with open(SERVER_REVIEW_LOGS_FILE, "w", encoding="utf-8") as f:
            json.dump(logs, f, ensure_ascii=False)
    except Exception:
        pass


def append_server_review_log_from_result(rev_res: dict) -> tuple[bool, int]:
    """サーバー取得した公式結果をPython側の学習DB(session_state + JSON)に蓄積"""
    if not rev_res or rev_res.get("status") != "ok":
        return False, len(st.session_state.get("server_review_logs", []))
    meta = rev_res.get("meta", {})
    finish = rev_res.get("finish", [1, 2, 3])
    actual_combo = "-".join(str(x) for x in finish[:3])
    kim = rev_res.get("kimarite", "nige")
    kim_map = {"nige": "逃げ", "sashi": "差し", "makuri": "まくり", "makurisashi": "まくり差し", "nuki": "抜き", "megumare": "恵まれ"}
    venue = meta.get("venueName", "平和島")
    series_name = meta.get("seriesName") or f"{meta.get('dateIso', '')[:7]} {venue}節"
    series_key = f"{venue}｜{series_name}"
    w_course = (rev_res.get("boats", {}).get(str(finish[0]), {}) or {}).get("course", finish[0])
    if kim == "nige":
        m1_pat = "clean_in"
    elif kim == "sashi":
        m1_pat = "c2_sashi_atk" if w_course == 2 else "in_flow"
    elif kim == "makuri":
        m1_pat = "c2_makuri_atk" if w_course == 2 else "center_makuri_atk"
    elif kim == "makurisashi":
        m1_pat = "outer_ms_atk" if w_course >= 5 else "center_ms_atk"
    else:
        m1_pat = "in_flow"

    entry = {
        "venue": venue,
        "seriesName": series_name,
        "seriesKey": series_key,
        "raceDate": meta.get("dateIso", ""),
        "raceNo": str(meta.get("rno", 12)),
        "grade": meta.get("grade", "一般"),
        "actualCombo": actual_combo,
        "m1Combo": actual_combo,
        "kimarite": kim,
        "kimariteName": kim_map.get(kim, "逃げ"),
        "firstMarkPat": m1_pat,
        "dochuType": "overtake_1st" if kim == "nuki" else "none",
        "dochuReason": "turn_power" if kim == "nuki" else "none",
        "payout": rev_res.get("payout3t", 0),
        "isHit": False,
        "isM1Hit": False,
        "missedThirdOnly": False,
    }
    logs = list(st.session_state.get("server_review_logs", []))
    sig = f"{entry['raceDate']}_{entry['venue']}_{entry['raceNo']}_{entry['actualCombo']}"
    logs = [x for x in logs if f"{x.get('raceDate', '')}_{x.get('venue', '')}_{x.get('raceNo', '')}_{x.get('actualCombo', '')}" != sig]
    logs.insert(0, entry)
    st.session_state["server_review_logs"] = logs
    save_server_review_logs(logs)
    return True, len(logs)


def main():
    st.set_page_config(page_title="BOAT RACE 展開シミュレーター PHASE 3 PRO Complete", page_icon="🚤", layout="wide")

    st.markdown(
        """
        <style>
        .block-container { padding-top: 0.8rem !important; padding-bottom: 0.8rem !important; max-width: 1360px; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    if "server_race_data" not in st.session_state:
        st.session_state["server_race_data"] = None
        st.session_state["status_banner"] = (
            "💡 上のバーで日付・レース場・Rを選んで「🔄 公式データ一括取得」を押すと、出走表・直前情報・コース別攻め成功率・レースグレード(G1以上判定)が自動反映されます。"
        )
    if "server_review_data" not in st.session_state:
        st.session_state["server_review_data"] = None
        st.session_state["review_status_banner"] = (
            "💡 日付・レース場・Rを選んで「🏁 公式結果・配当・実ST 自動取得」を押すと、サーバー直結で確定着順・決まり手・節名・本番STが自動反映されます。"
        )
    if "server_review_logs" not in st.session_state:
        st.session_state["server_review_logs"] = load_server_review_logs()

    c_mode, c_date, c_venue, c_rno, c_btn, c_odds = st.columns([1.6, 0.95, 1.35, 0.7, 1.5, 1.2])
    with c_mode:
        app_mode = st.radio(
            "ツール切替",
            ["🚤 予想シミュレーター", "🔬 結果振り返りサイト"],
            horizontal=True,
        )
    with c_date:
        jst_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
        selected_date = st.date_input("開催日", value=jst_now.date())
        hd_str = selected_date.strftime("%Y%m%d")
    with c_venue:
        selected_venue = st.selectbox("レース場 (24場)", VENUE_LIST, index=12, format_func=lambda x: x[1])
        jcd_str = selected_venue[0]
    with c_rno:
        rno_int = st.selectbox("レース", list(range(1, 13)), index=11, format_func=lambda x: f"{x}R")

    if app_mode == "🔬 結果振り返りサイト":
        with c_btn:
            st.write("")
            if st.button("🏁 公式結果・配当・実ST 自動取得", type="primary", use_container_width=True):
                with st.spinner(f"BOAT RACE公式から {hd_str} {selected_venue[1]} {rno_int}R の確定結果を取得中..."):
                    rev_res = fetch_race_result_for_review(hd_str, jcd_str, rno_int)
                    if rev_res.get("status") == "ok":
                        st.session_state["server_review_data"] = rev_res
                        f_str = "-".join(str(x) for x in rev_res.get("finish", []))
                        s_nm = rev_res.get("meta", {}).get("seriesName", "")
                        st.session_state["review_status_banner"] = (
                            f"✅ 結果取得成功【{hd_str} {selected_venue[1]} {rno_int}R / {s_nm}】：確定 {f_str}（右の「💾 サーバー学習DBに蓄積」で即保存できます）"
                        )
                    else:
                        st.error(rev_res.get("message", "結果取得エラー"))
        with c_odds:
            st.write("")
            srv_cnt = len(st.session_state.get("server_review_logs", []))
            if st.button(f"💾 サーバー学習DBに蓄積 ({srv_cnt}R)", use_container_width=True):
                rev_res = st.session_state.get("server_review_data")
                if not rev_res or rev_res.get("status") != "ok":
                    with st.spinner(f"{selected_venue[1]} {rno_int}R を公式から取得して蓄積中..."):
                        rev_res = fetch_race_result_for_review(hd_str, jcd_str, rno_int)
                        if rev_res.get("status") == "ok":
                            st.session_state["server_review_data"] = rev_res
                if rev_res and rev_res.get("status") == "ok":
                    ok, total_cnt = append_server_review_log_from_result(rev_res)
                    if ok:
                        f_str = "-".join(str(x) for x in rev_res.get("finish", []))
                        s_nm = rev_res.get("meta", {}).get("seriesName", "")
                        st.session_state["review_status_banner"] = (
                            f"✅ 学習DBに蓄積完了！（現在 {total_cnt}R 蓄積）【{selected_venue[1]} {rno_int}R / {s_nm} / 確定 {f_str}】→ 予想シミュレーターへ自動連携済"
                        )
                        st.rerun()
                else:
                    st.error((rev_res or {}).get("message", "先に公式結果を取得してください。"))
    else:
        with c_btn:
            st.write("")
            if st.button("🔄 公式データ一括取得 (出走表＋展示＋オッズ)", type="primary", use_container_width=True):
                with st.spinner(f"BOAT RACE公式から {hd_str} {selected_venue[1]} {rno_int}R を取得中..."):
                    res_data = fetch_race_data_from_official(hd_str, jcd_str, rno_int)
                    if res_data.get("status") == "ok":
                        st.session_state["server_race_data"] = res_data
                        names = " / ".join([f"{k}号艇:{v['name']}" for k, v in res_data["boats"].items()])
                        g_raw = res_data.get("meta", {}).get("raceGrade", "ippan")
                        g_str = "一般" if g_raw == "ippan" else g_raw
                        d_str = res_data.get("meta", {}).get("raceDayLabel", "")
                        warns = " | ".join(res_data.get("warnings", []))
                        st.session_state["status_banner"] = (
                            f"✅ 取得成功【{hd_str} {selected_venue[1]} {rno_int}R ({g_str}・{d_str})】：{names} {warns}"
                        )
                    else:
                        st.error(res_data.get("message", "取得エラー"))

        with c_odds:
            st.write("")
            if st.button("💹 最新オッズ更新", use_container_width=True):
                with st.spinner(f"{selected_venue[1]} {rno_int}R の最新3連単オッズを更新中..."):
                    if not st.session_state.get("server_race_data"):
                        st.session_state["server_race_data"] = fetch_race_data_from_official(hd_str, jcd_str, rno_int)
                    else:
                        odds_bundle = fetch_latest_odds_only(hd_str, jcd_str, rno_int)
                        st.session_state["server_race_data"]["odds3t"] = odds_bundle.get("odds3t", {})
                        if odds_bundle.get("settledResult"):
                            st.session_state["server_race_data"]["settledResult"] = odds_bundle["settledResult"]
                    cnt_o = len((st.session_state["server_race_data"] or {}).get("odds3t", {}))
                    st.session_state["status_banner"] = (
                        f"💹 最新オッズ更新完了【{hd_str} {selected_venue[1]} {rno_int}R】：3連単 {cnt_o}通り反映済"
                    )

    active_venues = get_active_venues_for_date(hd_str)
    active_info = f" ｜ 📍 {hd_str} 開催場: {', '.join(active_venues)}" if active_venues else ""
    banner_key = "review_status_banner" if app_mode == "🔬 結果振り返りサイト" else "status_banner"
    st.caption(st.session_state.get(banner_key, "") + active_info)

    server_logs_json = json.dumps(st.session_state.get("server_review_logs", []), ensure_ascii=False)

    if app_mode == "🔬 結果振り返りサイト":
        rev_payload = json.dumps(st.session_state["server_review_data"], ensure_ascii=False)
        rendered_reviewer = EMBEDDED_REVIEWER_HTML.replace(
            "null; // __INJECTED_REVIEW_DATA_MARKER__",
            rev_payload + ";",
            1,
        ).replace(
            "[]; // __INJECTED_SERVER_LOGS_MARKER__",
            server_logs_json + ";",
            1,
        )
        components.html(rendered_reviewer, height=1750, scrolling=True)
    else:
        json_payload = json.dumps(st.session_state["server_race_data"], ensure_ascii=False)
        rendered_html = ULTIMATE_HTML_TEMPLATE.replace("__INJECTED_SERVER_DATA__", json_payload).replace(
            "[]; // __INJECTED_SERVER_LOGS_MARKER__",
            server_logs_json + ";",
            1,
        )
        components.html(rendered_html, height=2750, scrolling=True)


if __name__ == "__main__":
    main()
