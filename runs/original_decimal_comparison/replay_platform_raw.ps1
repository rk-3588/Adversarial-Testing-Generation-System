Set-Location 'F:\.program\llm-problem-lab'
& 'E:\python\python.exe' '.\tools\replay_platform_request.py' `
  --state 'F:\.program\7.1.10\codesetarena-student-local-v7.1.10-linux-amd64\data\student-state.json' `
  --problem-id 'pb_bd01c1d2de48' `
  --run-id 'run_204cf121941e' `
  --env-file '.\.env.solvers' `
  --timeout 70 `
  --output '.\runs\original_decimal_comparison\platform-raw-replay.json'
