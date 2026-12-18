import re
import unicodedata
from math import isfinite

from .schemas import Intent, Result, Scene, SeriesID

DIGITS = dict(zip("零一二三四五六七八九", "0123456789")) | {"〇": "0", "兩": "2"}
TOKEN = (
    r"(?:[負负+-]\s*)?(?:[0-9]+(?:[.點点][0-9]+)?|\.[0-9]+|"
    r"[零〇一二兩三四五六七八九十百千]+(?:[點点][零〇一二兩三四五六七八九]+)?)"
)
X = r"(?:(?<![a-z0-9])x(?![a-z])(?:\s*[座坐]標)?|橫[座坐]標)"
Y = r"(?:(?<![a-z0-9])y(?![a-z])(?:\s*[座坐]標)?|縱[座坐]標)"
ASSIGN = r"\s*(?:的?值\s*)?(?:(?:=|等於|是|為|在)\s*)?"
X_VALUE = re.compile(
    rf"{X}{ASSIGN}({TOKEN})"
    r"(?=\s*(?:$|[,?。!、時的呢那請線哪比求]|兩條?線)|\s+[a-z](?![a-z0-9]))"
)
# 只在「f 在負二的時候呢？」這類問法允許省略 x。
IMPLICIT_X = re.compile(rf"在\s*({TOKEN})\s*(?=的時候|時|呢|[,?。]|$)")
OTHER = r"另(?:外)?[一個那]條|換一條"
SAME_X = re.compile(rf"(?:(?:那|請問),?)?(?:{OTHER})線?(?:的?y)?(?:呢|是多少)?[?。!]?")
READ_HINT = "請指定一條線，並用一個整數或小數表示要查的 x。"
GROUPED_NUMBER = re.compile(r"(?<![a-z0-9.])[0-9]{1,3}(?:,[0-9]{3})+(?![0-9]|,[0-9])")
OUTSIDE_P0 = re.compile(
    r"導數|微分|積分|證明|延伸|外推|方程式|多個交點|(?:另(?:外)?一個|其他|別的)交點|"
    r"第[二三四五六七八九兩2-9十]\d*[個處次點]?的?相?交|交點.*第[二兩2]"
)


def beyond_scope(text: str) -> bool:
    return bool(OUTSIDE_P0.search(re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))))


SIGN = r"(?:[負负付副富復减減−-]|附(?!近))"
# 這些問法要由使用者自己改清楚，不交給 AI 猜。
KEEP_LOCAL = re.compile(
    rf"{Y}{ASSIGN}{TOKEN}|第\s*[一二兩12]\s*條|[上下]面那條|較[高低]那條|"
    r"分之|[/⁄÷×*%^±~√]|根號|[0-9]\s*又|[0-9]e[0-9]|[0-9],[0-9]"
)


