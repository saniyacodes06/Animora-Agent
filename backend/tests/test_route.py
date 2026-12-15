import pytest

from jee_explainer import ROOT
from jee_explainer.route import price_table, route

MODELS = ROOT / "config" / "models.yaml"


@pytest.mark.parametrize("difficulty, config", [("easy", "A"), ("medium", "A"), ("hard", "B")])
def test_routing(difficulty, config):
    d = route({"difficulty": difficulty}, MODELS)
    assert d.config_name == config
    assert d.models["script"]  # comes from models.yaml, not code
    assert d.rate_inr_per_usd > 0


def test_unknown_difficulty_raises():
    with pytest.raises(ValueError, match="no config for difficulty"):
        route({"difficulty": "extreme"}, MODELS)


def test_price_table_covers_all_models():
    table = price_table(MODELS)
    assert {route({"difficulty": d}, MODELS).models["script"] for d in ("easy", "hard")} <= table.keys()
