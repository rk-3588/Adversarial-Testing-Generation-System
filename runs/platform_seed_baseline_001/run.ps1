Set-Location 'F:\.program\llm-problem-lab'
& 'E:\python\python.exe' '.\tools\evaluate_platform_compatible.py' `
  --problems `
    '.\platform_seeds\pb_5753ed871bfa.json' `
    '.\platform_seeds\pb_e5556192bd1a.json' `
    '.\platform_seeds\pb_bd01c1d2de48.json' `
    '.\platform_seeds\pb_aafed9337bf3.json' `
    '.\platform_seeds\pb_5b5efd934389.json' `
  --models 'deepseek-v4-flash,qwen3.7-plus,qwen-coder-turbo,glm-5.2,kimi-k2.7-code' `
  --env-file '.\.env.solvers' `
  --request-timeout 70 `
  --case-timeout 2 `
  --wall-timeout 10 `
  --output '.\runs\platform_seed_baseline_001\results.json' `
  *>&1 | Set-Content '.\runs\platform_seed_baseline_001\console.log' -Encoding utf8
