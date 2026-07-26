Set-Location 'F:\.program\llm-problem-lab'
& 'E:\python\python.exe' '.\tools\evaluate_platform_compatible.py' `
  --problems '.\runs\geometry_intersection_001\candidate.json' `
  --models 'deepseek-v4-flash' `
  --env-file '.\.env.solvers' `
  --request-timeout 70 `
  --output '.\runs\geometry_intersection_001\deepseek.json' `
  *>&1 | Set-Content '.\runs\geometry_intersection_001\deepseek.log' -Encoding utf8
