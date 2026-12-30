import type { ExperimentData, ReadoutSequences } from "../types/ExperimentData";
import type { ScanParameter } from "../types/ScanParameter";
import { scanParameterKey } from "./scanAxes";

type Observations = ExperimentData["scan_parameters"];
export interface ResultAxis extends ScanParameter {
  observed: Observations[string];
}

/** A fit requires one ordinary numeric axis in the submitted plan. */
export function fittingAxis(axes: ScanParameter[]) {
  const [axis] = axes;
  return axes.length === 1 &&
    !axis.realtime &&
    axis.scan_values.length > 1 &&
    axis.scan_values.every(Number.isFinite)
    ? axis
    : undefined;
}

/** The update RPC writes a database parameter by ID and cannot address a device. */
export function fitUpdateParameterId(axis: ScanParameter) {
  return axis.device_id != null || axis.device ? undefined : axis.variable_id;
}

/** A bare device variable ID is unambiguous only if no other parameter in the
 * submitted plan (including fixed settings) uses it. */
export function resultAxes(
  axes: ScanParameter[],
  plan: ScanParameter[],
  observations: Observations,
): ResultAxis[] {
  const claims = new Map<string, number>();
  for (const parameter of plan) {
    if (parameter.realtime) continue;
    for (const key of new Set([parameter.variable_id, scanParameterKey(parameter)])) {
      claims.set(key, (claims.get(key) ?? 0) + 1);
    }
  }
  const column = (key: string) =>
    key !== "timestamp" && claims.get(key) === 1 && Object.hasOwn(observations, key)
      ? observations[key]
      : undefined;
  return axes.map((axis) => {
    if (axis.realtime) return { ...axis, observed: observations.timestamp ?? {} };
    const bare = column(axis.variable_id);
    const qualified = axis.device ? column(scanParameterKey(axis)) : undefined;
    const observed =
      bare && qualified ? { ...bare, ...qualified } : (qualified ?? bare ?? {});
    return { ...axis, observed };
  });
}

/** Keep acquisition indices, including gaps and truncated prefixes. */
export function resultIndices(
  channels: ReadoutSequences["result_channels"],
  names: string[],
) {
  const indices = new Set<number>();
  for (const name of names) {
    for (const key of Object.keys(channels[name] ?? {})) indices.add(Number(key));
  }
  return Array.from(indices).sort((a, b) => a - b);
}
