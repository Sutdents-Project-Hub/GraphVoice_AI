import pytest
from test_math_p1 import query, scene_with_lines

from app.intent import beyond_scope, understand
from app.math_engine import answer


@pytest.mark.parametrize(
    "text",
    [
        "線 A 在 y 等於 1 時，x 是多少？",
        "y=2 時線 A 的 x 是多少",
        "線 A 何時 y 等於 0",
        "那線 A 在縱座標是負二點五的時候，橫座標呢？",
        "線 A 的 y 值為 3，求 x",
        "線 A 的 y 座標在 1 時？",
        "線 A 在 x=2 時 y=3 嗎？",
    ],
)
def test_no_reverse_lookup_or_verification(text):
    result = query(scene_with_lines(), text)
    assert result.status == "needs_clarification"
    assert "指定 x 查 y" in result.speech_text
    assert result.intent.x is None and result.values.x is result.values.y is None


@pytest.mark.parametrize(
    ("text", "hint"),
    [
        ("線 A 在 x=1 和線 B 呢", "只指定一條線"),
        ("線A在x為1/2時", "整數或小數"),
        ("線 A 在 x=2 時 y=3 嗎？", "移除要核對的 y"),
        ("線 A 在 x=1 和 2 時呢？", "整數或小數"),
    ],
)
def test_clarification_does_not_claim_reverse_lookup(text, hint):
    reply = query(scene_with_lines(), text)
    assert reply.status == "needs_clarification"
    assert reply.values.x is reply.values.y is None
    for message in (reply.speech_text, reply.display_text):
        assert hint in message and "反查" not in message


@pytest.mark.parametrize(
    "value",
    [
        "2 和 3",
        "2、3",
        "2 和 x=3",
        "二或三",
        "2 3",
        "1/2",
        "½",
        "三分之一",
        "2又三分之一",
        "-負二",
        "負-2",
        "--2",
        "2+",
        "二點",
        "2.3.4",
        "二3",
        "2點五",
        "2e3",
        "2²",
        "2 %",
        "1,00",
        "2 =",
        "二十十",
        "二百三",
        "十零三",
        "2 點",
    ],
)
def test_invalid_or_multiple_operands_do_not_use_a_prefix(value):
    scene = scene_with_lines()
    for question in ("線 A 的 y 是多少？", "哪一條線比較高？"):
        result = query(scene, f"x={value} 時，{question}")
        assert result.status == "needs_clarification"
        assert result.values.y is None and result.comparison is None


@pytest.mark.parametrize(
    "text",
    [
        "線 A 第 3 題",
        "請用 2 句話說明線 A",
        "線 A 和線 B 在 x=2 時呢？",
        "線 A 在 2 時的斜率",
        "x=2 和 3 時，線 A 和線 B 交點",
        "線 A 與 x=2 的交點",
    ],
)
def test_no_arbitrary_numbers_or_multiple_lines(text):
    assert query(scene_with_lines(), text).status == "needs_clarification"


@pytest.mark.parametrize("text", ["第二個交點？", "第 ２ 個交點在哪？", "第二次相交？", "另一個交點？"])
def test_no_second_intersection(text):
    assert beyond_scope(text)
    result = query(scene_with_lines(), text)
    assert result.status == "unsupported" and result.values.x is result.values.y is None


@pytest.mark.parametrize(
    ("text", "series", "x"),
    [
        ("A 線在 x=-2.5 時，y 是多少？", "series_a", -2.5),
        ("B 線在 x=0 時，y 是多少？", "series_b", 0),
        ("當 x 等於負一點五時，線 A 的 y 是多少？", "series_a", -1.5),
        ("那線 A 在橫座標是負二點五的時候，縱座標呢？", "series_a", -2.5),
        ("線 B 在負二點五時？", "series_b", -2.5),
        ("x 等於負四點五，請查線 B。", "series_b", -4.5),
        ("x 等於負 0.5 時，線 B 的 y 是多少？", "series_b", -0.5),
        ("請幫我查一下線Ａ，Ｘ＝−２．５ 時的Ｙ", "series_a", -2.5),
        ("Line b at x=+.25, y=?", "series_b", 0.25),
        ("線 A 在 x=1,000.25 時？", "series_a", 1000.25),
        ("線 A 在 x 等於負十二點五時呢？", "series_a", -12.5),
    ],
)
def test_generated_spoken_and_typed_queries(text, series, x):
    intent = understand(text, scene_with_lines(), None)
    assert intent.intent == "read_y" and intent.series_ids == [series] and intent.x == x


def test_other_line_reuses_only_an_unmodified_same_scene_question():
    scene = scene_with_lines()
    previous = query(scene, "請幫我查一下，線 A 在 x 等於負二點五的時候，y 是多少？")
    assert previous.values.y == 0.75

    def follow(text):
        return answer(scene, understand(text, scene, previous), previous)

    for text in ("另一條呢？", "另外一條線呢？", "那另一條的 y 呢？"):
        assert follow(text).values.y == 9.25
    for text in ("那另一條在 x 等於三的時候呢？", "另一條線 B 在 x=3 呢？"):
        result = follow(text)
        assert (result.values.series_id, result.values.x, result.values.y) == ("series_b", 3, 6.5)
    for text in (
        "另一條線 A 呢？",
        "另一條線 A 在 x=3 呢？",
        "另一條 x=？",
        "另一條改成 3 呢？",
        "另一條 x=1/2",
        "另一條 x=2 和 3 呢？",
        "另一條 y=1 時 x 是多少？",
    ):
        assert follow(text).status == "needs_clarification"
    assert understand("另一條呢？", scene_with_lines(), previous).intent == "clarify"


