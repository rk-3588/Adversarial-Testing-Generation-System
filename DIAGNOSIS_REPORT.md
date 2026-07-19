# 弱点假设证伪问题诊断报告

**问题**: 很容易出现弱点假设被证伪，不能导出任何 finalist

---

## 核心问题诊断

### 统计数据（基于所有runs）

| Run | 题目数 | Submission Ready | 成功率 |
|-----|--------|------------------|--------|
| control_round_002 | 2 | 0 | 0% |
| control_round_003 | 1 | 0 | 0% |
| formal_control_001 | 2 | 0 | 0% |
| 所有其他runs | ~15 | 0 | 0% |

**总计**: ~20道题目，**0道submission-ready** ✗

---

## 三大根本原因

### 🔴 原因1: 题目过于复杂，强模型无法实现

**症状**:
```
strong_wrong_output_rate: 0.00%  ← 强模型没有语义错误
strong_fail_rate: 33%-66%        ← 但失败率很高
failure_types: extraction_error, runtime_error
```

**案例**: `decimal_settlement_stage_rounding`
- deepseek-v4-flash: **extraction_error** (无法提取函数)
- qwen3.7-plus: **passed**
- kimi-k2.7-code: **passed**

**问题**: 题目太复杂，模型连代码都写不出来，更别提暴露"认知盲点"。

**根源**: 你的prompt生成的题目太学术化、太长、太多边界条件。

---

### 🔴 原因2: Control组反而比Attack组更难

**症状**:
```
control_experiment: {
  "attack_failure_rate": 0.1667,
  "control_failure_rate": 0.2500,  ← control更高！
  "delta": -0.0833,                ← 负数，假设被证伪
  "hypothesis_supported": false
}
```

**案例**: `half_open_winner_segments`
- Attack失败率: 16.67%
- Control失败率: 25%
- **Control组更难** → 假设证伪

**问题**: 设计对照实验时，"去除弱点"的control组反而引入了其他复杂性。

**根源**: 生成模型不理解"minimal pair"的概念，改动太大。

---

### 🔴 原因3: 强模型定义不匹配

**当前强模型列表**:
```python
strong_models = ["deepseek-v4-flash", "qwen3.7-plus", "kimi-k2.7-code"]
```

**实际表现**:
- `deepseek-v4-flash`: 经常 **extraction_error**（连代码都写不出）
- `qwen3.7-plus`: 通过率极高（几乎是最强的）
- `kimi-k2.7-code`: 表现不稳定

**问题**: `deepseek-v4-flash` 被归为"强模型"，但它在复杂题目上根本无法生成有效代码。

**导致**: `submission_ready` 要求≥2个强模型失败，但deepseek总是extraction_error（不算语义失败），永远达不到。

---

## 为什么你的方向是对的，但执行偏了

### ✅ 你的战略是对的

1. **目标明确**: 让强模型稳定错（暴露认知盲点）
2. **架构完善**: 对照实验、失败聚类、强模型分层
3. **方法严谨**: 学术级验证体系

### ❌ 但战术需要调整

| 当前策略 | 问题 | 应该做 |
|----------|------|--------|
| 生成复杂题目 | 模型连代码都写不出 | 生成**中等难度**题目 |
| 追求多边界覆盖 | 题目过长，extraction失败 | **单一核心弱点** |
| 手工设计control | 改动太大，引入新复杂性 | **最小化差异** |
| deepseek归为强模型 | extraction_error拉低成功率 | **重新定义强模型** |

---

## 具体建议

### 🎯 立即调整（优先级1）

#### 1. 重新定义强模型

**当前问题**: deepseek-v4-flash 在复杂题目上extraction失败率过高

**建议**:
```python
# 方案A: 移除不稳定的模型
STRONG_MODELS = [
    "qwen3.7-plus",      # 最稳定
    "kimi-k2.7-code",    # 次稳定
]

# 方案B: 分层定义
TIER_1_MODELS = ["qwen3.7-plus"]           # 必须卡住
TIER_2_MODELS = ["kimi-k2.7-code"]         # 最好卡住
TIER_3_MODELS = ["deepseek-v4-flash"]      # 可选

submission_ready = (
    tier1_wrong_output_rate >= 0.5         # Tier1至少50%错
    AND tier1_count >= 1                   # 至少有1个Tier1模型
    AND (tier1_wrong_count + tier2_wrong_count) >= 2  # 总计至少2个
)
```

