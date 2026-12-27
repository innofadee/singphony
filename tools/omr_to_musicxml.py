#!/usr/bin/env python3
"""
Singphony OMR Enhancement Pipeline:
1. Renders PDF pages at 300 DPI (or accepts image files).
2. Removes isolated photocopy speckle noise (area <= 9 px) & normalizes contrast.
3. Runs `homr` per page with `--write-staff-positions`.
4. Uses RapidOCR on cropped strips above each staff to extract printed chord symbols & tempo.
5. Emits visual clarification items (cropped image snippets + candidate chords) for low-confidence/ambiguous spots.
"""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
from rapidocr import RapidOCR

import pdf_text  # noqa: E402
from musicxml_utils import (  # noqa: E402
    CHORD_RE,
    KIND_MAP,
    build_harmony_element,
    load_ocr_rules,
    normalize_chord_text,
    ocr_similarity_key,
    parse_chord_match,
    repair_chord_ocr,
)

AMBIGUOUS_TOKEN_RE = re.compile(r'^[A-Za-z0-9#b♭♯/\(\)\+\-°ø△Δ\|]{1,12}$')
_NON_CHORD_WORD_RE = re.compile(r'^[A-Z][a-z]{2,}$')
_CHORD_SIGNAL_RE = re.compile(r'[#b♭♯/0-9\(\)\+\-°ø△Δ\|]|(?:sus|add|maj|dim|aug|min)', re.IGNORECASE)


def create_fast_ocr() -> RapidOCR:
    """Create RapidOCR tuned for upright engraved/scanned sheet music (no 180-deg cls pass)."""
    return RapidOCR(params={'Global.use_cls': False, 'Global.log_level': 'warning'})


def looks_like_chord_token(tok: str) -> bool:
    """Filter out ordinary prose/names (e.g. 'Brenda', 'Amen') from chord clarification prompts."""
    if not tok or not AMBIGUOUS_TOKEN_RE.match(tok):
        return False
    # Plain capitalized English words with no accidental/digit/chord suffix (e.g. 'Brenda', 'Music')
    if _NON_CHORD_WORD_RE.match(tok) and not re.search(r'(?:sus|add|maj|dim|aug|min)', tok, re.IGNORECASE):
        return False
    if _CHORD_SIGNAL_RE.search(tok):
        return True
    return len(tok) <= 4 and tok[0].upper() in 'ABCDEFG'


