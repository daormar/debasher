// The expansion of the fanout families of a process for "Show inputs and
// outputs" (see "Inspecting a process" in doc/design_doc_webui.md).

import { getFanoutBaseLabel, isFanoutOption } from "./option";
import type { FanoutFamily, ProgramOption } from "./option";

// Above this many indices, listing the family inline stops being
// reasonable, past it, the family gets a single row in ProcessIOModal
// that shows one index at a time instead.
const MAX_FANOUT_INLINE = 10;

// The number of options "<base>0", "<base>1", ... in `resolvedValues`,
// counted up to the first missing index.
function countIndexedOptions(base: string, resolvedValues: Record<string, string>): number {
  let count = 0;
  while (`${base}${count}` in resolvedValues) {
    count++;
  }
  return count;
}

// On a "standard"-mode process, a fanout/fanin option's label (e.g.
// "-outf-ith", "-ind-ith", see isFanoutOption) is only a template: the
// process actually runs with one concrete option per index ("-outf0",
// "-outf1", ..., "-ind0", "-ind1", ...), as many as its
// countSourceOptionId sibling's value (e.g. "-w") or, without one, as many
// as the task received (see countIndexedOptions). Splits each template into either its
// expanded indexed rows (looked up in resolvedValues the same way as
// any other option) when there are few enough, or a FanoutFamily for
// ProcessIOModal to render as a single row that shows one index at a
// time.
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
    const countValue = countSource
      ? resolvedValues[countSource.label] ?? countSource.value
      : option.countSourceOptionId
        ? undefined
        : String(countIndexedOptions(base, resolvedValues));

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