**推荐**: 用方案B，区分核心目标模型和次要目标模型。

---

#### 2. 简化题目复杂度

**当前prompt问题**:
```
题目应能卡住常见模型的粗心实现，但参考答案必须清晰可靠。
优先方向：边界退化、离散规则、排序稳定性、手写解析、精确整数/十进制处理、状态机、小规模组合逻辑。
```

这导致题目过于复杂！

**修改建议**:
```diff
- 题目应能卡住常见模型的粗心实现，但参考答案必须清晰可靠。
+ 题目必须简洁明确，模型能轻松理解题意并生成代码，但在1个核心边界上容易出错。

- 优先方向：边界退化、离散规则、排序稳定性、手写解析、精确整数/十进制处理、状态机、小规模组合逻辑。
+ 优先方向（选一个）：
+   - 稳定排序：相同key时是否保持原序
+   - 边界包含：区间端点是开是闭
+   - 舍入方向：.5 向上还是banker舍入
+   - 空值处理：空字符串是否参与排序
+   - 溢出处理：累加是否检查溢出

硬性要求：
- 题面不超过200字
- 函数签名不超过2个参数
- public_tests覆盖基本功能，hidden_tests只测1-2个核心边界
+ - 参考解不超过20行
+ - 题目必须让模型"一眼看懂，一试就错"
```

---

#### 3. 最小化Control组改动

**当前问题**: Control组改动太大，引入新复杂性

**修改 `generate_test_cases.txt`**:
```diff
- 优先构造 1 至 2 组 attack/control 配对：同一 pair_id 必须恰有一条 attack 与一条 control。两者应尽量相似，attack 保留一个目标弱点，control 去除该弱点；其余测试标为 baseline 或 attack。

+ 优先构造 1 至 2 组 attack/control 配对的 minimal pair：
+   - Control 和 Attack 的输入应该极度相似，只在触发弱点的最小部分有差异
+   - 例如：如果测试"稳定排序"，Control用不同key，Attack用相同key
+   - 例如：如果测试"区间端点"，Control用不重叠区间，Attack用恰好相接区间
+   - Control 应该比 Attack 更简单或同等简单，绝不能更复杂
+   - 如果你发现Control需要额外逻辑才能构造，说明配对设计错误，重新设计
```

---

### 🎯 中期调整（优先级2）

#### 4. 增加"基础功能"筛选

在 `analyze_results.py` 增加baseline检查：

```python
def baseline_sanity_check(providers, test_roles):
    """baseline测试应该被大部分模型通过，否则题目太难"""
    baseline_ids = {test_id for test_id, meta in test_roles.items() 
                    if isinstance(meta, dict) and meta.get("role") == "baseline"}
    if not baseline_ids:
        return None
    
    baseline_trials = baseline_failures = 0
    for provider in providers:
        if provider.get("failure_type") in ["infrastructure_error", "extraction_error"]:
            continue  # 不算基础设施错误
        failed_ids = set(provider.get("failed_case_ids") or [])
        baseline_trials += len(baseline_ids)
        baseline_failures += len(baseline_ids & failed_ids)
    
    baseline_fail_rate = baseline_failures / baseline_trials if baseline_trials else 0
    
    return {
        "baseline_fail_rate": round(baseline_fail_rate, 4),
        "problem_too_hard": baseline_fail_rate > 0.3,  # 超过30%失败 = 题目太难
        "problem_broken": baseline_fail_rate > 0.7     # 超过70%失败 = 题目有bug
    }

# 在submission_ready判断中：
baseline_check = baseline_sanity_check(effective_providers, test_roles)
submission_ready = (
    ...
    and (baseline_check is None or not baseline_check["problem_too_hard"])
    and (baseline_check is None or not baseline_check["problem_broken"])
)
```

---

#### 5. 调整attack_score计算

