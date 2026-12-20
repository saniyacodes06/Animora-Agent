import pytest

from jee_explainer.stages.voice import say_letters


@pytest.mark.parametrize("text", ["modulus a squared, plus 2", "12 a dot b.", "Vectors a and b", "It is option A.",
                                  "The options are: A, zero.", "A would mean it stops", "a times cosine", "radius a."])
def test_letter(text):
    assert "](/ˈA/)" in say_letters(text)


@pytest.mark.parametrize("text", ["A cylinder rolls", "a dot product", "a plus sign", "twice a squared trig term",
                                  "at a single angle", "a-b"])
def test_word(text):
    assert say_letters(text) == text
