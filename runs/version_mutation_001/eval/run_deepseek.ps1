Set-Location 'F:\.program\llm-problem-lab'
& 'E:\python\python.exe' '.\tools\evaluate_platform_compatible.py' `
  --problems '.\candidates\priority_label_nonstandard_compare.json' `
  --models 'deepseek-v4-flash' `
  --env-file '.\.env.solvers' `
  --request-timeout 70 `
  --output '.\runs\version_mutation_001\eval\deepseek-direct.json' `
  *>&1 | Set-Content '.\runs\version_mutation_001\eval\deepseek.log' -Encoding utf8
