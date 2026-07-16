def settle_decimal(records: list[list[str]]) -> str:
    from decimal import Decimal, ROUND_HALF_UP

    def clean(s):
        table = str.maketrans("０１２３４５６７８９．＋", "0123456789.+")
        s = s.translate(table)
        for ch in [",", "_", "'", "，", "\u200b", "\u00a0", " ", "\t"]:
            s = s.replace(ch, "")
        return s

    total = Decimal("0")
    for amount, factor in records:
        total += (Decimal(clean(amount)) * Decimal(clean(factor))).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
    ans = total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if ans == 0:
        return "0.00"
    return format(ans, ".2f")

