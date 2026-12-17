import type { CaseTrace } from "@garmahat/shared";

/** Engine / model / latency only. The transcript text is never rendered here. */
export function triageRows(raw: string | null): [string, string][] {
  if (!raw) return [];
  try {
    const v = JSON.parse(raw) as Record<string, unknown>;
    const pick = (...keys: string[]) => keys.map((k) => v[k]).find((x) => x != null);
    const latency = pick("latencyMs", "latency_ms", "latency");
    return ([
      ["Engine", pick("engine")],
      ["Model", pick("modelId", "model_id")],
      ["Latency", latency == null ? null : typeof latency === "number" ? `${latency} ms` : String(latency)],
    ] as [string, unknown][]).filter(([, x]) => x != null).map(([k, x]) => [k, String(x)]);
  } catch {
    return [];
  }
}

const EXT = { target: "_blank", rel: "noopener noreferrer" } as const;

export function TracePanel({ trace }: { trace: CaseTrace | null | undefined }) {
  const rows = triageRows(trace?.triageRecord ?? null);
  return (
    <section className="gm-panel" aria-labelledby="trace-h">
      <h2 id="trace-h" className="gm-sr-only">Case trace</h2>
      <details className="gm-trace">
        <summary>Case trace</summary>
        {!trace ? <p className="gm-empty">Trace not available yet.</p> : (
          <>
            <ul className="gm-trace-links">
              {trace.executionConsoleUrl && <li><a href={trace.executionConsoleUrl} {...EXT}>Step Functions execution</a></li>}
              <li><a href={trace.logsInsightsUrl} {...EXT}>CloudWatch Logs Insights (this case)</a></li>
              {trace.transcriptUrl && <li><a href={trace.transcriptUrl} {...EXT}>Transcript</a></li>}
            </ul>
            {rows.length > 0 && (
              <table className="gm-table">
                <caption className="gm-meta">Triage record</caption>
                <tbody>{rows.map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td>{v}</td></tr>)}</tbody>
              </table>
            )}
          </>
        )}
      </details>
    </section>
  );
}
