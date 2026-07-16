def settle_decimal(records: list[list[str]]) -> str:
    total = 0.0
    for amount, factor in records:
        contribution = round(float(amount) * float(factor), 4)
        total += contribution
    result = round(total, 2)
    return f"{result:.2f}"

