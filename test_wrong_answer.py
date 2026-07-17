def stable_sort_test(items: list[list[int]]) -> list[list[int]]:
    # 错误实现：使用不稳定排序
    result = items.copy()
    result.sort(key=lambda x: x[0])
    # Python的sort实际是稳定的，所以我们故意打乱相同key的顺序
    from collections import defaultdict
    by_key = defaultdict(list)
    for item in result:
        by_key[item[0]].append(item)
    # 反转相同key的元素（破坏稳定性）
    output = []
    for key in sorted(by_key.keys()):
        output.extend(reversed(by_key[key]))
    return output
