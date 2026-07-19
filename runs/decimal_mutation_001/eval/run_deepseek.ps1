Set-Location 'F:\.program\llm-problem-lab'
& 'E:\python\python.exe' '.\tools\evaluate_platform_compatible.py' `
  --problems '.\candidates\nfkc_micro_settlement.json' `
  --models 'deepseek-v4-flash' `
  --env-file '.\.env.solvers' `
  --request-timeout 70 `
  --output '.\runs\decimal_mutation_001\eval\deepseek-direct.json' `
  *>&1 | Set-Content '.\runs\decimal_mutation_001\eval\deepseek.log' -Encoding utf8