def _spoken(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("−", "-").strip()
    return GROUPED_NUMBER.sub(lambda match: match[0].replace(",", ""), text)


def ai_may_help(text: str) -> bool:
    """規則看不懂時，是否可以請 AI 判讀問句。"""
    if beyond_scope(text) or any(ch.isdigit() and not ch.isdecimal() for ch in text):
        return False
    return not KEEP_LOCAL.search(_spoken(text))


def _spoken_numbers(text: str) -> set[float]:
    text = re.sub(r"[一兩二]\s*條|兩線|另外?一|一[下個樣]", " ", text)
    arabic = re.findall(r"[負负+-]?\s*(?:[0-9]+(?:[.點点][0-9]+)?|\.[0-9]+)", text)
    # 有阿拉伯數字時，零星的國字多半是同音誤聽（例如「0.5 十線 A」）。
    values = [_number(token) for token in arabic or re.findall(TOKEN, text)]
    return {value for value in values if value is not None}


def check_ai_intent(
    candidate: Intent, line_words: str | None, text: str, scene: Scene, previous: Result | None
) -> Intent | None:
    """只接受問句本身撐得住的 AI 判讀。回傳 None 表示改用規則原本的回覆。"""
    spoken = _spoken(text)
    numbers = _spoken_numbers(spoken)
    earlier = (
        previous.intent
        if previous and previous.scene_id == scene.scene_id and previous.status == "answered"
        else None
    )
    if candidate.intent in {"read_y", "compare_at_x"}:
        x = candidate.x
        if numbers:
            if len(numbers) != 1:
                return None
            if x is None or abs(x) != abs(next(iter(numbers))):
                return None
            if numbers != {x} or (x > 0 and re.search(SIGN, spoken)):
                return clarify(
                    f"請確認 x 是正 {abs(x):g} 還是負 {abs(x):g}，把問題裡的數字改清楚後再送出。"
                )
        elif not (earlier and earlier.intent in {"read_y", "compare_at_x"} and earlier.x == x):
            return None  # 問句沒講數字，AI 不能自己補。
    if candidate.intent in {"read_y", "axis_intercept"}:
        named = _series(spoken, scene)
        if named:
            if candidate.series_ids != named:
                return None
        elif "另" in spoken or "換一條" in spoken:
            if not (
                earlier and earlier.intent == "read_y" and candidate.series_ids != earlier.series_ids
            ):
                return None
        elif not line_words and earlier and earlier.intent == candidate.intent == "read_y":
            # 「那 0.2 呢？」沒提到線，只能沿用上一題的線。
            if candidate.series_ids != earlier.series_ids or re.search("線|條", spoken):
                return None
        else:
            # AI 必須引用問句中指線的原文；「線」「y」這類字眼不算指明哪一條。
            quote = "".join(_spoken(line_words or "").split())
            if quote not in "".join(spoken.split()) or not re.sub(
                rf"[線條的那這哪個是在時xy,。?!、0-9.]|{TOKEN}|座標|等於|多少", "", quote
            ):
                return None
    return candidate


def _missing_line(scene: Scene, x: float) -> str:
    names = "或".join(f"「{line.display_name}」" for line in scene.series)
    return f"已知 x 等於 {x:g}，但還不知道要查哪一條線。請加上{names}再問一次。"[:160]


def _number(text: str) -> float | None:
    value = "".join(text.split()).replace("負", "-").replace("负", "-").replace("點", ".").replace("点", ".")
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)", value):
        sign = "-" if value.startswith("-") else ""
        whole, dot, decimal = value.lstrip("+-").partition(".")
        if any(unit in whole for unit in "千百十"):
            if re.search(r"^[零〇]|[零〇]$|[十零〇][零〇]|[千百零〇]十", whole):
                return None
            match = re.fullmatch(
                r"(?:([一二兩三四五六七八九])千)?(?:([一二兩三四五六七八九])百)?[零〇]?"
                r"(?:([一二兩三四五六七八九]?)十)?[零〇]?([一二兩三四五六七八九])?",
                whole,
            )
            if not match:
                return None
            thousands, hundreds, tens, ones = match.groups()
            if ones and tens is None and whole[-2] not in "零〇":
                return None  # 「二百三」可能是二百三十，不能當成二百零三。
            integer = (
                1000 * int(DIGITS.get(thousands or "", "0"))
                + 100 * int(DIGITS.get(hundreds or "", "0"))
                + (10 * int(DIGITS.get(tens, "1")) if tens is not None else 0)
                + int(DIGITS.get(ones or "", "0"))
            )
            whole = str(integer)
        else:
            if whole not in DIGITS:
                return None
            whole = DIGITS[whole]
        value = sign + whole + dot + "".join(DIGITS.get(ch, ch) for ch in decimal)
    try:
        number = float(value)
        return number if isfinite(number) and abs(number) <= 1e9 else None
    except ValueError:
        return None


def clarify(message: str) -> Intent:
    return Intent(intent="clarify", needs_clarification=True, clarification_question=message)


# 顏色說法對應的色相範圍（度）。範圍刻意重疊；只有剛好一條線落在範圍內才採用。
COLOR_WORDS: tuple[tuple[str, tuple[tuple[float, float], ...]], ...] = (
    ("藍紫", ((225, 290),)),
    ("紫紅", ((300, 350),)),
    ("桃紅", ((300, 350),)),
    ("粉紅", ((300, 350),)),
    ("紅", ((335, 360), (0, 25))),
    ("橘", ((10, 45),)),
    ("橙", ((10, 45),)),
    ("黃", ((40, 70),)),
    ("綠", ((70, 170),)),
    ("藍", ((180, 265),)),
    ("紫", ((240, 330),)),
)


def _hue(color_hex: str) -> float | None:
    r, g, b = (int(color_hex[i : i + 2], 16) / 255 for i in (1, 3, 5))
    high, low = max(r, g, b), min(r, g, b)
    if high < 0.2 or high - low < 0.25 * high:
        return None  # 黑、灰或過暗，顏色說法不可靠。
    span = high - low
    if high == r:
        hue = 60 * ((g - b) / span)
    elif high == g:
        hue = 60 * ((b - r) / span) + 120
    else:
        hue = 60 * ((r - g) / span) + 240
    return hue % 360


