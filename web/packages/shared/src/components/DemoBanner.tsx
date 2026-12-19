/** Visible whenever an app runs on mocks (rule 9: label simulated things). */
export function DemoBanner({ children = "Demo build · mock data, nothing is sent to real people" }: { children?: string }) {
  return <div className="gm-banner gm-block gm-block-purple" role="status">{children}</div>;
}
