Set-Location 'F:\.program\llm-problem-lab'
$direction = "基于已验证的非标准版本比较弱点，构造一道新的、小规模、自包含的版本/标签优先级函数题，不要复用现有题名或数据。规则必须全部在题面明确列出，禁止要求从样例推断。输入是两个合法标签字符串，返回 -1/0/1。至少包含这些反直觉但确定的层级：核心点分数字段数不同不补零，字段数少者更小；数值相等时原始字段更长（前导零更多）者更大；正式版大于预发布；预发布纯 ASCII 数字标识符小于非数字标识符；两个数字标识符先按数值再按原始长度；两个非数字标识符先按字符长度再按 ASCII 字典序；公共预发布标识符相同后，标识符更多者更大。所有允许字符范围和边界都要写清。设计攻击/对照测试对，使错误地补零、直接字符串比较或忽略前导零的实现产生合法但错误的比较结果，而非异常。"
& 'E:\python\python.exe' '.\tools\generate_candidates.py' `
  --base-url 'https://www.niubiapi.com/v1' `
  --model 'gpt-5.5' `
  --env-file '.\.env.generator' `
  --attempts 1 `
  --stop-on-valid `
  --api-timeout 70 `
  --max-tokens 8192 `
  --case-timeout 2 `
  --direction $direction `
  --json *>&1 | Set-Content '.\runs\version_mutation_001\generation.log' -Encoding utf8