def _color_series(text: str, scene: Scene) -> list[SeriesID]:
    hues = [_hue(series.color_hex) for series in scene.series]
    ids: list[SeriesID] = []
    for word, ranges in COLOR_WORDS:
        if word not in text:
            continue
        text = text.replace(word, " ")
        hits = [
            series.id
            for series, hue in zip(scene.series, hues, strict=True)
            if hue is not None and any(start <= hue < end for start, end in ranges)
        ]
        if len(hits) == 1 and hits[0] not in ids:
            ids.append(hits[0])
    return ids


def _series(text: str, scene: Scene) -> list[SeriesID]:
    # 圖例優先，其次是暫用名稱。只有圖中沒用到的 A/B 才能當位置別名。
    labels = []
    confirmed = set()
    for series in scene.series:
        name = unicodedata.normalize("NFKC", series.display_name).strip().casefold()
        letter = re.fullmatch(r"(?:線\s*)?([ab])(?:\s*線)?", name)
        label = letter[1] if letter else name
        labels.append(label)
        if series.name_status == "confirmed":
            confirmed.add(label)
    ids: list[SeriesID] = []
    for index, series in enumerate(scene.series):
        name = labels[index]
        names = {name}
        if series.name_status == "temporary" and name in confirmed:
            names.clear()
        alias = ("a", "b")[index]
        if alias not in labels:
            names.add(alias)
        for name in names:
            separator = r"(?<![a-z0-9])" if name.isascii() else ""
            right = r"(?![a-z0-9])" if name.isascii() else ""
            if re.search(separator + re.escape(name) + right, text):
                ids.append(series.id)
                break
    colored = set(_color_series(text, scene))
    return [series.id for series in scene.series if series.id in ids or series.id in colored]


def _read_x(text: str) -> float | None:
    explicit = re.search(X, text)
    match = X_VALUE.search(text) if explicit else IMPLICIT_X.search(text)
    if not match:
        return None
    if not explicit and re.search(Y, text[: match.start()]):
        return None
    # 排除「兩條線」等量詞後，不能還有其他 x、數字或運算符號。
    rest = text[: match.start()] + " " + text[match.end() :]
    rest = re.sub(r"[一兩二]\s*條|兩線|一[下個樣]", "", rest)
    rest = re.sub(rf"{Y}\s*=\s*(?=\?|$)", "", rest)
    if re.search(X, rest) or re.search(r"[\d零〇一二兩三四五六七八九十百千萬億負负+=./⁄÷×*%^±~\-]|分之|根號", rest):
        return None
    return _number(match[1])


