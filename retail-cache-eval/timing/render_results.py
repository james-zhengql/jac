"""Build the timing summary and paper-ready LaTeX from completed replays."""
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
POLICIES = {
    "off": "No cache",
    "clear_on_write": "Clear-on-write",
    "dependency_aware": "Dependency-aware",
    "cross_task_catalog": "Shared catalog",
}
trials = [json.loads((ROOT / f"trial-{i}.json").read_text()) for i in range(1, 4)]
summary = {}
for key in POLICIES:
    rows = [trial["totals"][key] for trial in trials]
    assert all(len(trial["tasks"]) == 114 for trial in trials)
    assert all(row["trace_mismatches"] == row["tasks_different_from_uncached"] == 0 for row in rows)
    assert len({(row["backend_calls"], row["hits"]) for row in rows}) == 1
    samples = [row["dispatch_ns"] / 1e6 for row in rows]
    summary[key] = {
        "backend_calls": rows[0]["backend_calls"],
        "hits": rows[0]["hits"],
        "samples_ms": samples,
        "median_ms": statistics.median(samples),
        "min_ms": min(samples),
        "max_ms": max(samples),
    }

baseline = summary["off"]
calls = baseline["backend_calls"]
time_rows = []
call_rows = []
for key, label in POLICIES.items():
    row = summary[key]
    row["backend_reduction_pct"] = 100 * (calls - row["backend_calls"]) / calls
    row["dispatch_ratio"] = row["median_ms"] / baseline["median_ms"]
    call_rows.append(
        f'{label} & {row["backend_calls"]} & {row["hits"]} & '
        f'{row["backend_reduction_pct"]:.1f}\\% ' + r"\\"
    )
    time_rows.append(
        f'{label} & {row["median_ms"]:.1f} & '
        f'{row["min_ms"]:.1f}--{row["max_ms"]:.1f} ' + r"\\"
    )

text = r"""
% Requires \usepackage{booktabs} in the document preamble.
\subsection{$\tau$-bench Retail Workload}
\label{sec:tau-retail-workload}

We evaluated tool caching on 114 retail tasks from $\tau$-bench. The
tasks involve customer identification, product and order lookups, and
operations such as returns, exchanges, and order modifications. Each
task starts from the database state specified by the benchmark. We
collected one tool-call trace per task using the $\tau$-bench reference
agent with GPT-5.4 and a simulated customer with GPT-4o-mini.

We replayed the recorded calls through the Jac/byLLM runtime cache while
retaining the original Python retail tools for backend execution. The
adapter supplies read and write dependencies for those tools. An order
lookup, for example, depends on the requested order ID. A write to that
order can invalidate its cached lookup while preserving cached lookups
for other orders. In the shared-catalog condition, catalog reads can
reuse results across tasks when the catalog contents match. Customer
and order entries are scoped to the current task.

\subsection{$\tau$-bench Retail Results}
\label{sec:tau-retail-results}

We evaluated four policies on the same ordered tool-call traces: no
cache, clear-on-write, dependency-aware caching within a task, and
dependency-aware caching with a shared catalog. All policies returned
identical tool replies and final database states.

\begin{table}[t]
  \centering
  \caption{Backend executions across 114 retail tasks. Reduction is
    relative to the uncached replay.}
  \label{tab:tau-retail-backend-calls}
  \begin{tabular}{lrrr}
    \toprule
    Policy & Calls & Hits & Reduction \\
    \midrule
__CALL_ROWS__
    \bottomrule
  \end{tabular}
\end{table}

Table~\ref{tab:tau-retail-backend-calls} shows that within-task
dependency tracking saved five additional backend executions compared
with clear-on-write. In one task, the agent looked up an order, made a
return on a different order, and then looked up the first order again.
Dependency-aware caching retained the first lookup. In another task,
editing the same order changed its line items, payment history, and
status. The next lookup fetched the updated result. Sharing catalog
entries saved 61 additional executions across tasks, for a total
reduction of 70 of 743 executions (9.4\%).

\begin{table}[t]
  \centering
  \caption{Summed tool dispatch time per complete retail replay,
    measured over three runs per policy on the local backend.
    Times are in milliseconds.}
  \label{tab:tau-retail-dispatch-time}
  \begin{tabular}{lrr}
    \toprule
    Policy & Median & Min--max \\
    \midrule
__TIME_ROWS__
    \bottomrule
  \end{tabular}
\end{table}

Table~\ref{tab:tau-retail-dispatch-time} reports the sum of per-call wall
times over all 114 tasks. The measurement includes dispatch, backend
execution on misses, and, where enabled, the Jac subprocess round trip
and catalog hashing. It excludes model calls, task initialization, cache
reset, grading, and report generation. The shared-catalog condition
reduced backend executions but took __RATIO__$\times$ the median dispatch
time of the uncached replay. The local Python backend makes these
lookups inexpensive relative to the adapter and cache overhead. These
measurements characterize this implementation on the local replay.
"""
text = (
    text.lstrip()
    .replace("__CALL_ROWS__", "\n".join("    " + row for row in call_rows))
    .replace("__TIME_ROWS__", "\n".join("    " + row for row in time_rows))
    .replace("__RATIO__", f'{summary["cross_task_catalog"]["dispatch_ratio"]:.2f}')
)
(ROOT / "tau-retail-evaluation.tex").write_text(text, encoding="utf-8")
(ROOT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps(summary, indent=2))