@pytest.mark.parametrize("names", [("B", "A"), ("線 B", "線 A"), ("Ｂ 線", "Ａ 線")])
def test_original_labels_override_positional_aliases(names):
    scene = scene_with_lines()
    scene = scene.model_copy(
        update={
            "series": [
                line.model_copy(update={"display_name": name, "name_status": "confirmed"})
                for line, name in zip(scene.series, names, strict=True)
            ]
        }
    )
    assert query(scene, "線 A 在 x=2 時？").values.y == 7
    assert query(scene, "B 線在 x=2 時？").values.y == 3
    assert query(scene, "A 線和 B 線的交點座標是多少？").values.x == 6
    assert query(scene, "線 A 和 y 軸交點？").values.y == 8


def test_named_series_and_english_aliases():
    scene = scene_with_lines()
    first, second = scene.series
    scene = scene.model_copy(
        update={
            "series": [
                first.model_copy(update={"display_name": "f", "name_status": "confirmed"}),
                second.model_copy(update={"display_name": "L2", "name_status": "confirmed"}),
            ]
        }
    )
    assert query(scene, "f 在負二的時候呢？").values.y == 1
    assert query(scene, "L2 在 x=2 時？").values.y == 7
    assert query(scene, "A 線在 x=2 時？").values.y == 3
    assert query(scene, "B 線在 x=2 時？").values.y == 7


def test_confirmed_label_takes_priority_over_a_temporary_name():
    scene = scene_with_lines()
    first, second = scene.series
    labeled = first.model_copy(update={"display_name": "B", "name_status": "confirmed"})
    scene = scene.model_copy(update={"series": [labeled, second]})
    assert query(scene, "線 B 在 x=2 時？").values.series_id == first.id


@pytest.mark.parametrize("text", ["線A在x=二分之一時", "線A在x=1/2時", "線 B x=½"])
def test_fraction_as_x_only_requests_decimal_not_a_second_line_name(text):
    result = query(scene_with_lines(), text)
    assert result.status == "needs_clarification"
    assert result.values.x is result.values.y is None
    assert "整數或小數" in result.speech_text and "指定一條線" not in result.speech_text


@pytest.mark.parametrize("text", ["第一條線在x=3時", "第二條線 A 在 x=3 呢？"])
def test_ordinal_is_ambiguous_even_with_a_letter(text):
    result = query(scene_with_lines(), text)
    assert result.status == "needs_clarification" and "線名" in result.speech_text
    assert result.values.x is result.values.y is None


def colored(a: str, b: str):
    scene = scene_with_lines()
    first, second = scene.series
    return scene.model_copy(
        update={"series": [first.model_copy(update={"color_hex": a}), second.model_copy(update={"color_hex": b})]}
    )


@pytest.mark.parametrize(
    ("a", "b", "text", "series"),
    [
        # 範例「藍紫線與橘線」偵測到的顏色
        ("#ef731d", "#513ac7", "x 等於 2 時，橘線的 y 是多少？", "series_a"),
        ("#ef731d", "#513ac7", "藍紫線在 x=2 時？", "series_b"),
        ("#ef731d", "#513ac7", "藍色那條線在 x=2 的 y", "series_b"),
        ("#ef731d", "#513ac7", "橙色的線 x=2 時", "series_a"),
        ("#e4572e", "#1769aa", "紅線在 x=2 時？", "series_a"),
        ("#b82560", "#1956cd", "x=2 時桃紅色那條線的 y", "series_a"),
        ("#2443b8", "#2f9e44", "綠線 x=2 時 y 是多少", "series_b"),
    ],
)
def test_color_words_pick_the_only_matching_line(a, b, text, series):
    result = query(colored(a, b), text)
    assert result.status == "answered"
    assert result.values.series_id == series


@pytest.mark.parametrize(
    ("a", "b", "text"),
    [
        ("#1769aa", "#1956cd", "藍線在 x=2 時？"),  # 兩條都是藍色
        ("#ef731d", "#513ac7", "綠線在 x=2 時？"),  # 沒有綠線
        ("#333333", "#666666", "黑線在 x=2 時？"),  # 灰黑不做顏色比對
    ],
)
def test_ambiguous_or_absent_colors_still_ask(a, b, text):
    result = query(colored(a, b), text)
    assert result.status == "needs_clarification"
    assert result.values.x is result.values.y is None


def test_both_colors_for_intersection_and_other_line():
    scene = colored("#ef731d", "#513ac7")
    assert query(scene, "藍紫線與橘線在哪裡相交？").intent.intent == "intersection"
    assert query(scene, "x=2 時橘線和藍線哪條比較高").intent.intent == "compare_at_x"
    assert query(scene, "橘線和藍線在 x=2 時").status == "needs_clarification"
