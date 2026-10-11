import pytest

from services.risk_engine import position_size, risk_reward


def test_position_size_for_one_percent_risk():
    # Proves one percent of a 10000 account with a five-point stop gives 20 units.
    result = position_size(10000, 1, 100, 95)
    assert result["units"] == 20.0
    assert result["risk_amount"] == 100.0


def test_risk_reward_calculation():
    # Proves risk/reward uses absolute distances and marks a 2:1 setup favorable.
    result = risk_reward(100, 95, 110)
    assert result["risk"] == 5.0
    assert result["reward"] == 10.0
    assert result["rr_ratio"] == 2.0
    assert result["is_favorable"] is True


@pytest.mark.parametrize(
    "arguments",
    [(10000, 0, 100, 95), (10000, 1, 0, 95), (10000, 1, 100, 100)],
)
def test_position_size_rejects_invalid_inputs(arguments):
    # Proves invalid risk and price inputs fail explicitly instead of returning unsafe sizing.
    with pytest.raises(ValueError):
        position_size(*arguments)


def test_risk_reward_rejects_zero_risk():
    # Proves a zero-distance stop cannot produce a risk/reward ratio.
    with pytest.raises(ValueError):
        risk_reward(100, 100, 110)