def understand(text: str, scene: Scene, previous: Result | None) -> Intent:
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("−", "-").strip()
    if beyond_scope(normalized):
        return Intent(intent="unsupported")
    if any(ch.isdigit() and not ch.isdecimal() for ch in text):
        return clarify(READ_HINT)  # 避免 NFKC 將 2² 變成 22。
    normalized = GROUPED_NUMBER.sub(lambda match: match[0].replace(",", ""), normalized)
    if re.search(r"[0-9],[0-9]", normalized):
        return clarify("請確認數字的千分位，並輸入一個 x 值。")
    if re.search(r"第\s*[一二兩12]\s*條", normalized):
        return clarify("請依圖上或概述中的線名提問，避免把線條順序當成名稱。")
    ids = _series(normalized, scene)
    all_ids = [item.id for item in scene.series]
    # L1、y2 等圖例中的數字不屬於問題的數值。
    operands = normalized
    for line in scene.series:
        label = unicodedata.normalize("NFKC", line.display_name).casefold()
        if line.id in ids and re.fullmatch(r"[a-z]+\d+", label):
            operands = re.sub(rf"(?<![a-z0-9]){label}(?![a-z0-9])", "線", operands)
    if re.search(rf"{Y}{ASSIGN}{TOKEN}", operands):
        if re.search(rf"{X}{ASSIGN}{TOKEN}", operands):
            return clarify("目前只能指定 x 查 y。請保留線名和 x，移除要核對的 y 值。")
        return clarify("目前只能指定 x 查 y，無法由 y 反查 x。請提供線名和一個 x 值。")
    if re.search(r"上面那條|下面那條|較高那條|較低那條", normalized):
        return clarify("請用線的名稱指定要查哪一條，並輸入要查的 x。")
    x = _read_x(re.sub(OTHER, " ", operands))
    crossing = re.search(r"交點|相交|交在|交於|交會|交叉|截距", normalized)
    if crossing and (x is not None or re.search(rf"{X}{ASSIGN}{TOKEN}|=", operands)):
        return clarify("請分開詢問交點和指定 x 的 y。")
    if re.search(OTHER, normalized):
        if not (
            previous and previous.scene_id == scene.scene_id and previous.intent.intent == "read_y"
            and previous.status == "answered" and previous.values.series_id in all_ids and len(set(all_ids)) == 2
        ):
            return clarify("請先查這張圖其中一條線在指定 x 的 y。")
        other = next(key for key in all_ids if key != previous.values.series_id)
        if not ids and SAME_X.fullmatch("".join(normalized.split())):
            x = previous.intent.x
        if x is None or (ids and ids != [other]):
            return clarify(READ_HINT)
        return Intent(intent="read_y", series_ids=[other], x=x)
    component = re.search(r"(?:那個點|該點|上一個(?:結果|點)|那個交點).{0,9}([xy])", normalized)
    if component:
        if ids or re.search(TOKEN, normalized.replace("上一個", "")):
            return clarify(READ_HINT)
        return Intent(intent="last_result_component", component="x" if component[1] == "x" else "y")
    axes = set(re.findall(r"(?<![a-z0-9])([xy])\s*軸", normalized))
    if crossing:
        if axes or "截距" in normalized:
            if len(ids) == 1 and len(axes) == 1:
                return Intent(intent="axis_intercept", series_ids=ids, component="x" if "x" in axes else "y")
            return clarify("請指定一條線，以及要查 x 軸或 y 軸交點。")
        if len(all_ids) == 2:
            return Intent(intent="intersection", series_ids=all_ids)
        return clarify("需要兩條可區分的線才能查交點。")
    if re.search(r"比較[陡抖]|哪.{0,8}[陡抖]|斜率.{0,10}(?:大|高|比較)|上升.{0,8}快|增加.{0,8}快", normalized):
        if len(all_ids) != 2:
            return clarify("需要兩條可區分的線才能比較斜率。")
        increase = bool(re.search(r"斜率.{0,10}(?:大|高)|上升.{0,8}快|增加.{0,8}快", normalized))
        return Intent(intent="compare_slope", series_ids=all_ids, slope_mode="increase" if increase else "steepness")
    if re.search(r"哪.{0,8}(?:高(?!度)|低)|比較高|比較低|高低|差多少|相差多少", normalized):
        if len(all_ids) != 2 or x is None:
            return clarify("請指定一個 x，才能比較兩條線的高低。")
        return Intent(intent="compare_at_x", series_ids=all_ids, x=x)
    if "斜率" in normalized:
        return clarify("請問要比較兩條線的斜率，還是指定 x 查 y？")
    if x is not None or (re.search(X, operands) and "軸範圍" not in normalized):
        if len(ids) > 1:
            return clarify("查 y 時請只指定一條線。若想比較兩條線，請問指定 x 時哪條線較高。")
        if x is None and len(ids) == 1:
            if re.search(r"分之|[/⁄÷]", operands):
                return clarify("目前無法讀取分數。請把 x 換成一個整數或小數，再試一次。")
            return clarify("請把 x 寫成一個整數或小數，每次只問一個值。")
        if x is None:
            return clarify(READ_HINT)
        if not ids:
            return clarify(_missing_line(scene, x))
        return Intent(intent="read_y", series_ids=ids, x=x)
    if re.search(r"概述|介紹|這張圖|圖形摘要|軸範圍|座標範圍", normalized):
        return Intent(intent="overview")
    if re.search(r"系列|哪[兩幾]條|有哪些線|線條清單|列出.*線", normalized):
        return Intent(intent="list_series")
    if (
        len(ids) == 1
        and previous
        and previous.scene_id == scene.scene_id
        and previous.status == "answered"
        and previous.intent.intent == "read_y"
        and re.fullmatch(r"(?:那|請問|然後|換)*[^?。!,]{1,42}?(?:的?y)?(?:呢|是多少)[?。!]?", "".join(normalized.split()))
        and not re.search(TOKEN, operands)
    ):
        return Intent(intent="read_y", series_ids=ids, x=previous.intent.x)  # 「那線 B 呢？」
    if ids or re.search(rf"{Y}|查值", normalized):
        return clarify(READ_HINT)
    return Intent(intent="unsupported")
