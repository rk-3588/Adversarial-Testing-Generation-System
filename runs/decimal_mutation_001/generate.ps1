Set-Location 'F:\.program\llm-problem-lab'
$direction = "基于已验证的全角负号遗漏弱点，构造一道小规模、业务外壳不同的结算函数题。允许使用 decimal.Decimal；不要禁止标准库。输入最多十条记录，每条含两个数值字符串。仅允许的脏格式应明确且有限：全角数字、全角正负号、全角小数点、ASCII 千位分隔符以及 U+200B；要求先 NFKC 规范化、删除 U+200B 和分隔符，再做精确十进制计算。每条乘积必须 ROUND_HALF_UP 保留4位，累加后同规则保留2位。设计攻击测试让错误地删除全角负号的实现返回一个看似合法但符号相反的数值，而不是抛异常；同时设计输出不同的对照测试。题面必须明确每条规则，避免要求从样例推断。"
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
  --json *>&1 | Set-Content '.\runs\decimal_mutation_001\generation.log' -Encoding utf8
