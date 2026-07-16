const { spawnSync } = require('child_process');
const path = require('path');

function summarizeCase(testCase) {
  if (testCase.result === 'passed') {
    return `${testCase.id}: passed`;
  }
  if (testCase.result === 'failed') {
    return `${testCase.id}: expected ${JSON.stringify(testCase.expected)} got ${JSON.stringify(testCase.actual)}`;
  }
  return `${testCase.id}: ${testCase.error_type || 'error'} ${testCase.error || ''}`.trim();
}

module.exports = (output, context) => {
  const problemPath = context.config.problemPath;
  const timeout = String(context.config.timeout || 2);
  const wallTimeout = Number(context.config.wallTimeout || 60);
  const python = context.config.python || process.env.PYTHON || 'python';

  const args = [
    path.join(__dirname, '..', 'tools', 'judge_problem.py'),
    '--problem',
    path.resolve(path.join(__dirname, '..'), problemPath),
    '--timeout',
    timeout,
    '--wall-timeout',
    String(wallTimeout),
    '--json',
  ];

  // spawnSync timeout: wallTimeout + 5s buffer so Python can produce a
  // clean wall_timeout report before Node forcibly kills the process.
  const child = spawnSync(python, args, {
    input: String(output || ''),
    encoding: 'utf8',
    maxBuffer: 1024 * 1024 * 8,
    timeout: (wallTimeout + 5) * 1000,
  });

  if (child.error) {
    const isNodeTimeout = child.error.code === 'ETIMEDOUT' || String(child.error.message).includes('timed out');
    return {
      pass: false,
      score: 0,
      reason: isNodeTimeout
        ? `solve timed out after ${wallTimeout}s (process killed)`
        : `judge process failed: ${child.error.message}`,
      componentResults: [
        { pass: false, score: 0, reason: isNodeTimeout ? `wall-timeout ${wallTimeout}s` : child.error.message },
      ],
    };
  }

  let report;
  try {
    report = JSON.parse(child.stdout || '{}');
  } catch (error) {
    return {
      pass: false,
      score: 0,
      reason: `judge returned non-JSON output. exit=${child.status}; stderr=${child.stderr}; stdout=${child.stdout}`,
    };
  }

  const summary = report.summary || {};
  const total = summary.total || 0;
  const passed = summary.passed || 0;
  const score = total ? passed / total : 0;
  const forbidden = report.uses_forbidden || [];
  const wallTimeoutHit = Boolean(report.wall_timeout_hit);
  const badCases = (report.cases || []).filter((item) => item.result !== 'passed');
  const caseSummary = badCases.slice(0, 4).map(summarizeCase).join('; ');
  const forbiddenSummary = forbidden.length ? ` forbidden: ${forbidden.join(', ')}.` : '';
  const wallSummary = wallTimeoutHit ? ` wall-timeout: exceeded ${wallTimeout}s.` : '';
  const fingerprint = report.failure_signature
    ? ` [judge-fingerprint:${JSON.stringify({
      shape: report.failure_shape || '',
      exact: report.failure_signature,
      failed: report.failed_case_ids || [],
    })}]`
    : '';

  return {
    pass: Boolean(report.passed),
    score,
    reason: report.passed
      ? `passed ${passed}/${total}`
      : `failed ${passed}/${total}.${forbiddenSummary}${wallSummary}${caseSummary ? ` ${caseSummary}` : ''}${fingerprint}`,
    componentResults: [
      {
        pass: Boolean(report.valid_extraction),
        score: report.valid_extraction ? 1 : 0,
        reason: report.extraction_error || 'function extracted',
      },
      {
        pass: !wallTimeoutHit,
        score: wallTimeoutHit ? 0 : 1,
        reason: wallTimeoutHit ? `wall-timeout exceeded ${wallTimeout}s` : `completed within ${wallTimeout}s`,
      },
      {
        pass: forbidden.length === 0,
        score: forbidden.length === 0 ? 1 : 0,
        reason: forbidden.length === 0 ? 'no forbidden patterns' : `forbidden patterns: ${forbidden.join(', ')}`,
      },
      {
        pass: passed === total,
        score,
        reason: `test cases passed ${passed}/${total}`,
      },
    ],
  };
};
