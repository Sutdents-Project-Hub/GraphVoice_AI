import re
import unicodedata
from math import isfinite

from .schemas import Intent, Result, Scene, SeriesID

DIGITS = dict(zip("零一二三四五六七八九", "0123456789")) | {"〇": "0", "兩": "2"}
TOKEN = r"[負负+-]?[ ]*(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+|[零〇一二兩三四五六七八九十百千]+(?:[點点][零〇一二兩三四五六七八九]+)?)"
GROUPED_NUMBER = re.compile(r"(?<![a-z0-9.])[0-9]{1,3}(?:,[0-9]{3})+(?![0-9]|,[0-9])")
OUTSIDE_P0 = re.compile(
    r"導數|微分|積分|證明|延伸|外推|第二個交點|第[二三四五六七八九兩2-9]處交|方程式|多個交點"
)


def beyond_scope(text: str) -> bool:
    return bool(OUTSIDE_P0.search(unicodedata.normalize("NFKC", text)))


def _number(text: str) -> float | None:
    value = text.replace(" ", "").replace("負", "-").replace("负", "-").replace("點", ".").replace("点", ".")
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)", value):
        sign = "-" if value.startswith("-") else ""
        whole, dot, decimal = value.lstrip("+-").partition(".")
        if any(unit in whole for unit in "千百十"):
            match = re.fullmatch(
                r"(?:([一二兩三四五六七八九])千)?(?:([一二兩三四五六七八九])百)?[零〇]?"
                r"(?:([一二兩三四五六七八九]?)十)?[零〇]?([一二兩三四五六七八九])?",
                whole,
            )
            if not match:
                return None
            thousands, hundreds, tens, ones = match.groups()
            integer = (
                1000 * int(DIGITS.get(thousands or "", "0"))
                + 100 * int(DIGITS.get(hundreds or "", "0"))
                + (10 * int(DIGITS.get(tens, "1")) if tens is not None else 0)
                + int(DIGITS.get(ones or "", "0"))
            )
            whole = str(integer)
        else:
            whole = "".join(DIGITS.get(ch, ch) for ch in whole)
        value = sign + whole + dot + "".join(DIGITS.get(ch, ch) for ch in decimal)
    try:
        number = float(value)
        return number if isfinite(number) and abs(number) <= 1e9 else None
    except ValueError:
        return None


def clarify(message: str) -> Intent:
    return Intent(intent="clarify", needs_clarification=True, clarification_question=message)


def _series(text: str, scene: Scene) -> list[SeriesID]:
    ids = []
    for index, series in enumerate(scene.series):
        names = {series.display_name.casefold(), ("a", "b")[index]}
        for name in names:
            separator = r"(?<![a-z0-9])" if name.isascii() else ""
            right = r"(?![a-z0-9])" if name.isascii() else ""
            if re.search(separator + re.escape(name) + right, text):
                ids.append(series.id)
                break
    return ids


def understand(text: str, scene: Scene, previous: Result | None) -> Intent:
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("−", "-").strip()
    if beyond_scope(normalized):
        return Intent(intent="unsupported")
    normalized = GROUPED_NUMBER.sub(lambda match: match[0].replace(",", ""), normalized)
    if re.search(r"[0-9],[0-9]", normalized):
        return clarify("請確認數字的千分位，並輸入一個 x 值。")
    if re.search(r"另一條|另外一條|另[一個]條|另外那條|換一條", normalized):
        if previous and previous.intent.intent == "read_y" and previous.status == "answered":
            other = next((line.id for line in scene.series if line.id != previous.values.series_id), None)
            if other and previous.intent.x is not None:
                return Intent(intent="read_y", series_ids=[other], x=previous.intent.x)
        return clarify("請先查其中一條線在指定 x 的 y。")
    component = re.search(r"(?:那個點|該點|上一個(?:結果|點)|那個交點).{0,9}([xy])", normalized)
    if component:
        return Intent(intent="last_result_component", component="x" if component[1] == "x" else "y")
    if re.search(r"上面那條|下面那條|較高那條|較低那條", normalized):
        return clarify("請用線的名稱指定要查哪一條，並輸入要查的 x。")
    ids = _series(normalized, scene)
    all_ids = [item.id for item in scene.series]
    axes = set(re.findall(r"(?<![a-z0-9])([xy])\s*軸", normalized))
    if axes and re.search(r"交點|相交|交在|交於|交會|交叉|截距", normalized):
        if len(ids) != 1 or len(axes) != 1:
            return clarify("請指定一條線，以及要查 x 軸或 y 軸交點。")
        return Intent(intent="axis_intercept", series_ids=ids, component="x" if "x" in axes else "y")
    if re.search(r"截距", normalized):
        return clarify("請指定一條線，以及要查 x 軸或 y 軸交點。")
    typed_x = re.findall(
        rf"(?:(?<![a-z0-9])x(?![a-z])|橫座標)\s*(?:=|等於|是|為|在)?\s*({TOKEN})", normalized
    )
    if re.search(r"比較[陡抖]|哪.{0,8}[陡抖]|斜率.{0,10}(?:大|高|比較)|上升.{0,8}快|增加.{0,8}快", normalized):
        if len(all_ids) != 2:
            return clarify("需要兩條可區分的線才能比較斜率。")
        increase = bool(re.search(r"斜率.{0,10}(?:大|高)|上升.{0,8}快|增加.{0,8}快", normalized))
        return Intent(intent="compare_slope", series_ids=all_ids, slope_mode="increase" if increase else "steepness")
    if re.search(r"哪.{0,8}(?:高|低)|比較高|比較低|高低|差多少|相差多少", normalized):
        values = {_number(item) for item in typed_x}
        if len(all_ids) != 2 or len(values) != 1 or None in values:
            return clarify("請指定一個 x，才能比較兩條線的高低。")
        return Intent(intent="compare_at_x", series_ids=all_ids, x=values.pop())
    if re.search(r"交點|相交|交在|交於|交會|交叉", normalized):
        ids = [item.id for item in scene.series]
        if len(ids) == 2:
            return Intent(intent="intersection", series_ids=ids)
        return clarify("需要兩條可區分的線才能查交點。")
    if re.search(r"概述|介紹|這張圖|圖形摘要|軸範圍|座標範圍", normalized):
        return Intent(intent="overview")
    if re.search(r"系列|哪[兩幾]條|有哪些線|線條清單|列出.*線", normalized):
        return Intent(intent="list_series")
    has_xy = bool(typed_x) or bool(re.search(r"\by\b|縱座標|查值", normalized)) or bool(ids)
    if has_xy:
        raw = typed_x or re.findall(rf"(?<![a-z0-9.])({TOKEN})(?![0-9.])", normalized)
        values = {_number(item) for item in raw}
        if len(values) != 1 or None in values or len(ids) != 1:
            return clarify("請指定一條線和一個 x，例如「線 A 在 x 等於負二點五時，y 是多少？」")
        return Intent(intent="read_y", series_ids=ids, x=values.pop())
    return Intent(intent="unsupported")
