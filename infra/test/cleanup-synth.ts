import { readdirSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// Every `new App()` in a test synthesizes into a fresh <tmp>/cdk.outXXXX with full Lambda bundles (~80 MB).
// Remove the ones this run created so repeated test runs do not fill /tmp.
export default function setup(): () => void {
  const started = Date.now();
  return () => {
    for (const name of readdirSync(tmpdir())) {
      if (!name.startsWith("cdk.out")) continue;
      const dir = join(tmpdir(), name);
      try {
        if (statSync(dir).mtimeMs >= started) rmSync(dir, { recursive: true, force: true });
      } catch {
        // Already gone or not ours: leave it.
      }
    }
  };
}
