Set-Location 'F:\.program\llm-problem-lab'
$candidate = Get-Content '.\runs\geometry_intersection_001\candidate.json' -Raw -Encoding utf8 | ConvertFrom-Json
$form = @{
  statement = [string]$candidate.statement
  signature = [string]$candidate.signature
  reference_solution = [string]$candidate.reference_solution
}
for ($i = 0; $i -lt 2; $i++) {
  $test = $candidate.public_tests[$i]
  $form["public_kwargs_$i"] = ConvertTo-Json -InputObject $test.kwargs -Compress -Depth 20
  $form["public_expected_$i"] = ConvertTo-Json -InputObject $test.expected -Compress -Depth 20
}
for ($i = 0; $i -lt 5; $i++) {
  $test = $candidate.hidden_tests[$i]
  $form["author_kwargs_$i"] = ConvertTo-Json -InputObject $test.kwargs -Compress -Depth 20
  $form["author_expected_$i"] = ConvertTo-Json -InputObject $test.expected -Compress -Depth 20
}
$response = Invoke-WebRequest -UseBasicParsing -Method Post -Uri 'http://127.0.0.1:8000/stage1/problems/pb_b9b840f66f5e/validate' -Body $form -MaximumRedirection 0 -SkipHttpErrorCheck
"status=$($response.StatusCode) location=$($response.Headers['Location'])" | Set-Content '.\runs\geometry_intersection_001\platform_push.log' -Encoding utf8
