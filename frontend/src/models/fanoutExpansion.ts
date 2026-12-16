// The expansion of the fanout families of a process for "Show inputs and
// outputs" (see "Inspecting a process" in doc/design_doc_webui.md).

import { getFanoutBaseLabel, isFanoutOption } from "./option";
import type { FanoutFamily, ProgramOption } from "./option";

// Above this many indices, listing the family inline stops being
// reasonable, past it, the family gets a single row in ProcessIOModal
// that shows one index at a time instead.
const MAX_FANOUT_INLINE = 10;

// Takes a base and the values of the options of a task by label; returns how
// many options "<base>0", "<base>1", ... there are, up to the first index
// missing.
function countIndexedOptions(base: string, resolvedValues: Record<string, string>): number {
  let count = 0;
  while (`${base}${count}` in resolvedValues) {
    count++;
  }
  return count;
}

// Takes the options of a "standard" process and the value that a task was given
// for each option, by label; returns the options with each fanout family
// expanded into one row per member ("-outf0", "-outf1", ...), and apart, the
// families too large to list, which "Show inputs and outputs" shows as one row.
// A family whose count is unknown keeps its template row.
export function expandFanoutOptions(
  options: ProgramOption[],
  resolvedValues: Record<string, string>
): { options: ProgramOption[]; families: FanoutFamily[] } {

  const byId = new Map(options.map(o => [o.id, o]));
  const families: FanoutFamily[] = [];

  const expanded = options.flatMap(option => {

    if (!isFanoutOption(option.label)) {
      return [option];
    }

    const countSource = option.countSourceOptionId
      ? byId.get(option.countSourceOptionId)
      : undefined;

    const base = getFanoutBaseLabel(option.label);

    // Without a count source option, the family counts the tasks of
    // another process, a number that the task does not receive: the
    // options of the family that the task received count it instead
    let countValue: string | undefined;
    if (countSource) {
      countValue = resolvedValues[countSource.label] ?? countSource.value;
    } else if (!option.countSourceOptionId) {
      countValue = String(countIndexedOptions(base, resolvedValues));
    }

    const count = countValue !== undefined ? Number(countValue) : NaN;

    // Count unknown/unresolved (e.g. the program hasn't run yet, or
    // its count-source option couldn't be found), show the template
    // row as-is rather than silently dropping the option.
    if (!Number.isInteger(count) || count <= 0) {
      return [option];
    }

    if (count > MAX_FANOUT_INLINE) {
      families.push({ option, baseLabel: base, count });
      return [];
    }

    return Array.from({ length: count }, (_, i) => ({
      ...option,
      id: `${option.id}:${i}`,
      label: `${base}${i}`,
    }));

  });

  return { options: expanded, families };

}
