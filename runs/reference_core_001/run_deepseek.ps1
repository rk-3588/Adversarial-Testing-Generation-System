Set-Location 'F:\.program\llm-problem-lab'
& 'E:\python\python.exe' '.\tools\evaluate_platform_compatible.py' `
  --problems '.\runs\reference_core_001\candidate.json' `
  --models 'kimi-k2.7-code' `
  --env-file '.\.env.solvers' `
  --request-timeout 70 `
  --output '.\runs\reference_core_001\kimi.json' `
  *>&1 | Set-Content '.\runs\reference_core_001\deepseek.log' -Encoding utf8