def clean_scan(in_path: Path, out_path: Path) -> None:
    img = cv2.imread(str(in_path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise RuntimeError(f'Failed to read image: {in_path}')
    _, inv = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    num, labels, stats, _ = cv2.connectedComponentsWithStats(inv)
    cleaned = img.copy()
    if num > 1:
        lut = np.zeros(num, dtype=np.uint8)
        lut[1:][stats[1:, cv2.CC_STAT_AREA] <= 9] = 255
        cleaned[lut[labels] > 0] = 255
    p_low, p_high = np.percentile(cleaned, (1, 95))
    if p_high > p_low:
        cleaned = np.clip(
            (cleaned.astype(np.float32) - p_low) * (255.0 / (p_high - p_low)), 0, 255
        ).astype(np.uint8)
    cv2.imwrite(str(out_path), cleaned)


def load_staffs(txt_path: Path, img_h: int, img_w: int):
    staffs = []
    if not txt_path.exists():
        return staffs
    for line in txt_path.read_text(encoding='utf-8').splitlines():
        parts = line.strip().split()
        if len(parts) == 5:
            _, xc, yc, w, h = map(float, parts)
            x1 = max(0, int((xc - w / 2) * img_w))
            x2 = min(img_w, int((xc + w / 2) * img_w))
            y1 = max(0, int((yc - h / 2) * img_h))
            y2 = min(img_h, int((yc + h / 2) * img_h))
            staffs.append((x1, y1, x2, y2))
    staffs.sort(key=lambda b: (b[1], b[0]))
    return staffs


def detect_barlines(
    gray: np.ndarray,
    box: tuple[int, int, int, int],
    expected_count: int | None = None,
    min_first_bar_x: int | None = None,
) -> list[int]:
    x1, y1, x2, y2 = box
    roi = gray[y1:y2, x1:x2]
    _, inv = cv2.threshold(roi, 185, 255, cv2.THRESH_BINARY_INV)
    bh, bw = inv.shape
    min_x = int(0.05 * bw)

    raw_cands = []
    for cx in range(min_x, bw - 8):
        wx1, wx2 = max(0, cx - 30), min(bw, cx + 30)
        local_rows = np.where((inv[:, wx1:wx2].mean(axis=1) / 255.0) >= 0.48)[0]
        if len(local_rows) < 2:
            continue
        ly1, ly2 = int(local_rows[0]), int(local_rows[-1])
        if ly2 - ly1 < 32:
            continue
        fill = inv[ly1 : ly2 + 1, cx].mean() / 255.0
        if fill < 0.86:
            continue
        above = inv[max(0, ly1 - 8) : max(0, ly1 - 2), cx].mean() / 255.0 if ly1 >= 8 else 0.0
        below = inv[min(bh, ly2 + 3) : min(bh, ly2 + 9), cx].mean() / 255.0 if ly2 + 9 <= bh else 0.0
        if above >= 0.30 or below >= 0.30:
            continue
        inner_y1, inner_y2 = ly1 + 3, max(ly1 + 5, ly2 - 2)
        lg = inv[inner_y1:inner_y2, max(0, cx - 10) : max(1, cx - 3)].mean() / 255.0
        rg = inv[inner_y1:inner_y2, min(bw - 1, cx + 4) : min(bw, cx + 11)].mean() / 255.0
        if lg < 0.25 and rg < 0.25:
            gx = x1 + cx
            col_mass = float((inv[ly1 : ly2 + 1, max(0, cx - 3) : min(bw, cx + 4)].mean(axis=0) / 255.0).sum())
            top_beam = float(inv[ly1 : min(bh, ly1 + 10), max(0, cx - 12) : min(bw, cx + 12)].mean() / 255.0)
            bot_beam = float(inv[max(0, ly2 - 9) : ly2 + 1, max(0, cx - 12) : min(bw, cx + 12)].mean() / 255.0)
            beam_pen = 0.80 * max(0.0, max(top_beam, bot_beam) - 0.45)
            score = float(fill - (lg + rg) + 0.25 * col_mass - beam_pen)
            if not raw_cands or gx - raw_cands[-1][0] > 45:
                raw_cands.append((gx, score))
            elif score > raw_cands[-1][1]:
                raw_cands[-1] = (gx, score)

    # Remove final end-of-staff barline if within 4% of x2, plus false start repeat/clef lines before min_first_bar_x
    internal = [
        (gx, sc)
        for gx, sc in raw_cands
        if gx < x2 - int(0.04 * bw) and (min_first_bar_x is None or gx >= min_first_bar_x)
    ]
    if expected_count is not None and expected_count > 1:
        need = expected_count - 1
        if len(internal) > need:
            # Keep the cleanest `need` barlines separated by >= 110px (or >= 45px for pickup at start)
            selected = []
            for gx, sc in sorted(internal, key=lambda item: item[1], reverse=True):
                if all(abs(gx - sx) >= 110 for sx in selected):
                    selected.append(gx)
                    if len(selected) == need:
                        break
            internal_xs = sorted(selected)
        else:
            internal_xs = [gx for gx, _ in internal]
    else:
        internal_xs = [gx for gx, _ in internal]

    return internal_xs + [x2]


def suggest_chord_candidates(raw_txt: str, valid_match: re.Match | None) -> list[str]:
    candidates = []
    norm_raw = normalize_chord_text(raw_txt)
    if valid_match:
        candidates.append(norm_raw or raw_txt)
    swaps = {
        '96': ['Bb', 'B', 'G6'],
        'B6': ['Bb', 'B', 'B7'],
        '8b': ['Bb', 'B'],
        '8': ['B', 'Bb'],
        '67': ['G7', 'C7'],
        '6': ['G', 'G7'],
        'C6': ['C', 'Cm', 'C/G'],
        'F6': ['F', 'Fm', 'F/C'],
    }
    if raw_txt in swaps:
        candidates.extend(swaps[raw_txt])

    if not valid_match:
        candidates.extend(repair_chord_ocr(raw_txt))
        # Recover slash chords where '/' was misread as '1', 'l', 'I', or '|' (e.g. G1D, G|D, GlD -> G/D)
        slash_fix = re.match(r'^([A-Ga-g][#b]?)[1lI\|]([A-Ga-g][#b]?)$', raw_txt)
        if slash_fix:
            candidates.append(normalize_chord_text(f'{slash_fix.group(1)}/{slash_fix.group(2)}'))
        slash_qual_fix = re.match(
            r'^([A-Ga-g][#b]?(?:maj7|m7b5|m7|m|sus4|sus2|7|6)?)[1lI\|]([A-Ga-g][#b]?)$',
            raw_txt,
            re.IGNORECASE,
        )
        if slash_qual_fix:
            candidates.append(normalize_chord_text(f'{slash_qual_fix.group(1)}/{slash_qual_fix.group(2)}'))

        # Recover sus4 / add9 OCR confusions (su54 -> sus4, susA -> sus4, addq -> add9)
        sus_fix = (
            raw_txt.replace('su54', 'sus4')
            .replace('su5', 'sus')
            .replace('susA', 'sus4')
            .replace('addq', 'add9')
            .replace('bS', 'b5')
        )
        guess = (
            sus_fix.replace('9', 'B')
            .replace('6', 'b')
            .replace('8', 'B')
            .replace('0', 'D')
        )
        for cand_raw in (sus_fix, guess):
            norm_cand = normalize_chord_text(cand_raw)
            if CHORD_RE.match(norm_cand):
                candidates.append(norm_cand)
        if len(raw_txt) >= 1 and raw_txt[0].upper() in 'ABCDEFG':
            acc = raw_txt[1] if len(raw_txt) >= 2 and raw_txt[1] in ('b', '#', '♭', '♯') else ''
            acc = acc.replace('♭', 'b').replace('♯', '#')
            base = raw_txt[0].upper() + acc
            candidates.extend([base, base + 'm', base + '7', base + 'sus4'])

    seen = []
    for c in candidates:
        nc = normalize_chord_text(c)
        if CHORD_RE.match(nc) and nc not in seen:
            seen.append(nc)
    return seen[:4]


def crop_to_data_url(img: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> str:
    h, w = img.shape[:2]
    cx1, cy1 = max(0, x1), max(0, y1)
    cx2, cy2 = min(w, x2), min(h, y2)
    crop = img[cy1:cy2, cx1:cx2]
    if crop.shape[1] > 420:
        scale = 420.0 / crop.shape[1]
        crop = cv2.resize(crop, (420, max(40, int(crop.shape[0] * scale))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode('.png', crop)
    if not ok:
        return ''
    return 'data:image/png;base64,' + base64.b64encode(buf.tobytes()).decode('ascii')


# ---------------------------------------------------------------------------
# Lyric token helpers: CJK chars + Latin words (e.g. "Emmanuel") + Simplified->Traditional
# ---------------------------------------------------------------------------
_S2T = dict(zip(
    '内虚飞这个们来时会为后见观说话难么离开关门间头发远动经过还进边点两总无书东业丛严乐习乡买乱争于亏云亚产亲仅从仑仓仪众优伙传伤伦伟侠侣侥侦侧俭债倾偿储儿兑党兰养兽冈册写军农冲决况冻净凉减凤击创划则刚剑剧劝办务动励劲势勋区医华协单卖卢卫却厅历压厌厕厢县参双变叙叠号叹吓吗启呐员响哑响唤啰啸喷嘱团园围图圣场坏块坚坛坟坠垄垒垦声壳处备复够头夺奋奖妇妈姗娱婴孙学宁宝实宠审宪宫宽宾对寻导寿将尔尘尝尽层属岁岂岗岛岭峡崭巩币帅师帐带帮幂并广庄庆库应庙废开异弃张弥弯弹强归当录彦彻征径忆忏态怀总恋恶恼悬惊惧惨惩惯愤愿慑懒戏战户扑执扩扫扬扰抚抛抢护报拟拥择挂挡挣挥损换捣据掷揽搀摄摆摇摊撑数断无旧显晒晓晕暂术机杀杂权条来杨杰极构枪柜标栏树样桥梦检楼欢欧歼残殴毁毕气氢汇汉污沟没沪泪泽洁洒浅测济浑浓涛涝润涨渐渔温湾溃满滚滥滨滩灭灯灵灾炉点炼烁烂烛烦烧热焕爱爷牵犹状独狭狮猎猪献环现琐电画畅疗疮痒痴盏盐监盖盘着矿砖础硕确碍礼祢祷禄离种秘积称稳穷窃窍竞笔笼筑签简类粮紧纠红纪约级纯纲纳纵纷纸纹线练组细织终绍经结绕绘给络绝统继续绪绳维绵综绿缓编缘缚缝缩网罗罚罢羡翘耸聪肃肠肤肿胀胁胆胜脉脏脑脚脱腊艰艺节芦苏苹茧药荐荣荡荧获莲菜萝蒙蓝薪虑虫虽蚀蚁蛮蜡衅补表衬袄裤规视览觉誉计订认讨让训议讯记讲许论讼设访证评识诉诊词译试诗诚话诞诱语误说请诸读课谁调谅谈谊谋谎谐谓谜谢谣谦谨谱谷贝贞负贡财责贤败账货质贩贪贫购贯贱贵贷贸费贺贼贾资赋赌赏赐赔赖赚赛赞赠赢赵趋跃践踪躯车轧轨转轮软轰载轻辅辆辈输辑辞辩边达迁迈运还这进远违连迟适选递遗邓邮邻郑酝酱释里鉴钉针钓钟钢钥钦钱铁铃铅银铜铺链销锁锅锋锐错锡键锦镇镜长门闪闭问闯闲间闷闹闻阀阁阅队阳阴阵阶际陆陈陕陨险随隐难雏雾霁静顶项顺须顾顿颁预领颇频颗题额颜风飘飞饥饭饮饰饱饼馆馋馒驱驳驴驶驻驾骂骄骆验骑骗骚鱼鲁鲜鸟鸡鸣鸭鸽鹅鹤鹰麦黄齐齿龄龙龟',
    '內虛飛這個們來時會為後見觀說話難麼離開關門間頭發遠動經過還進邊點兩總無書東業叢嚴樂習鄉買亂爭於虧雲亞產親僅從侖倉儀眾優夥傳傷倫偉俠侶僥偵側儉債傾償儲兒兌黨蘭養獸岡冊寫軍農衝決況凍淨涼減鳳擊創劃則剛劍劇勸辦務動勵勁勢勳區醫華協單賣盧衛卻廳歷壓厭廁廂縣參雙變敘疊號嘆嚇嗎啟吶員響啞響喚囉嘯噴囑團園圍圖聖場壞塊堅壇墳墜壟壘墾聲殼處備復夠頭奪奮獎婦媽姍娛嬰孫學寧寶實寵審憲宮寬賓對尋導壽將爾塵嘗盡層屬歲豈崗島嶺峽嶄鞏幣帥師帳帶幫冪並廣莊慶庫應廟廢開異棄張彌彎彈強歸當錄彥徹徵徑憶懺態懷總戀惡惱懸驚懼慘懲慣憤願懾懶戲戰戶撲執擴掃揚擾撫拋搶護報擬擁擇掛擋掙揮損換搗據擲攬攙攝擺搖攤撐數斷無舊顯曬曉暈暫術機殺雜權條來楊傑極構槍櫃標欄樹樣橋夢檢樓歡歐殲殘毆毀畢氣氫匯漢汙溝沒滬淚澤潔灑淺測濟渾濃濤澇潤漲漸漁溫灣潰滿滾濫濱灘滅燈靈災爐點煉爍爛燭煩燒熱煥愛爺牽猶狀獨狹獅獵豬獻環現瑣電畫暢療瘡癢癡盞鹽監蓋盤著礦磚礎碩確礙禮禰禱祿離種祕積稱穩窮竊竅競筆籠築簽簡類糧緊糾紅紀約級純綱納縱紛紙紋線練組細織終紹經結繞繪給絡絕統繼續緒繩維綿綜綠緩編緣縛縫縮網羅罰罷羨翹聳聰肅腸膚腫脹脅膽勝脈臟腦腳脫臘艱藝節蘆蘇蘋繭藥薦榮蕩熒獲蓮菜蘿蒙藍薪慮蟲雖蝕蟻蠻蠟釁補表襯襖褲規視覽覺譽計訂認討讓訓議訊記講許論訟設訪證評識訴診詞譯試詩誠話誕誘語誤說請諸讀課誰調諒談誼謀謊諧謂謎謝謠謙謹譜谷貝貞負貢財責賢敗賬貨質販貪貧購貫賤貴貸貿費賀賊賈資賦賭賞賜賠賴賺賽讚贈贏趙趨躍踐蹤軀車軋軌轉輪軟轟載輕輔輛輩輸輯辭辯邊達遷邁運還這進遠違連遲適選遞遺鄧郵鄰鄭醞醬釋裡鑑釘針釣鐘鋼鑰欽錢鐵鈴鉛銀銅鋪鏈銷鎖鍋鋒銳錯錫鍵錦鎮鏡長門閃閉問闖閒間悶鬧聞閥閣閱隊陽陰陣階際陸陳陝隕險隨隱難雛霧霽靜頂項順須顧頓頒預領頗頻顆題額顏風飄飛飢飯飲飾飽餅館饞饅驅駁驢駛駐駕罵驕駱驗騎騙騷魚魯鮮鳥雞鳴鴨鴿鵝鶴鷹麥黃齊齒齡龍龜'))
# 'Zhi' etc. kept explicit: 祢 is a legitimate Traditional hymn char and must stay.
_S2T.update({'颂': '頌', '该': '該', '诵': '誦', '赎': '贖', '怜': '憐', '赦': '赦', '诺': '諾', '誓': '誓', '凯': '凱', '纪': '紀'})
_S2T.pop('祢', None)


def to_traditional(txt: str) -> str:
    return ''.join(_S2T.get(c, c) for c in txt)


_VOWEL_SPLITS = ('ue', 'ua', 'uo', 'io', 'ia', 'eo', 'ie')


def split_latin_syllables(word: str) -> list[str]:
    """Rough English syllabifier so e.g. 'Emmanuel' -> ['Em','ma','nu','el'] (one syllable per note)."""
    w = word.strip("-'")
    if not w:
        return []
    if '-' in w:
        return [p for p in w.split('-') if p]
    low = w.lower()
    # Mark vowel groups, splitting common hiatus pairs (u-e, i-a ...)
    vowels = 'aeiouy'
    groups = []  # (start, end)
    i = 0
    while i < len(low):
        if low[i] in vowels:
            j = i
            while j < len(low) and low[j] in vowels:
                j += 1
            k = i
            while k < j:
                if k + 2 <= j and low[k:k + 2] in _VOWEL_SPLITS:
                    groups.append((k, k + 1))
                    k += 1
                else:
                    groups.append((k, j))
                    break
            i = j
        else:
            i += 1
    if len(groups) <= 1:
        return [w]
    cuts = []
    for (s1, e1), (s2, _e2) in zip(groups, groups[1:]):
        cons = s2 - e1
        if cons <= 0:
            cuts.append(e1)
        elif cons == 1:
            cuts.append(e1)
        else:
            cuts.append(e1 + cons // 2 if cons > 2 else e1 + 1)
    out, prev = [], 0
    for c in cuts:
        out.append(w[prev:c])
        prev = c
    out.append(w[prev:])
    return [o for o in out if o]


_SECTION_OR_NAV_RE = re.compile(
    r'^(?:intro|verse|vcrse|pre-?chorus|chorus|c[hn0o]+r?us|bridge|bndge|brldge|'
    r'coda|outro|ending|tag|interlude|refrain|vamp|solo|instr(?:umental)?|'
    r'repeat|fine|to\s*coda|al\s*(?:coda|fine)|d\.?\s*s\.?|d\.?\s*c\.?|'
    r'rit\.?|cresc\.?|dim\.?|capo|tempo|vcis)\b',
    re.IGNORECASE,
)
_CHORD_FRAG_WORD_RE = re.compile(r'^(?:add\d*|sus\d*|maj\d*|dim\d*|aug|min)$', re.IGNORECASE)
_LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z\'-]*[A-Za-z]|[A-Za-z]")


def strip_non_lyric_text(txt: str) -> str:
    """Remove section labels (Verse/Chorus/Bridge), nav marks (D.S./D.C./Fine), chord symbols,
    and tiny 1-2 char Latin OCR noise so they never shift real lyrics onto wrong notes."""
    if not txt:
        return ''
    # Drop whole navigation phrases first (e.g. 'D.S. al Coda', 'To Coda', 'Pre-Chorus 1')
    cleaned = re.sub(
        r'\b(?:D\.?\s*S\.?|D\.?\s*C\.?)(?:\s+al\s+(?:Coda|Fine))?\b',
        ' ',
        txt,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r'\bTo\s+Coda\b', ' ', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\bPre-?\s*Chorus\b', ' ', cleaned, flags=re.IGNORECASE)
    kept_parts: list[str] = []
    pos = 0
    for m in _LATIN_WORD_RE.finditer(cleaned):
        kept_parts.append(cleaned[pos : m.start()])
        w = m.group(0)
        pos = m.end()
        # Keep genuine English lyric words/syllables (e.g. 'Emmanuel', 'Hosanna', 'el' after a barline)
        if (
            len(w) <= 1
            or w.lower() in ('al', 'ds', 'dc')
            or (len(w) == 2 and (w.isupper() or re.fullmatch(r'[A-G][#bm769]', w)))
            or _SECTION_OR_NAV_RE.match(w)
            or _CHORD_FRAG_WORD_RE.match(w)
            or (parse_chord_match(w) is not None and not w.isalpha())
            or re.fullmatch(r'[A-G][#b]?(?:m|maj|min|dim|aug|sus|add)[0-9]*', w)
        ):
            kept_parts.append(' ')
        else:
            kept_parts.append(w)
    kept_parts.append(cleaned[pos:])
    return ''.join(kept_parts)


def lyric_tokens(txt: str) -> list[str]:
    """Split OCR text into lyric syllable tokens: each CJK char, plus Latin words split into syllables.
    Multi-syllable Latin words are returned with '-' markers ('Em-', '-ma-', '-nu-', '-el') for <syllabic>."""
    txt = strip_non_lyric_text(to_traditional(txt))
    tokens: list[str] = []
    for m in re.finditer(r'[\u4e00-\u9fff]|[A-Za-z][A-Za-z\'-]*[A-Za-z]|[A-Za-z]', txt):
        tok = m.group(0)
        if len(tok) == 1 and '\u4e00' <= tok <= '\u9fff':
            tokens.append(tok)
            continue
        syl = split_latin_syllables(tok)
        if len(syl) == 1:
            tokens.append(syl[0])
        else:
            for i, sy in enumerate(syl):
                tokens.append(('-' if i > 0 else '') + sy + ('-' if i < len(syl) - 1 else ''))
    return tokens


def add_lyric_element(n_el: ET.Element, token: str) -> None:
    """Attach <lyric> to a note; '-' prefix/suffix markers map to syllabic begin/middle/end."""
    starts = token.startswith('-')
    ends = token.endswith('-')
    text = token.strip('-') or token
    syllabic = 'middle' if starts and ends else 'end' if starts else 'begin' if ends else 'single'
    lyr = ET.SubElement(n_el, 'lyric', number='1')
    ET.SubElement(lyr, 'syllabic').text = syllabic
    ET.SubElement(lyr, 'text').text = text


def _measure_note_rows(m_el: ET.Element):
    """Singable notes of a measure (skip rests, chord stacks, tie-stops): (note_el, duration, has_lyric)."""
    rows = []
    for n in m_el.findall('note'):
        if n.find('rest') is not None or n.find('chord') is not None:
            continue
        if any(t.get('type') == 'stop' for t in n.findall('tie')):
            continue
        rows.append((n, float(n.findtext('duration') or '0'), n.find('lyric') is not None))
    return rows


def audit_and_repair_lyrics(parts: list[ET.Element], vocal_part_indices: list[int]) -> list[str]:
    """Cross-check lyrics between vocal parts and repair/flag gaps. Returns warning strings.
    - Same rhythm in two vocal parts and one lacks (some) lyrics -> copy syllables across.
    - Notes still without lyrics next to lyric-bearing notes -> warn for manual review.
    - Different lyric text for same rhythm across parts -> warn."""
    warnings: list[str] = []
    vp = [parts[i] for i in vocal_part_indices]
    if not vp:
        return warnings
    meas = [p.findall('measure') for p in vp]
    n_meas = min(len(m) for m in meas)
    for mi in range(n_meas):
        rows = [_measure_note_rows(m[mi]) for m in meas]
        num = meas[0][mi].get('number', str(mi + 1))
        for a in range(len(rows)):
            for b in range(len(rows)):
                if a == b or not rows[a] or len(rows[a]) != len(rows[b]):
                    continue
                if [d for _, d, _ in rows[a]] != [d for _, d, _ in rows[b]]:
                    continue
                if all(h for _, _, h in rows[a]) and not all(h for _, _, h in rows[b]):
                    for (na, _, _), (nb, _, hb) in zip(rows[a], rows[b]):
                        if hb:
                            nb.remove(nb.find('lyric'))
                        import copy
                        nb.append(copy.deepcopy(na.find('lyric')))
                    warnings.append(f'M{num}: 聲部{b + 1} 歌詞不完整，已依相同節奏的聲部{a + 1}補齊（請人工確認）')
                    rows[b] = _measure_note_rows(meas[b][mi])
        for pi, r in enumerate(rows):
            have = [h for _, _, h in r]
            if r and any(have) and not all(have):
                warnings.append(f'M{num}: 聲部{pi + 1} 有 {have.count(False)}/{len(r)} 個音符缺歌詞')
        texts = [[n.findtext('lyric/text') for n, _, _ in r] for r in rows]
        for a in range(len(rows)):
            for b in range(a + 1, len(rows)):
                if len(rows[a]) == len(rows[b]) and rows[a] and texts[a] != texts[b] and all(texts[a]) and all(texts[b]):
                    warnings.append(f'M{num}: 聲部{a + 1}/{b + 1} 節奏相同但歌詞不同 {texts[a]} vs {texts[b]}')
    # Whole vocal measures with notes but no lyrics surrounded by lyric measures (likely missed OCR, e.g. English words)
    for pi, ms in enumerate(meas):
        has = [any(h for _, _, h in _measure_note_rows(m)) for m in ms]
        has_notes = [bool(_measure_note_rows(m)) for m in ms]
        for mi in range(1, len(ms) - 1):
            if has_notes[mi] and not has[mi] and (has[mi - 1] or has[mi + 1]) and len(_measure_note_rows(ms[mi])) >= 2:
                if not any(other[mi] for k, other in enumerate([[any(h for _, _, h in _measure_note_rows(m)) for m in mm] for mm in meas]) if k != pi):
                    warnings.append(f'M{ms[mi].get("number", mi + 1)}: 聲部{pi + 1} 整小節無歌詞（可能是未辨識的英文/特殊字）')
    return warnings


def _extract_nav_marks_from_text(raw_nav: str, cx_mid: float, score: float) -> list[tuple[str, float, str]]:
    """Extract navigation marks (D.C., D.S., To Coda, Fine, Segno) from an OCR text box."""
    marks: list[tuple[str, float, str]] = []
    txt = (raw_nav or '').strip()
    if not txt:
        return marks
    if re.search(r'\bD\.?\s*C\.?(?:\s+al\s+(?:Fine|Coda))?\b', txt, re.I):
        marks.append(('dacapo', float(cx_mid), 'D.C.'))
    if re.search(r'\bD\.?\s*S\.?(?:\s+al\s+(?:Fine|Coda))?\b', txt, re.I):
        marks.append(('dalsegno', float(cx_mid), 'D.S.'))
    if re.search(r'\bTo\s+Coda\b', txt, re.I):
        marks.append(('tocoda', float(cx_mid), 'To Coda'))
    elif re.search(r'\bFine\.?\b', txt, re.I) and not re.search(r'\bal\s+Fine\b', txt, re.I):
        marks.append(('fine', float(cx_mid), 'Fine'))
    if score >= 0.60 and re.fullmatch(r'(?:𝄋|Segno)', txt, re.I):
        marks.append(('segno', float(cx_mid), 'S'))
    return marks


def extract_staff_lyrics(
    ocr: RapidOCR,
    img: np.ndarray,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    next_y1: int | None = None,
    page_cjk_items: list[tuple[float, float, float, list[str], float]] | None = None,
    nav_marks_out: list[tuple[str, float, str]] | None = None,
):
    """Extract top CJK lyric characters below a vocal staff with estimated x-centers.
    Uses larger strip padding (48px) on un-despeckled image + full-page OCR fallback so thin Chinese strokes aren't dropped.
    Also appends any navigation marks (D.S. al Fine, D.C., Fine, To Coda) found below the staff into nav_marks_out.
    """
    h, w = img.shape[:2]
    sh = max(40, y2 - y1)
    band_y1 = max(0, int(y2 - 0.05 * sh))
    max_y2 = int(y2 + 2.1 * sh)
    if next_y1 is not None and next_y1 > y2 + 12:
        max_y2 = min(max_y2, int(next_y1 - 0.55 * sh))
    band_y2 = min(h, max_y2)
    if band_y2 <= band_y1 + 8:
        return []
    pad_x1 = max(0, x1 - 40)
    pad_x2 = min(w, x2 + 50)
    strip = img[band_y1:band_y2, pad_x1:pad_x2]
    border = 48
    strip_pad = cv2.copyMakeBorder(
        strip, border, border, border, border, cv2.BORDER_CONSTANT, value=(255, 255, 255)
    )
    res = ocr(strip_pad)

    raw_items = []
    if res and res.txts:
        for box, txt, score in zip(res.boxes, res.txts, res.scores):
            bx1 = float(min(pt[0] for pt in box) - border + pad_x1)
            bx2 = float(max(pt[0] for pt in box) - border + pad_x1)
            if nav_marks_out is not None:
                nav_marks_out.extend(
                    _extract_nav_marks_from_text(txt, (bx1 + bx2) / 2.0, float(score))
                )
            chars = lyric_tokens(txt)
            if not chars:
                continue
            min_score = 0.62 if len(chars) == 1 else 0.40
            if score < min_score:
                continue
            cy_abs = float(sum(pt[1] for pt in box) / 4.0 - border + band_y1)
            raw_items.append((cy_abs, bx1, bx2, chars, float(score)))

    # Merge any missed CJK lyric boxes from the full-page OCR pass within this staff band
    if page_cjk_items:
        for cy_abs, bx1, bx2, chars, score in page_cjk_items:
            if not (band_y1 <= cy_abs <= band_y2):
                continue
            if bx2 < pad_x1 or bx1 > pad_x2:
                continue
            overlaps = False
            for _, ex1, ex2, _, _ in raw_items:
                inter = max(0.0, min(bx2, ex2) - max(bx1, ex1))
                min_w = max(1.0, min(bx2 - bx1, ex2 - ex1))
                if inter / min_w >= 0.35:
                    overlaps = True
                    break
            if not overlaps:
                raw_items.append((cy_abs, bx1, bx2, chars, score))

    if not raw_items:
        return []

    # Cluster detections into horizontal rows (within 0.32*sh) and pick the topmost genuine lyric row.
    # This keeps Verse 1 only on multi-verse scores while preventing stray 1-char beam/ledger noise (e.g. '一') from hiding real lyrics.
    raw_items.sort(key=lambda item: item[0])
    rows: list[list[tuple[float, float, float, list[str], float]]] = []
    for item in raw_items:
        placed = False
        for row in rows:
            row_cy = sum(it[0] for it in row) / len(row)
            if abs(item[0] - row_cy) <= 0.32 * sh:
                row.append(item)
                placed = True
                break
        if not placed:
            rows.append([item])

    def _row_char_count(r):
        return sum(len(it[3]) for it in r)

    substantial_rows = [r for r in rows if _row_char_count(r) >= 3]
    chosen_row = substantial_rows[0] if substantial_rows else max(rows, key=_row_char_count)

    out = []
    char_widths = [
        (bx2 - bx1) / len(chars)
        for _, bx1, bx2, chars, _score in chosen_row
        if chars and (bx2 - bx1) >= 10
    ]
    char_h = (
        max(22.0, min(60.0, float(np.median(char_widths))))
        if char_widths
        else max(24.0, min(55.0, 0.45 * sh))
    )
    for _, bx1, bx2, chars, _score in chosen_row:
        span = max(8.0, bx2 - bx1)
        step = span / len(chars)
        for idx, ch in enumerate(chars):
            out.append((float(bx1 + (idx + 0.5) * step), ch))

    # Recover isolated single-stroke '一' missed by text detector along the exact lyric row baseline
    row_cy = sum(it[0] for it in chosen_row) / len(chosen_row)
    ry1 = max(band_y1, int(row_cy - 0.55 * char_h))
    ry2 = min(band_y2, int(row_cy + 0.55 * char_h))
    if ry2 > ry1 + 6 and pad_x2 > pad_x1 + 10:
        gray_img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        row_strip = gray_img[ry1:ry2, pad_x1:pad_x2]
        _, inv = cv2.threshold(row_strip, 185, 255, cv2.THRESH_BINARY_INV)
        for _, bx1, bx2, _, _ in chosen_row:
            mx1 = max(0, int(bx1 - pad_x1) - 4)
            mx2 = min(inv.shape[1], int(bx2 - pad_x1) + 4)
            if mx2 > mx1:
                inv[:, mx1:mx2] = 0
        col_has = inv.max(axis=0) > 0
        sx = None
        for x in range(len(col_has) + 1):
            active = x < len(col_has) and bool(col_has[x])
            if active and sx is None:
                sx = x
            elif not active and sx is not None:
                sub = inv[:, sx:x]
                ys, xs = np.where(sub > 0)
                if len(ys) > 0:
                    cw = int(xs.max() - xs.min() + 1)
                    ch = int(ys.max() - ys.min() + 1)
                    cy_rel = float((ys.min() + ys.max()) / 2.0 + ry1)
                    area = int(len(ys))
                    if (
                        0.45 * char_h <= cw <= 1.35 * char_h
                        and 2 <= ch <= max(10, int(0.28 * char_h))
                        and cw / max(1, ch) >= 2.8
                        and abs(cy_rel - row_cy) <= 0.28 * char_h
                        and area / max(1, cw * ch) >= 0.45
                    ):
                        cx_yi = float(pad_x1 + sx + (xs.min() + xs.max()) / 2.0)
                        if all(abs(cx_yi - ex) >= 0.45 * char_h for ex, _ in out):
                            out.append((cx_yi, '一'))
                sx = None

    out.sort(key=lambda item: item[0])
    return out


def extract_page_cjk_items(ocr: RapidOCR, img: np.ndarray) -> list[tuple[float, float, float, list[str], float]]:
    """Run one full-page OCR pass on raw crisp image to catch any Chinese lyric lines that wide strip crops miss."""
    res = ocr(img)
    items = []
    if not res or not res.txts:
        return items
    for box, txt, score in zip(res.boxes, res.txts, res.scores):
        chars = lyric_tokens(txt)
        if not chars:
            continue
        min_score = 0.65 if len(chars) == 1 else 0.45
        if score < min_score:
            continue
        bx1 = float(min(pt[0] for pt in box))
        bx2 = float(max(pt[0] for pt in box))
        cy = float(sum(pt[1] for pt in box) / 4.0)
        items.append((cy, bx1, bx2, chars, float(score)))
    return items


def extract_tempo_and_chords(
    ocr: RapidOCR,
    img: np.ndarray,
    staffs,
    text_lyrics=None,
    extract_tempo: bool = True,
    extract_chords: bool = True,
):
    """text_lyrics: optional per-staff [(x_px, syllable)] taken from the PDF text layer (exact; skips lyric OCR).
    extract_tempo: skip top-strip tempo OCR on later pages once tempo is already detected.
    extract_chords: skip chord-strip OCR on multi-part scores (chords are only injected for 1-part lead sheets).
    """
    h, w = img.shape[:2]
    tempo = None
    page_cjk_items = extract_page_cjk_items(ocr, img) if text_lyrics is None else []

    if extract_tempo:
        top_strip = img[0 : int(h * 0.25), 0:w]
        res_top = ocr(top_strip)
        if res_top and res_top.txts:
            for txt in res_top.txts:
                m = re.search(r'=\s*(\d{2,3})\b', txt)
                if m:
                    val = int(m.group(1))
                    if 35 <= val <= 240:
                        tempo = val
                        break

    staff_chords = []
    staff_suspects = []
    staff_lyrics = []
    staff_nav_marks = []
    for idx, (x1, y1, x2, y2) in enumerate(staffs):
        sh = max(40, y2 - y1)
        chords = []
        suspects = []
        nav_marks = []
        if extract_chords:
            band_y1 = max(0, int(y1 - 2.1 * sh))
            band_y2 = max(band_y1 + 10, int(y1 + 0.1 * sh))
            pad_x1 = max(0, x1 - 30)
            strip = img[band_y1:band_y2, pad_x1 : min(w, x2 + 20)]
            strip_pad = cv2.copyMakeBorder(
                strip, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=(255, 255, 255)
            )
            res = ocr(strip_pad)
            raw_items = []
            need_2x = True
            if res and res.txts:
                need_2x = False
                for box, txt, score in zip(res.boxes, res.txts, res.scores):
                    t1 = txt.strip()
                    sc = float(score)
                    bx1 = float(min(pt[0] for pt in box) - 20 + pad_x1)
                    bx2 = float(max(pt[0] for pt in box) - 20 + pad_x1)
                    cy = float(sum(pt[1] for pt in box) / 4.0)
                    raw_items.append([bx1, bx2, cy, t1, sc])
                    # Trigger adaptive 2x pass only when a chord-like token is low-confidence or fails to parse cleanly
                    if not parse_chord_match(t1):
                        if looks_like_chord_token(t1) or repair_chord_ocr(t1):
                            need_2x = True
                    elif sc < 0.85:
                        need_2x = True

            # Adaptive second pass on a 2x upscaled strip when 1x was empty, low-confidence, or garbled.
            res2 = None
            if need_2x:
                strip_2x = cv2.resize(strip_pad, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
                res2 = ocr(strip_2x)
        else:
            band_y1 = 0
            res = None
            res2 = None
            raw_items = []
        if extract_chords and ((res and res.txts) or (res2 and res2.txts)):
            if res2 and res2.txts:
                for box, txt, score in zip(res2.boxes, res2.txts, res2.scores):
                    bx1 = float(min(pt[0] for pt in box) / 2.0 - 20 + pad_x1)
                    bx2 = float(max(pt[0] for pt in box) / 2.0 - 20 + pad_x1)
                    cy = float(sum(pt[1] for pt in box) / 8.0)
                    t2 = txt.strip()
                    hit = None
                    for it in raw_items:
                        inter = max(0.0, min(bx2, it[1]) - max(bx1, it[0]))
                        if inter / max(1.0, min(bx2 - bx1, it[1] - it[0])) >= 0.35 and abs(cy - it[2]) <= 0.5 * sh:
                            hit = it
                            break
                    if hit is None:
                        raw_items.append([bx1, bx2, cy, t2, float(score)])
                    else:
                        # Prefer whichever reading is a valid chord (and longer / more specific); else higher score
                        v1, v2 = bool(parse_chord_match(hit[3])), bool(parse_chord_match(t2))
                        better = (v2 and not v1) or (v1 == v2 and v2 and len(t2) > len(hit[3]) and t2.startswith(hit[3])) \
                            or (v1 == v2 and not v2 and float(score) > hit[4])
                        if better:
                            hit[0], hit[1], hit[3], hit[4] = min(hit[0], bx1), max(hit[1], bx2), t2, float(score)
            raw_items.sort(key=lambda it: it[0])

            merged_items = []
            for it in raw_items:
                if merged_items:
                    prev = merged_items[-1]
                    gap = it[0] - prev[1]
                    same_line = abs(it[2] - prev[2]) <= 0.35 * sh
                    frag = it[3].replace(' ', '')
                    if (
                        same_line
                        and -6 <= gap <= max(18.0, 0.32 * sh)
                        and re.match(r'^(?:/[A-Ga-g][#b]?|sus[24]?|add[29]|maj[79]?|m7b5|dim7?|aug|7sus[24]?)$', frag, re.IGNORECASE)
                    ):
                        cand_joined = normalize_chord_text(prev[3] + frag)
                        if CHORD_RE.match(cand_joined):
                            prev[1] = max(prev[1], it[1])
                            prev[3] = cand_joined
                            prev[4] = min(prev[4], it[4])
                            continue
                merged_items.append(it)

            for bx1_f, bx2_f, _cy, raw_txt, score in merged_items:
                raw_nav = raw_txt.strip()
                cx_mid = (bx1_f + bx2_f) / 2.0
                nav_marks.extend(_extract_nav_marks_from_text(raw_nav, float(cx_mid), float(score)))
                m_end = re.fullmatch(r'([1-6](?:\s*[,\.]\s*[1-6])*)\.', raw_nav)
                if m_end and score >= 0.45:
                    end_nums = ','.join(re.findall(r'[1-6]', m_end.group(1)))
                    if end_nums:
                        nav_marks.append(('ending', float(cx_mid), end_nums))
                    continue
                raw = raw_txt.replace('♭', 'b').replace('♯', '#')
                if raw.startswith('(') and raw.endswith(')'):
                    inner = raw[1:-1].strip()
                    if parse_chord_match(inner):
                        raw = inner
                    else:
                        continue
                if re.fullmatch(r'\d+', raw) and int(raw) not in (96, 67, 6, 8):
                    continue
                raw = re.sub(r'^\d+\s+', '', raw)
                if re.match(r'^(intro|verse|c[hn0o]+r?us|chorus|coda|outro|bridge|pre-?chorus|vcis|ending|tag|interlude)\b', raw.strip(), re.IGNORECASE):
                    continue
                # Glue tight internal chord spaces without joining two distinct chords in the same box
                raw = re.sub(r'\s*(/)\s*', r'\1', raw)
                raw = re.sub(
                    r'\b([A-Ga-g][#b]?)\s+(sus[24]?|add[29]|maj[79]?|m7b5|m[679]?|min|maj|dim7?|aug|[79]sus[24]?)\b',
                    r'\1\2',
                    raw,
                    flags=re.IGNORECASE,
                )
                # Split glued chords where a closing paren runs directly into the next chord root (e.g. Bb(sus4)Bb)
                raw = re.sub(r'(\))([A-G])', r'\1 \2', raw)
                raw_stripped = raw.strip()
                if not raw_stripped:
                    continue
                bx1, bx2 = int(bx1_f), int(bx2_f)
                span_w = max(8.0, bx2_f - bx1_f)
                raw_len = max(1, len(raw_stripped))
                token_matches = list(re.finditer(r'\S+', raw_stripped))

                for tm in token_matches:
                    cleaned = tm.group(0).strip()
                    if not cleaned or len(cleaned) > 12:
                        continue
                    # Ignore stray lowercase single letters (e.g. 'Cnorus a') and section markers
                    if cleaned in ('a', 'b', 'c', 'd', 'e', 'f', 'g'):
                        continue
                    if re.match(r'^(intro|verse|c[hn0o]+r?us|chorus|coda|outro|bridge|pre|vcis)', cleaned.lower()):
                        continue

                    cx = bx1_f + ((tm.start() + tm.end()) / (2.0 * raw_len)) * span_w
                    m = parse_chord_match(cleaned)
                    repaired = None
                    if not m:
                        # Deterministic OCR repairs (A6sus4 -> Absus4, su54 -> sus4, ...). Still surfaced for review if low confidence.
                        reps = repair_chord_ocr(cleaned)
                        if reps:
                            repaired = parse_chord_match(reps[0])
                    if repaired is not None and score >= 0.72:
                        chords.append((float(cx), repaired))
                    elif m and score >= 0.72:
                        chords.append((float(cx), m))
                    elif (m and score < 0.72) or (not m and (repaired is not None or looks_like_chord_token(cleaned))):
                        cands = suggest_chord_candidates(cleaned, m)
                        if cands:
                            snip_url = crop_to_data_url(
                                img,
                                bx1 - 95,
                                band_y1,
                                bx2 + 125,
                                min(h, y2 + int(0.45 * sh)),
                            )
                            suspects.append({
                                'cx': float(cx),
                                'ocrText': cleaned,
                                'confidence': round(float(score), 2),
                                'candidates': cands,
                                'imageDataUrl': snip_url,
                            })

        chords.sort(key=lambda c: c[0])
        suspects.sort(key=lambda s: s['cx'])
        nav_marks.sort(key=lambda n: n[1])
        staff_chords.append(chords)
        staff_suspects.append(suspects)
        staff_nav_marks.append(nav_marks)
        next_y1 = staffs[idx + 1][1] if idx + 1 < len(staffs) else None
        if text_lyrics is not None:
            staff_lyrics.append(list(text_lyrics[idx]) if idx < len(text_lyrics) else [])
        else:
            staff_lyrics.append(
                extract_staff_lyrics(ocr, img, x1, y1, x2, y2, next_y1, page_cjk_items, nav_marks_out=nav_marks)
            )
            nav_marks.sort(key=lambda n: n[1])

    return tempo, staff_chords, staff_suspects, staff_lyrics, staff_nav_marks


def assign_chord_beats(items: list[tuple[float, object]], mx1: int, mx2: int, beats: int) -> list[tuple[float, float, object]]:
    """Map 1..4+ chords inside one measure to monotonic non-colliding beat offsets."""
    if not items:
        return []
    ordered = sorted(items, key=lambda it: it[0])
    n = len(ordered)
    width = max(1.0, float(mx2 - mx1))
    assigned: list[tuple[float, float, object]] = []
    prev_beat = -1.0

    for idx, (cx, payload) in enumerate(ordered):
        frac = max(0.0, min(0.96, (cx - mx1) / width))
        if n == 1:
            beat_pos = 0.0 if frac < 0.28 else float(round(frac * beats))
        else:
            if idx == 0 and frac < 0.22:
                beat_pos = 0.0
            else:
                beat_pos = float(round(frac * beats))
                if beat_pos <= prev_beat:
                    rem_after = n - 1 - idx
                    step = 1.0 if (prev_beat + 1.0 + 0.5 * rem_after <= beats - 0.5) else 0.5
                    beat_pos = prev_beat + step
        beat_pos = min(max(0.0, float(beats) - 0.5), beat_pos)
        if beat_pos <= prev_beat:
            beat_pos = min(float(beats) - 0.25, prev_beat + 0.5)
        prev_beat = beat_pos
        assigned.append((beat_pos, cx, payload))
    return assigned


def compute_measure_edges(
    gray: np.ndarray,
    box,
    sys_measures,
    homr_barlines: list[float] | None = None,
) -> list[int]:
    x1, _, x2, _ = box
    n_m = len(sys_measures)
    start_x = x1 + int(0.06 * (x2 - x1))
    weights = []
    for m_el in sys_measures:
        dur_sum = sum(
            float(n.findtext('duration') or '0')
            for n in m_el.findall('note')
            if n.find('chord') is None
        )
        weights.append(max(0.25, dur_sum))
    avg_w = sum(weights) / max(1, len(weights))
    # When first measure in system is a normal/full bar (not a tiny pickup), reject repeat-start/clef lines near x1
    min_first_bar_x = (start_x + max(150, int(0.09 * (x2 - x1)))) if (n_m > 1 and weights[0] >= 0.65 * avg_w) else None

    # Prefer homr's exact SegNet barline X-coordinates mapped to original 300-DPI space
    if homr_barlines:
        cand = sorted(float(bx) for bx in homr_barlines if bx > start_x + 25)
        if min_first_bar_x is not None:
            cand = [bx for bx in cand if bx >= min_first_bar_x or bx >= x2 - int(0.04 * (x2 - x1))]
        if len(cand) == n_m:
            return [start_x] + [int(round(bx)) for bx in cand]
        if len(cand) == n_m - 1 and (not cand or cand[-1] < x2 - int(0.05 * (x2 - x1))):
            return [start_x] + [int(round(bx)) for bx in cand] + [x2]

    bars = detect_barlines(gray, box, expected_count=n_m, min_first_bar_x=min_first_bar_x)
    if len(bars) == n_m:
        return [start_x] + bars

    total_w = sum(weights) or 1.0
    edges = [start_x]
    acc_w = 0.0
    for w_val in weights:
        acc_w += w_val
        edges.append(int(start_x + (x2 - start_x) * (acc_w / total_w)))
    return edges


def inject_lyrics_for_measure(
    m_el: ET.Element,
    chars: list[str] | list[tuple[float, str]],
    mx1: int | None = None,
    mx2: int | None = None,
) -> int:
    if not chars:
        return 0
    items: list[tuple[float | None, str]] = [
        (float(it[0]), it[1]) if isinstance(it, tuple) else (None, it)
        for it in chars
    ]

    melody_notes: list[tuple[ET.Element, float, bool]] = []
    cur_dur = 0.0
    in_local_slur = False
    for n in m_el.findall('note'):
        if n.find('chord') is not None:
            continue
        dur = float(n.findtext('duration') or '0')
        note_start = cur_dur
        cur_dur += dur
        if n.find('rest') is not None:
            in_local_slur = False
            continue
        slur_types = [s.get('type') for s in n.findall('notations/slur')]
        # continuation = note ENTERED while a slur is open (G~E: E is a melisma note, even if it also starts a new slur)
        is_slur_stop = in_local_slur
        depth_change = slur_types.count('start') - slur_types.count('stop')
        if depth_change > 0:
            in_local_slur = True
        elif depth_change < 0 or (slur_types.count('stop') and not slur_types.count('start')):
            in_local_slur = False
        tie_types = {t.get('type') for t in n.findall('tie')}
        if 'stop' in tie_types:
            continue
        if n.find('lyric') is not None:
            continue
        melody_notes.append((n, note_start, is_slur_stop))

    # Syllables belong on slur STARTS; slur continuations only get one when syllables outnumber the other notes
    head_notes = [mn for mn in melody_notes if not mn[2]]
    if head_notes and len(head_notes) >= len(items):
        melody_notes = head_notes
    n_cnt = len(melody_notes)
    k_cnt = len(items)
    if n_cnt == 0 or k_cnt == 0:
        return 0

    total_dur = max(1.0, cur_dur)
    has_x = mx1 is not None and mx2 is not None and mx2 > mx1 and all(x is not None for x, _ in items)

    if k_cnt < n_cnt and has_x:
        span_w = float(mx2 - mx1)
        char_fracs = [max(0.0, min(0.98, (x - mx1) / span_w)) for x, _ in items]
        note_fracs = [start / total_dur for _, start, _ in melody_notes]
        slur_pens = [0.012 if is_slur else 0.0 for _, _, is_slur in melody_notes]

        # Monotonic DP alignment matching syllable x-position to note beat fraction
        inf = 1e9
        dp = [[inf] * n_cnt for _ in range(k_cnt)]
        prev = [[-1] * n_cnt for _ in range(k_cnt)]
        for i in range(n_cnt - k_cnt + 1):
            dp[0][i] = (note_fracs[i] - char_fracs[0]) ** 2 + slur_pens[i]

        for j in range(1, k_cnt):
            best_prev_val = inf
            best_prev_idx = -1
            for i in range(j, n_cnt - (k_cnt - 1 - j)):
                if dp[j - 1][i - 1] < best_prev_val:
                    best_prev_val = dp[j - 1][i - 1]
                    best_prev_idx = i - 1
                cost = (note_fracs[i] - char_fracs[j]) ** 2 + slur_pens[i]
                dp[j][i] = best_prev_val + cost
                prev[j][i] = best_prev_idx

        last_i = min(range(k_cnt - 1, n_cnt), key=lambda idx: dp[k_cnt - 1][idx])
        chosen = [0] * k_cnt
        cur_i = last_i
        for j in range(k_cnt - 1, -1, -1):
            chosen[j] = cur_i
            cur_i = prev[j][cur_i]

        for j, i in enumerate(chosen):
            n_el = melody_notes[i][0]
            add_lyric_element(n_el, items[j][1])
        return k_cnt

    count = 0
    for (n_el, _, _), (_, ch) in zip(melody_notes, items):
        add_lyric_element(n_el, ch)
        count += 1
    return count


def cluster_page_staffs(staff_entries: list[tuple], sys_count: int, staves_per_sys: int) -> list[list[tuple]]:
    """Split a page's sorted staff detections into `sys_count` vertical system groups."""
    if sys_count <= 0 or not staff_entries:
        return []
    if len(staff_entries) == sys_count * staves_per_sys:
        return [staff_entries[i * staves_per_sys : (i + 1) * staves_per_sys] for i in range(sys_count)]
    if sys_count == 1:
        return [list(staff_entries)]
    if len(staff_entries) <= sys_count:
        return [staff_entries[i : i + 1] for i in range(min(sys_count, len(staff_entries)))]

    gaps = [
        (staff_entries[i + 1][1][1] - staff_entries[i][1][3], i + 1)
        for i in range(len(staff_entries) - 1)
    ]
    split_indices = sorted(idx for _, idx in sorted(gaps, key=lambda g: g[0], reverse=True)[: sys_count - 1])
    groups = []
    prev = 0
    for s_idx in split_indices:
        groups.append(staff_entries[prev:s_idx])
        prev = s_idx
    groups.append(staff_entries[prev:])
    return groups


def has_open_tie_arc(gray: np.ndarray, staff_box: tuple[int, int, int, int], side: str = 'right') -> bool:
    """Detect an open tie/slur arc near the right or left edge of a staff (for cross-page ties)."""
    h, w = gray.shape[:2]
    x1, y1, x2, y2 = staff_box
    sh = max(24, y2 - y1)
    ry1 = max(0, int(y1 - 0.35 * sh))
    ry2 = min(h, int(y2 + 0.35 * sh))
    if side == 'right':
        rx1 = max(0, x2 - max(70, int(0.055 * (x2 - x1))))
        rx2 = min(w, x2 - 2)
    else:
        rx1 = max(0, x1 + max(25, int(0.025 * (x2 - x1))))
        rx2 = min(w, x1 + max(130, int(0.10 * (x2 - x1))))
    if rx2 <= rx1 + 10 or ry2 <= ry1 + 10:
        return False

    roi = gray[ry1:ry2, rx1:rx2]
    _, inv = cv2.threshold(roi, 180, 255, cv2.THRESH_BINARY_INV)
    horiz = cv2.morphologyEx(inv, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (42, 1)))
    vert = cv2.morphologyEx(inv, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(16, int(0.45 * sh)))))
    cleaned = cv2.subtract(inv, cv2.bitwise_or(horiz, vert))

    num, _labels, stats, _ = cv2.connectedComponentsWithStats(cleaned)
    for k in range(1, num):
        cw = int(stats[k, cv2.CC_STAT_WIDTH])
        ch = int(stats[k, cv2.CC_STAT_HEIGHT])
        area = int(stats[k, cv2.CC_STAT_AREA])
        if 8 <= cw <= 80 and 2 <= ch <= max(18, int(0.38 * sh)) and area >= 10 and cw >= 1.4 * ch:
            return True
    return False


def _note_pitch_key(n_el: ET.Element) -> tuple[str, str, str] | None:
    p = n_el.find('pitch')
    if p is None:
        return None
    step = (p.findtext('step') or '').strip()
    alter = (p.findtext('alter') or '0').strip()
    octave = (p.findtext('octave') or '').strip()
    return (step, alter, octave) if step and octave else None


def repair_cross_page_ties(
    parts: list[ET.Element],
    vocal_part_indices: list[int],
    page_starts: set[int],
    page_infos: list,
) -> int:
    """Restore ties broken across page turns when pitch matches and an edge tie arc is visible."""
    if not page_starts or not page_infos:
        return 0
    sorted_starts = sorted(page_starts)
    fixed = 0
    for p_idx in vocal_part_indices:
        p_measures = parts[p_idx].findall('measure')
        for page_i, b_idx in enumerate(sorted_starts):
            if b_idx <= 0 or b_idx >= len(p_measures) or page_i + 1 >= len(page_infos):
                continue
            m_prev, m_next = p_measures[b_idx - 1], p_measures[b_idx]
            prev_pitched = [n for n in m_prev.findall('note') if n.find('pitch') is not None and n.find('chord') is None]
            next_pitched = [n for n in m_next.findall('note') if n.find('pitch') is not None and n.find('chord') is None]
            if not prev_pitched or not next_pitched:
                continue
            n_prev, n_next = prev_pitched[-1], next_pitched[0]
            if _note_pitch_key(n_prev) != _note_pitch_key(n_next):
                continue
            if n_prev.find('tie[@type="start"]') is not None or n_next.find('tie[@type="stop"]') is not None:
                continue

            gray_p, staffs_p = page_infos[page_i][1], page_infos[page_i][2]
            gray_n, staffs_n = page_infos[page_i + 1][1], page_infos[page_i + 1][2]
            has_arc = (
                (staffs_p and has_open_tie_arc(gray_p, staffs_p[-1], 'right'))
                or (staffs_n and has_open_tie_arc(gray_n, staffs_n[0], 'left'))
            )
            if not has_arc:
                continue

            n_prev.append(ET.Element('tie', {'type': 'start'}))
            nots_p = n_prev.find('notations') or ET.SubElement(n_prev, 'notations')
            nots_p.append(ET.Element('tied', {'type': 'start'}))
            n_next.append(ET.Element('tie', {'type': 'stop'}))
            nots_n = n_next.find('notations') or ET.SubElement(n_next, 'notations')
            nots_n.append(ET.Element('tied', {'type': 'stop'}))
            fixed += 1
    return fixed


def inject_enhancements(xml_path: Path, page_infos, page_measure_counts, out_path: Path):
    tree = ET.parse(xml_path)
    root = tree.getroot()
    parts = root.findall('.//part')
    if not parts:
        tree.write(out_path, encoding='utf-8', xml_declaration=True)
        return None, []

    part = parts[0]
    measures = part.findall('measure')
    page_starts = set()
    if len(page_measure_counts) > 1 and sum(page_measure_counts) == len(measures):
        acc = 0
        for cnt in page_measure_counts[:-1]:
            acc += cnt
            page_starts.add(acc)

    systems = []
    current_sys = []
    for idx, m in enumerate(measures):
        p = m.find('print')
        is_break = idx in page_starts or (
            p is not None and (p.get('new-system') == 'yes' or p.get('new-page') == 'yes')
        )
        if is_break and current_sys:
            systems.append(current_sys)
            current_sys = [m]
        else:
            current_sys.append(m)
    if current_sys:
        systems.append(current_sys)

    all_staff_data = []
    detected_tempo = None
    for info in page_infos:
        tempo, gray, staffs, chords_list, suspects_list, lyrics_list, nav_list = info[:7]
        barlines_list = info[7] if len(info) > 7 and info[7] is not None else [None] * len(staffs)
        if detected_tempo is None and tempo is not None:
            detected_tempo = tempo
        for box, chords, suspects, lyrics, nav_marks, h_bls in zip(
            staffs, chords_list, suspects_list, lyrics_list, nav_list, barlines_list
        ):
            all_staff_data.append((gray, box, chords, suspects, lyrics, nav_marks, h_bls))

    if detected_tempo and measures:
        sound = ET.Element('sound', tempo=str(detected_tempo))
        measures[0].insert(0, sound)

    # Inject lyrics per page & vertical system cluster (handles partial intro systems cleanly)
    stave_counts = [
        max(1, int(float(p.findtext('.//attributes/staves') or '1')))
        for p in parts
    ]
    staves_per_sys = sum(stave_counts)
    vocal_part_indices = []
    for p_idx, p_el in enumerate(parts):
        p_id = p_el.get('id', '')
        p_name = (root.findtext(f'.//score-part[@id="{p_id}"]/part-name') or '').lower()
        is_piano = stave_counts[p_idx] >= 2 or bool(re.search(r'(piano|pno|伴奏|鋼琴)', p_name))
        if not is_piano:
            vocal_part_indices.append(p_idx)

    cross_ties_fixed = repair_cross_page_ties(parts, vocal_part_indices or [0], page_starts, page_infos)
    if cross_ties_fixed > 0:
        print(f'[OMR] 已自動修復 {cross_ties_fixed} 處跨頁連結線 (tie)')

    # Split global systems per page using measure boundaries from page_measure_counts
    page_system_groups = []
    if len(page_measure_counts) == len(page_infos) and sum(page_measure_counts) == len(measures):
        acc = 0
        page_ranges = []
        for cnt in page_measure_counts:
            page_ranges.append((acc, acc + cnt))
            acc += cnt
        sys_idx_cursor = 0
        m_global_cursor = 0
        for p_start, p_end in page_ranges:
            p_sys_list = []
            while sys_idx_cursor < len(systems) and m_global_cursor < p_end:
                sys_m = systems[sys_idx_cursor]
                p_sys_list.append((m_global_cursor, sys_m))
                m_global_cursor += len(sys_m)
                sys_idx_cursor += 1
            page_system_groups.append(p_sys_list)
    elif page_infos:
        # Fallback: single group if page counts didn't match cleanly
        m_cur = 0
        single_group = []
        for sys_m in systems:
            single_group.append((m_cur, sys_m))
            m_cur += len(sys_m)
        page_system_groups = [single_group]

    total_ocr_chars = 0
    total_injected_lyrics = 0
    for p_num, p_sys_list in enumerate(page_system_groups):
        if p_num >= len(page_infos):
            break
        info = page_infos[p_num]
        _, gray, staffs, chords_list, suspects_list, lyrics_list, _nav_list = info[:7]
        barlines_list = info[7] if len(info) > 7 and info[7] is not None else [None] * len(staffs)
        page_entries = [
            (gray, box, ch, su, ly, h_bls)
            for box, ch, su, ly, h_bls in zip(staffs, chords_list, suspects_list, lyrics_list, barlines_list)
        ]
        total_ocr_chars += sum(len(entry[4]) for entry in page_entries)
        sys_staff_groups = cluster_page_staffs(page_entries, len(p_sys_list), staves_per_sys)
        for (m_start_idx, sys_measures), sys_staffs in zip(p_sys_list, sys_staff_groups):
            if not sys_staffs or not sys_measures:
                continue
            # If this system has fewer staves than all parts (e.g. piano intro), map only if vocal count fits
            if len(sys_staffs) < len(vocal_part_indices) or len(sys_staffs) == 2 and len(parts) > 2:
                continue
            staff_offset = 0
            for p_idx in range(len(parts)):
                if staff_offset >= len(sys_staffs):
                    break
                if p_idx in vocal_part_indices:
                    gray_s, box_s, _, _, lyrics_s, h_bls_s = sys_staffs[staff_offset]
                    p_measures = parts[p_idx].findall('measure')
                    sys_p_measures = p_measures[m_start_idx : m_start_idx + len(sys_measures)]
                    if lyrics_s and sys_p_measures:
                        edges = compute_measure_edges(gray_s, box_s, sys_p_measures, homr_barlines=h_bls_s)
                        remaining_lyr = list(lyrics_s)
                        fifths_attr = parts[p_idx].findtext('.//attributes/key/fifths')
                        abs_fifths = abs(int(float(fifths_attr))) if fifths_attr else 0
                        bx1, _, bx2, _ = box_s
                        prev_m_ctx = None
                        for m_idx, pm_el in enumerate(sys_p_measures):
                            mx1, mx2 = edges[m_idx], edges[m_idx + 1]
                            left_tol = 35 if m_idx == 0 else 16
                            right_lim = (mx2 + 45) if m_idx == len(sys_p_measures) - 1 else (mx2 - 8)
                            m_items = [item for item in remaining_lyr if (mx1 - left_tol) <= item[0] < right_lim]
                            align_mx1 = mx1
                            if m_idx == 0:
                                has_time = pm_el.find('attributes/time') is not None
                                clef_x = bx1 + int((0.065 + 0.014 * abs_fifths + (0.035 if has_time else 0.0)) * (bx2 - bx1))
                                if clef_x < mx2 - 40:
                                    align_mx1 = max(mx1, clef_x)
                            used = inject_lyrics_for_measure(pm_el, m_items, mx1=align_mx1, mx2=mx2)
                            total_injected_lyrics += used
                            # Keep unconsumed overflow syllables near the right side of the bar for the next measure (e.g. slight barline drift)
                            keep_split = mx1 + 0.45 * (mx2 - mx1)
                            consumed_set = {id(it) for it in m_items[:used]}
                            dropped_items = [it for it in m_items[used:] if it[0] < keep_split]
                            # If previous measure left trailing empty note(s) and this measure overflowed, pull back 1 syllable
                            if prev_m_ctx is not None and dropped_items and used > 0:
                                prev_el, prev_items, prev_used, prev_ax1, prev_mx2 = prev_m_ctx
                                prev_pitched = [
                                    n for n in prev_el.findall('note')
                                    if n.find('pitch') is not None and n.find('chord') is None and n.find('tie[@type="stop"]') is None
                                ]
                                if prev_pitched and prev_pitched[-1].find('lyric') is None and m_items:
                                    pulled = m_items[0]
                                    for pn in prev_el.findall('note'):
                                        for lyr in list(pn.findall('lyric')):
                                            pn.remove(lyr)
                                    new_prev_items = prev_items[:prev_used] + [pulled]
                                    new_prev_used = inject_lyrics_for_measure(prev_el, new_prev_items, mx1=prev_ax1, mx2=prev_mx2)
                                    total_injected_lyrics += (new_prev_used - prev_used)
                                    for cn in pm_el.findall('note'):
                                        for lyr in list(cn.findall('lyric')):
                                            cn.remove(lyr)
                                    re_items = m_items[1:]
                                    re_used = inject_lyrics_for_measure(pm_el, re_items, mx1=align_mx1, mx2=mx2)
                                    total_injected_lyrics += (re_used - used)
                                    consumed_set = {id(it) for it in m_items[: 1 + re_used]}
                                    dropped_items = [it for it in re_items[re_used:] if it[0] < keep_split]
                                    used = 1 + re_used
                            overflow_left_set = {id(it) for it in dropped_items}
                            remaining_lyr = [
                                item
                                for item in remaining_lyr
                                if (id(item) not in consumed_set)
                                and (id(item) not in overflow_left_set)
                            ]
                            prev_m_ctx = (pm_el, m_items, used, align_mx1, mx2)
                staff_offset += stave_counts[p_idx]

    print(f'[OMR] 歌詞偵測：{total_ocr_chars} 字，寫入譜面：{total_injected_lyrics} 個音符')
    lyric_warnings = audit_and_repair_lyrics(parts, vocal_part_indices)
    for w in lyric_warnings:
        print(f'[OMR][歌詞檢查] {w}')

    clarifications = []
    empty_chord_measures = []
    chorded_measures = 0
    learned_rules = load_ocr_rules()
    auto_rule_applied = 0
    if len(parts) == 1:
        has_any_dalsegno = any(
            nm[0] == 'dalsegno'
            for _g, _b, _c, _s, _l, nms, _hb in all_staff_data
            for nm in nms
        )
        divisions = 4
        beats = 4
        sys_cursor = 0
        global_m_idx = 0
        for sys_measures in systems:
            if sys_cursor >= len(all_staff_data):
                break
            gray, box, chords, suspects, _, nav_marks, h_bls = all_staff_data[sys_cursor]
            sys_cursor += 1
            edges = compute_measure_edges(gray, box, sys_measures, homr_barlines=h_bls)

            for m_idx, m_el in enumerate(sys_measures):
                div_el = m_el.find('attributes/divisions')
                if div_el is not None and div_el.text:
                    divisions = max(1, int(float(div_el.text)))
                beats_el = m_el.find('attributes/time/beats')
                if beats_el is not None and beats_el.text:
                    beats = max(1, int(beats_el.text))

                mx1, mx2 = edges[m_idx], edges[m_idx + 1]
                left_tol = 45 if m_idx == 0 else 22
                m_nav = [n for n in nav_marks if (mx1 - left_tol) <= n[1] <= (mx2 + 12)]
                nav_marks = [n for n in nav_marks if n not in m_nav]
                for nav_kind, _nx, nav_val in m_nav:
                    # D.S./D.C. printed right under a barline between ending k (e.g. 2.) and ending k+1 (e.g. 3.)
                    # can have its center slightly past the barline; attach it to ending k when ending k lacks a jump.
                    target_m_el = m_el
                    if (
                        nav_kind in ('dacapo', 'dalsegno')
                        and m_idx > 0
                        and _nx < mx1 + 0.70 * (mx2 - mx1)
                    ):
                        prev_m = sys_measures[m_idx - 1]
                        if (
                            prev_m.find('barline/ending[@type="stop"]') is not None
                            and prev_m.find('barline/repeat[@direction="backward"]') is None
                            and prev_m.find('sound[@dalsegno]') is None
                            and prev_m.find('sound[@dacapo]') is None
                        ):
                            target_m_el = prev_m
                    if nav_kind == 'ending':
                        def _ensure_bl(loc: str) -> ET.Element:
                            for bl in m_el.findall('barline'):
                                if bl.get('location', 'right') == loc:
                                    return bl
                            bl = ET.Element('barline', {'location': loc})
                            if loc == 'left':
                                m_el.insert(0, bl)
                            else:
                                m_el.append(bl)
                            return bl
                        bl_l = _ensure_bl('left')
                        if bl_l.find('ending') is None:
                            bl_l.append(ET.Element('ending', {'number': nav_val, 'type': 'start'}))
                        bl_r = _ensure_bl('right')
                        if bl_r.find('ending') is None:
                            bl_r.append(ET.Element('ending', {'number': nav_val, 'type': 'stop'}))
                    elif nav_kind == 'dacapo' and target_m_el.find('sound[@dacapo]') is None:
                        target_m_el.append(ET.Element('sound', {'dacapo': 'yes'}))
                    elif nav_kind == 'dalsegno' and target_m_el.find('sound[@dalsegno]') is None:
                        target_m_el.append(ET.Element('sound', {'dalsegno': 'segno'}))
                    elif nav_kind == 'segno' and has_any_dalsegno and m_el.find('sound[@segno]') is None:
                        m_el.append(ET.Element('sound', {'segno': 'segno'}))
                    elif nav_kind == 'tocoda' and m_el.find('sound[@tocoda]') is None:
                        m_el.append(ET.Element('sound', {'tocoda': 'coda'}))
                    elif nav_kind == 'fine' and m_el.find('sound[@fine]') is None:
                        m_el.append(ET.Element('sound', {'fine': 'yes'}))
                m_chords = [
                    (cx, match)
                    for (cx, match) in chords
                    if (mx1 - left_tol) <= cx < (mx2 - 6)
                ]
                chords = [c for c in chords if c not in m_chords]

                m_suspects = [
                    s for s in suspects if (mx1 - left_tol) <= s['cx'] < (mx2 - 6)
                ]
                suspects = [s for s in suspects if s not in m_suspects]

                insert_pos = 0
                for child in m_el:
                    if child.tag in ('print', 'attributes', 'sound'):
                        insert_pos += 1
                    else:
                        break

                # Assign non-colliding beat offsets jointly across confirmed + suspected chords in this measure
                combined_tokens = [(cx, ('chord', match)) for cx, match in m_chords] + [
                    (s['cx'], ('suspect', s)) for s in m_suspects
                ]
                for beat_pos, _cx, (kind_tag, payload) in assign_chord_beats(combined_tokens, mx1, mx2, beats):
                    if kind_tag == 'chord':
                        offset_divs = int(round(beat_pos * divisions))
                        harm_el = build_harmony_element(payload, offset_divs)
                        m_el.insert(insert_pos, harm_el)
                        insert_pos += 1
                    else:
                        s = payload
                        sim_key = ocr_similarity_key(s['ocrText'])
                        learned_chord = learned_rules.get(sim_key) if sim_key else None
                        learned_match = parse_chord_match(learned_chord) if learned_chord else None
                        if learned_match:
                            offset_divs = int(round(beat_pos * divisions))
                            harm_el = build_harmony_element(learned_match, offset_divs)
                            m_el.insert(insert_pos, harm_el)
                            insert_pos += 1
                            auto_rule_applied += 1
                            m_chords.append(learned_match)
                        else:
                            clarifications.append({
                                'id': f'clarify-{len(clarifications) + 1}',
                                'kind': 'chord',
                                'measureIndex': global_m_idx,
                                'measureNumber': m_el.get('number') or str(global_m_idx + 1),
                                'beatOffset': beat_pos,
                                'ocrText': s['ocrText'],
                                'similarityKey': sim_key,
                                'confidence': s['confidence'],
                                'candidates': s['candidates'],
                                'imageDataUrl': s['imageDataUrl'],
                            })

                if m_chords:
                    chorded_measures += 1
                elif (
                    not m_suspects
                    and m_el.get('implicit') != 'yes'
                    and m_el.get('number') != '0'
                    and (global_m_idx > 0 or len(m_el.findall('note')) >= 2)
                ):
                    empty_chord_measures.append((global_m_idx, m_el, gray, box, mx1, mx2))

                global_m_idx += 1

        if chorded_measures >= max(3, int(len(measures) * 0.45)) and empty_chord_measures:
            for m_idx, m_el, gray_img, (bx1, by1, bx2, by2), mx1, mx2 in empty_chord_measures[:8]:
                sh = max(40, by2 - by1)
                snip = crop_to_data_url(
                    gray_img,
                    mx1 - 25,
                    max(0, int(by1 - 1.3 * sh)),
                    mx2 + 25,
                    min(gray_img.shape[0], int(by2 + 0.35 * sh)),
                )
                clarifications.append({
                    'id': f'clarify-{len(clarifications) + 1}',
                    'kind': 'chord',
                    'measureIndex': m_idx,
                    'measureNumber': m_el.get('number') or str(m_idx + 1),
                    'beatOffset': 0,
                    'ocrText': '',
                    'similarityKey': '',
                    'confidence': 0.0,
                    'candidates': ['C', 'Dm', 'Em', 'F', 'G', 'Am'],
                    'imageDataUrl': snip,
                })

    if auto_rule_applied > 0:
        print(f'[OMR] 已依歷史記憶規則自動套用 {auto_rule_applied} 處相似和弦')
    tree.write(out_path, encoding='utf-8', xml_declaration=True)
    return detected_tempo, clarifications


def measure_span_divs(m_el: ET.Element, divisions: int) -> int:
    """Length (in divisions) of the longest voice/staff stream of a measure (handles backup/forward)."""
    cur = mx = 0
    for e in m_el:
        if e.tag == 'note':
            if e.find('chord') is None:
                cur += int(float(e.findtext('duration') or '0'))
        elif e.tag == 'backup':
            cur -= int(float(e.findtext('duration') or '0'))
        elif e.tag == 'forward':
            cur += int(float(e.findtext('duration') or '0'))
        mx = max(mx, cur)
    return mx


def renumber_pickup(parts: list[ET.Element]) -> bool:
    """Engraved scores do not count an incomplete first bar (anacrusis): the first FULL bar is 1.
    Mark such a first measure as number 0 / implicit and renumber the rest, so the app's M-numbers
    match the printed bar numbers. Returns True when a pickup was found."""
    if not parts:
        return False
    first = parts[0].find('measure')
    if first is None:
        return False
    ratios = []
    for p in parts:
        m0 = p.find('measure')
        if m0 is None:
            continue
        div = int(float(m0.findtext('attributes/divisions') or '1'))
        beats = int(float(parts[0].find('measure').findtext('attributes/time/beats') or '4'))
        beat_type = int(float(parts[0].find('measure').findtext('attributes/time/beat-type') or '4'))
        full = div * beats * 4 / beat_type
        ratios.append(measure_span_divs(m0, div) / full)
    span = max(ratios) if ratios else 1.0
    full = 1
    if span >= 0.9 or span <= 0:
        return False
    for p in parts:
        for i, m in enumerate(p.findall('measure')):
            m.set('number', str(i))
            if i == 0:
                m.set('implicit', 'yes')
    print(f'[OMR] 偵測到弱起小節（{span:.2f} 小節長）→ 標為 M0，其後小節號與印刷譜一致')
    return True


def check_system_labels(parts: list[ET.Element], printed_labels: list[tuple[int, list[int]]]) -> list[str]:
    """Compare the bar numbers printed above each system with the number of the first measure that
    the OMR placed at the start of the corresponding system."""
    warns: list[str] = []
    if not parts or not printed_labels:
        return warns
    starts = []
    for m in parts[0].findall('measure'):
        pr = m.find('print')
        if pr is not None and (pr.get('new-system') == 'yes' or pr.get('new-page') == 'yes'):
            try:
                starts.append(int(m.get('number')))
            except (TypeError, ValueError):
                pass
    start_set = set(starts)
    for page_no, labels in printed_labels:
        for lab in labels:
            if lab not in start_set:
                near = min(starts, key=lambda s: abs(s - lab)) if starts else None
                warns.append(f'第 {page_no} 頁系統起首印刷小節號 {lab}，但辨識結果的系統起點為 {sorted(start_set)}（最接近 {near}）→ 小節數可能多/少辨識')
    return warns


def audit_lyrics_against_text_layer(out_xml_path: Path, page_words, page_infos=None) -> list[str]:
    """Every lyric syllable printed in the PDF text layer must appear (in order) on exactly one note of
    the matching vocal part. Reports missing / extra syllables with the measure number."""
    import difflib

    warns: list[str] = []
    tree = ET.parse(out_xml_path)
    root = tree.getroot()
    parts = root.findall('.//part')
    vocal = []
    for p in parts:
        stv = int(float(p.findtext('.//attributes/staves') or '1'))
        pid = p.get('id', '')
        nm = (root.findtext(f'.//score-part[@id="{pid}"]/part-name') or '').lower()
        if stv < 2 and not re.search(r'(piano|pno|伴奏|鋼琴)', nm):
            vocal.append(p)
    exp = pdf_text.lyrics_by_part_label(page_words, lyric_tokens, len(vocal))
    for k, p in enumerate(vocal):
        got = []
        for m in p.findall('measure'):
            for n in m.findall('note'):
                t = n.findtext('lyric/text')
                if t:
                    got.append((m.get('number'), t))
        a = [t for _, t in got]
        sm = difflib.SequenceMatcher(None, a, exp[k], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == 'equal':
                continue
            where = got[i1][0] if i1 < len(got) else (got[-1][0] if got else '?')
            warns.append(
                f'聲部{k + 1} 約 M{where}: 譜上歌詞 {"".join(exp[k][j1:j2]) or "（無）"} / 寫入結果 {"".join(a[i1:i2]) or "（無）"}'
            )
    return warns


def run_omr_pipeline(
    input_paths: list[Path],
    out_xml_path: Path,
    homr_bin: Path | None = None,
    ocr: RapidOCR | None = None,
) -> dict:
    if homr_bin is None:
        venv_homr = Path(sys.executable).parent / 'homr'
        sibling_homr = Path(sys.executable).resolve().parent / 'homr'
        if venv_homr.exists():
            homr_bin = venv_homr
        elif sibling_homr.exists():
            homr_bin = sibling_homr
        else:
            homr_bin = Path(__file__).resolve().parent.parent / '.venv' / 'bin' / 'homr'
    if ocr is None:
        ocr = create_fast_ocr()

    # Prefer in-process homr execution to avoid per-page Python/ONNX reload overhead
    # and to propagate time signatures across page turns.
    homr_inproc = None
    try:
        import onnxruntime as ort
        from homr.bar_line_detection import BarLine
        from homr.main import (
            NoStaffDetectedError,
            ProcessingConfig,
            XmlGeneratorArguments,
            cuda_available,
            detect_staffs_in_image,
            download_weights,
            generate_xml,
            last_time_signatures,
            parse_staffs,
            repair_systems,
            rocm_available,
            save_staff_positions,
        )
        from homr.staff_parsing_tromr import Config as HomrTromrConfig

        ort.set_default_logger_severity(3)
        use_gpu = cuda_available() or rocm_available()
        download_weights(use_gpu, use_gpu, False)
        homr_cfg = ProcessingConfig(
            enable_debug=False,
            enable_cache=False,
            write_staff_positions=True,
            read_staff_positions=False,
            selected_staff=-1,
            transformer_use_gpu=use_gpu,
            segnet_use_gpu=use_gpu,
            coreml_encoder=False,
            title_detection=False,
        )
        homr_xml_args = XmlGeneratorArguments(False, None, None)

        def _homr_process_with_barlines(image_path: str, inherited_ts):
            multi_staffs, img_prep, debug, _title_fut, _n_st, to_input = detect_staffs_in_image(
                image_path, homr_cfg
            )
            try:
                multi_staffs = repair_systems(debug, multi_staffs)
                t_cfg = HomrTromrConfig()
                t_cfg.use_gpu_inference = homr_cfg.transformer_use_gpu
                t_cfg.use_coreml_encoder = homr_cfg.coreml_encoder
                result_staffs = parse_staffs(
                    debug,
                    multi_staffs,
                    img_prep,
                    selected_staff=homr_cfg.selected_staff,
                    config=t_cfg,
                    page_to_input_image=to_input,
                )
                xml_el = generate_xml(homr_xml_args, result_staffs, '', inherited_ts)
                xml_file = Path(image_path).with_suffix('.musicxml')
                ET.ElementTree(xml_el).write(str(xml_file), encoding='unicode', xml_declaration=True)
                save_staff_positions(multi_staffs, img_prep.shape, str(Path(image_path).with_suffix('.txt')))
                # Extract per-staff exact barline X-coordinates mapped back to 300-DPI input space
                staff_barlines: list[tuple[float, list[float]]] = []
                for ms in multi_staffs:
                    for st in ms.staffs:
                        raw_xs = sorted(
                            float(to_input(sym.center)[0])
                            for sym in st.symbols
                            if isinstance(sym, BarLine)
                        )
                        dedup_xs: list[float] = []
                        for bx in raw_xs:
                            if not dedup_xs or bx - dedup_xs[-1] > 35.0:
                                dedup_xs.append(bx)
                        mid_y = float(np.mean([to_input(pt.center)[1] for pt in [st.symbols[0]]])) if st.symbols else 0.0
                        staff_barlines.append((mid_y, dedup_xs))
                staff_barlines.sort(key=lambda item: item[0])
                return [bls for _, bls in staff_barlines]
            finally:
                debug.clean_debug_files_from_previous_runs()

        homr_inproc = (_homr_process_with_barlines, last_time_signatures, NoStaffDetectedError)
    except Exception:
        homr_inproc = None

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        raw_pages = []
        page_words: list = []  # per raw page: PDF text-layer words (None for non-PDF inputs)
        for idx, p in enumerate(input_paths, start=1):
            if p.suffix.lower() == '.pdf':
                prefix = tmp_dir / f'raw-{idx:02d}'
                subprocess.run(
                    ['pdftoppm', '-png', '-r', '300', str(p), str(prefix)],
                    check=True,
                )
                rendered = sorted(tmp_dir.glob(f'raw-{idx:02d}-*.png'))
                raw_pages.extend(rendered)
                words_by_page = pdf_text.read_pdf_words(p)
                if pdf_text.has_text_layer(words_by_page) and len(words_by_page) == len(rendered):
                    print(f'[OMR] {p.name}: 偵測到 PDF 文字層，歌詞/小節號直接讀取（不使用 OCR）')
                    page_words.extend(words_by_page)
                else:
                    page_words.extend([None] * len(rendered))
            else:
                raw_pages.append(p)
                page_words.append(None)

        if not raw_pages:
            raise RuntimeError('找不到可辨識的頁面影像')

        clean_pages = [tmp_dir / f'clean-{idx:02d}.png' for idx in range(1, len(raw_pages) + 1)]
        if len(raw_pages) > 1:
            with ThreadPoolExecutor(max_workers=min(8, len(raw_pages))) as pool:
                list(pool.map(clean_scan, raw_pages, clean_pages))
        else:
            clean_scan(raw_pages[0], clean_pages[0])

        page_infos = []
        page_xmls = []
        printed_labels: list[tuple[int, list[int]]] = []
        inherited_times = None
        found_tempo = None
        for idx, cp in enumerate(clean_pages):
            page_xml = cp.with_suffix('.musicxml')
            homr_page_barlines = None
            if homr_inproc is not None:
                proc_fn, last_ts_fn, no_staff_err = homr_inproc
                try:
                    homr_page_barlines = proc_fn(str(cp), inherited_times)
                except no_staff_err:
                    continue
                except Exception as exc:
                    print(f'[homr] 第 {idx + 1} 頁失敗: {exc}', file=sys.stderr)
                    continue
                if not page_xml.exists():
                    continue
                try:
                    inherited_times = last_ts_fn(ET.parse(page_xml).getroot())
                except Exception:
                    pass
            else:
                proc = subprocess.run(
                    [str(homr_bin), str(cp), '--write-staff-positions', '--no-title'],
                    capture_output=True,
                    text=True,
                )
                if proc.returncode != 0 or not page_xml.exists():
                    if proc.returncode != 0 and proc.stderr:
                        print(f'[homr] 第 {idx + 1} 頁失敗 (exit={proc.returncode}): {proc.stderr.strip()}', file=sys.stderr)
                    continue

            img_clean = cv2.imread(str(cp))
            gray_clean = cv2.cvtColor(img_clean, cv2.COLOR_BGR2GRAY)
            h, w = gray_clean.shape
            staffs = load_staffs(cp.with_suffix('.txt'), h, w)
            if not staffs:
                continue

            # Run RapidOCR on the un-despeckled original page image so thin CJK lyric strokes stay intact
            raw_img = cv2.imread(str(raw_pages[idx]))
            if raw_img is None or raw_img.shape[:2] != (h, w):
                raw_img = img_clean
                raw_gray = gray_clean
            else:
                raw_gray = cv2.cvtColor(raw_img, cv2.COLOR_BGR2GRAY)

            page_xmls.append(page_xml)
            try:
                page_parts_count = len(ET.parse(page_xml).getroot().findall('.//part'))
            except Exception:
                page_parts_count = 1
            words = page_words[idx] if idx < len(page_words) else None
            text_lyrics = (
                pdf_text.lyrics_per_staff(words, staffs, lyric_tokens) if words is not None else None
            )
            if words is not None:
                labels = pdf_text.system_number_labels(words, staffs)
                if labels:
                    printed_labels.append((len(page_xmls), labels))
            tempo, chords_list, suspects_list, lyrics_list, nav_list = extract_tempo_and_chords(
                ocr,
                raw_img,
                staffs,
                text_lyrics,
                extract_tempo=(found_tempo is None),
                extract_chords=(page_parts_count == 1),
            )
            if found_tempo is None and tempo is not None:
                found_tempo = tempo
            page_infos.append((tempo, raw_gray, staffs, chords_list, suspects_list, lyrics_list, nav_list, homr_page_barlines))

        if not page_xmls:
            raise RuntimeError('樂譜中未偵測到任何五線譜，請確認圖片清晰度或重新拍攝。')

        base_tree = ET.parse(page_xmls[0])
        base_root = base_tree.getroot()
        base_parts = base_root.findall('.//part')
        first_count = len(base_parts[0].findall('measure')) if base_parts else 0
        page_measure_counts = [first_count]
        next_num = first_count + 1

        for extra_xml in page_xmls[1:]:
            ex_tree = ET.parse(extra_xml)
            ex_parts = ex_tree.findall('.//part')
            if not ex_parts or len(ex_parts) != len(base_parts):
                continue
            ex_count = len(ex_parts[0].findall('measure'))
            page_measure_counts.append(ex_count)
            for p_idx, ex_part in enumerate(ex_parts):
                base_part = base_parts[p_idx]
                cur_num = next_num
                for m_idx, m_el in enumerate(ex_part.findall('measure')):
                    m_el.set('number', str(cur_num))
                    cur_num += 1
                    if m_idx == 0:
                        if m_el.find('print') is None:
                            m_el.insert(0, ET.Element('print', {'new-page': 'yes', 'new-system': 'yes'}))
                        else:
                            m_el.find('print').set('new-page', 'yes')
                    base_part.append(m_el)
            next_num += ex_count

        has_pickup = renumber_pickup(base_parts)
        merged_xml = tmp_dir / 'merged.musicxml'
        base_tree.write(merged_xml, encoding='utf-8', xml_declaration=True)
        detected_tempo, clarifications = inject_enhancements(
            merged_xml, page_infos, page_measure_counts, out_xml_path
        )
        for w in check_system_labels(base_parts, printed_labels):
            print(f'[OMR][小節號檢查] {w}')
        if any(w is not None for w in page_words):
            for w in audit_lyrics_against_text_layer(out_xml_path, page_words, page_infos):
                print(f'[OMR][歌詞檢查] {w}')
        title = base_root.findtext('.//work/work-title') or input_paths[0].stem
        return {
            'musicxml': out_xml_path.read_text(encoding='utf-8'),
            'title': title,
            'tempo': detected_tempo,
            'pages_processed': len(page_xmls),
            'clarifications': clarifications,
        }


def main():
    ap = argparse.ArgumentParser(description='Run denoised homr + chord/tempo OCR pipeline')
    ap.add_argument('input', nargs='+', help='Path(s) to PDF or image')
    ap.add_argument('-o', '--output', required=True, help='Output .musicxml path')
    args = ap.parse_args()

    in_paths = [Path(p).resolve() for p in args.input]
    out_path = Path(args.output).resolve()
    result = run_omr_pipeline(in_paths, out_path)
    print(f"Tuned MusicXML saved to: {out_path}")
    print(f"Pages: {result['pages_processed']}, Tempo: {result['tempo']}, Clarifications: {len(result['clarifications'])}")
    for c in result['clarifications']:
        print(f"  - {c['id']} M{c['measureNumber']}@{c['beatOffset']}: ocr={c['ocrText']!r} ({c['confidence']}) -> {c['candidates']}")


if __name__ == '__main__':
    main()
