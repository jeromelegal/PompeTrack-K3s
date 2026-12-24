import pytest

from server import bounded_text, clean_questions


def test_bounded_text_truncates_strings_and_rejects_other_types():
    assert bounded_text("abcd", 3) == "abc"
    assert bounded_text(42, 3) == ""
    assert bounded_text(None, 3) == ""


def test_clean_questions_normalizes_and_limits_nested_values():
    result = clean_questions(
        [
            {
                "question": "q" * 501,
                "answer": "a" * 12001,
                "needs": [
                    {
                        "title": "t" * 201,
                        "related": [f"need-{index}" for index in range(13)],
                        "level": "l" * 41,
                        "reason": "r" * 4001,
                    },
                    "ignored malformed need",
                ],
            },
            {"question": "", "answer": "ignored"},
            "ignored malformed entry",
        ]
    )

    assert len(result) == 1
    assert len(result[0]["question"]) == 500
    assert len(result[0]["answer"]) == 12000
    assert result[0]["needs"] == [
        {
            "title": "t" * 200,
            "related": [f"need-{index}" for index in range(12)],
            "level": "l" * 40,
            "reason": "r" * 4000,
        }
    ]


@pytest.mark.parametrize("value", [None, {}, "questions", tuple()])
def test_clean_questions_rejects_non_list_payload(value):
    with pytest.raises(ValueError, match="format du carnet"):
        clean_questions(value)


def test_clean_questions_rejects_more_than_eight_entries():
    with pytest.raises(ValueError, match="format du carnet"):
        clean_questions([{"question": "q", "answer": "a"}] * 9)


def test_clean_questions_requires_an_answer_or_a_need():
    with pytest.raises(ValueError, match="Ajoute une réponse ou une carte"):
        clean_questions([{"question": "Question sans réponse", "answer": "  "}])