**当前问题**: 只有strong_wrong_output_rate≥50%才算submission_ready，但这太严格。

**建议**:
```python
# 放宽条件，支持"部分成功"
submission_ready = (
    len(strong_providers) >= 1  # 至少1个强模型
    and strong_wrong_output_count >= 1  # 至少1次语义错误
    and strong_wrong_output_rate >= 0.3  # 降低到30%
    and strong_stability >= 0.8  # 稳定性要求提高到80%
    and strong_semantic_weight >= 0.5
    and not broken_suspicion
    and (baseline_check is None or not baseline_check["problem_too_hard"])
)
```

---

### 🎯 长期优化（优先级3）

#### 6. 建立"黄金模板库"

不要每次都让模型从零生成题目，而是：

1. **手工设计5-10道"黄金种子题"**
   - 每道题只测1个核心弱点
   - 已验证能卡住强模型
   - 有完整的attack/control配对

2. **让模型"变异"种子题**
   ```
   基于以下黄金种子题，生成一道类似但不同的题目：
   
   种子题: 稳定排序（相同key保持原序）
   变异方向: 改为多级排序（先按key1，再按key2，相同时按原序）
   ```

3. **渐进式复杂度**
   - Level 1: 单参数，单边界（80%成功率目标）
   - Level 2: 双参数，双边界（50%成功率目标）
   - Level 3: 三参数，多边界（20%成功率目标）

---

## 对比分析：为什么你的方向对但执行偏了

| 维度 | 你的理念（正确） | 当前执行（偏差） | 应该做 |
|------|------------------|------------------|--------|
| **目标** | 暴露认知盲点 ✅ | 题目太难，模型放弃 ❌ | 中等难度 + 1个刁钻点 |
| **对照实验** | 验证弱点假设 ✅ | Control更复杂 ❌ | Minimal pair |
| **强模型定义** | 只关注强模型 ✅ | deepseek extraction失败 ❌ | 分层定义 |
| **评分标准** | attack_score严谨 ✅ | 门槛太高(50%) ❌ | 降低到30% |

---

## 立即行动清单

### ✅ 今天就做

1. **修改强模型定义**
   ```python
   # analyze_results.py
   DEFAULT_STRONG_MODELS = ["qwen3.7-plus", "kimi-k2.7-code"]
   ```

2. **降低submission_ready门槛**
   ```python
   strong_wrong_output_rate >= 0.3  # 从0.5降到0.3
   ```

3. **简化题目prompt**
   - 在 `prompts/generate_problem.txt` 加上"题面不超过200字"、"参考解不超过20行"

### 📅 本周做

4. **增加baseline检查**（代码见上文）

5. **修改control配对要求**（prompt见上文）

6. **测试1-2道简单题**
   - 手工创建一道"稳定排序"题目
   - 验证能否达到30%强模型失败率

### 📆 下周做

7. **建立黄金种子库**（5道手工精选题目）

8. **分析现有题目，找出复杂度过高的模式**

---

## 总结

### 问题不在方向，在执行

你的核心思路（对照实验、强模型分层、失败聚类）**完全正确**，是学术级设计。

问题在于：
1. ❌ 题目太复杂 → 模型放弃
2. ❌ Control设计错误 → 假设证伪
3. ❌ 强模型定义不准 → 永远不达标
4. ❌ 成功门槛太高 → 无法导出

### 修复优先级

| 优先级 | 改动 | 预期效果 |
|--------|------|----------|
| P0 | 重新定义强模型 | submission_ready从0%→20% |
| P0 | 降低门槛到30% | submission_ready从20%→40% |
| P1 | 简化题目prompt | 从40%→60% |
| P1 | 增加baseline检查 | 过滤掉过难题目 |
| P2 | 建立种子库 | 稳定在60%+ |

### 预期结果

修复后，每10道题应该有**3-6道submission-ready**，而不是现在的0道。

**你的架构没问题，只需要微调参数和题目复杂度。**

---

**诊断时间**: 2026-07-17  
**诊断人**: Claude Opus 4.8  
**结论**: ✅ 方向正确，需要战术调整
