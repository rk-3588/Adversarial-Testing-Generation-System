Set-Location 'F:\.program\llm-problem-lab'
& 'E:\python\python.exe' '.\tools\mine_counterexamples.py' `
  --problem '.\rejects\passed_by_deepseek\priority_label_nonstandard_compare.json' `
  --eval-report '.\runs\version_mutation_001\eval\deepseek-direct.json' `
  --solver-model 'deepseek-v4-flash' `
  --test-model 'gpt-5.5' `
  --base-url 'https://www.niubiapi.com/v1' `
  --env-file '.\.env.generator' `
  --count 24 `
  --api-timeout 70 `
  --output '.\runs\version_mutation_001\counterexamples.json' `
  *>&1 | Set-Content '.\runs\version_mutation_001\counterexamples.log' -Encoding utf8
