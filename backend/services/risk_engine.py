def position_size(
    account_size: float,
    risk_pct: float,
    entry: float,
    stop_loss: float,
) -> dict:
    """
    Calculate position size based on account risk parameters.

    Args:
        account_size: Total account balance in USD
        risk_pct: Percentage of account to risk (e.g., 1.0 for 1%)
        entry: Entry price
        stop_loss: Stop-loss price

    Returns:
        dict with units, risk_amount, risk_per_unit, position_value
    """
    if entry <= 0 or stop_loss <= 0:
        raise ValueError("Entry and stop-loss prices must be positive")
    if entry == stop_loss:
        raise ValueError("Entry and stop-loss cannot be the same price")
    if risk_pct <= 0 or risk_pct > 100:
        raise ValueError("Risk percentage must be between 0 and 100")

    risk_amount = account_size * (risk_pct / 100)
    risk_per_unit = abs(entry - stop_loss)
    units = risk_amount / risk_per_unit
    position_value = units * entry

    return {
        "units": round(units, 4),
        "risk_amount": round(risk_amount, 2),
        "risk_per_unit": round(risk_per_unit, 5),
        "position_value": round(position_value, 2),
        "account_size": account_size,
        "risk_pct": risk_pct,
    }


def risk_reward(
    entry: float,
    stop_loss: float,
    take_profit: float,
) -> dict:
    """
    Calculate risk/reward ratio for a trade.

    Args:
        entry: Entry price
        stop_loss: Stop-loss price
        take_profit: Take-profit price

    Returns:
        dict with risk, reward, rr_ratio, is_favorable
    """
    if entry == stop_loss:
        raise ValueError("Entry and stop-loss cannot be the same price")
    if entry == take_profit:
        raise ValueError("Entry and take-profit cannot be the same price")

    risk = abs(entry - stop_loss)
    reward = abs(take_profit - entry)

    if risk == 0:
        raise ValueError("Risk (distance to stop-loss) cannot be zero")

    rr_ratio = reward / risk
    is_favorable = rr_ratio >= 2.0  # Minimum acceptable R:R

    return {
        "risk": round(risk, 5),
        "reward": round(reward, 5),
        "rr_ratio": round(rr_ratio, 3),
        "is_favorable": is_favorable,
        "risk_label": f"1 : {round(rr_ratio, 2)}",
    }


def atr_stop_suggestion(
    entry: float,
    atr_value: float,
    direction: str,
    multiplier: float = 2.0,
) -> dict:
    """
    Suggest stop-loss and take-profit levels based on ATR.

    Args:
        entry: Entry price
        atr_value: Current ATR value for the symbol
        direction: "LONG" or "SHORT"
        multiplier: ATR multiplier for stop distance (default 2.0)

    Returns:
        dict with suggested_stop, suggested_tp, atr_used, risk_distance, reward_distance
    """
    if atr_value <= 0:
        raise ValueError("ATR value must be positive")
    direction = direction.upper()
    if direction not in ("LONG", "SHORT"):
        raise ValueError("Direction must be LONG or SHORT")

    stop_distance = atr_value * multiplier
    tp_distance = stop_distance * 2  # 1:2 R:R minimum

    if direction == "LONG":
        suggested_stop = entry - stop_distance
        suggested_tp = entry + tp_distance
    else:  # SHORT
        suggested_stop = entry + stop_distance
        suggested_tp = entry - tp_distance

    return {
        "direction": direction,
        "entry": round(entry, 5),
        "suggested_stop": round(suggested_stop, 5),
        "suggested_tp": round(suggested_tp, 5),
        "atr_used": round(atr_value, 5),
        "atr_multiplier": multiplier,
        "stop_distance": round(stop_distance, 5),
        "tp_distance": round(tp_distance, 5),
        "rr_ratio": 2.0,
    }
