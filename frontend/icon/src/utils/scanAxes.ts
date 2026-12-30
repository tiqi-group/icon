import type {
  ExperimentMetadata,
  ParameterValueType,
} from "../types/ExperimentMetadata";
import { isGlobalNamespace } from "./experimentUtils";
import type { JobListItem } from "../types/JobListItem";
import type { ScanParameter } from "../types/ScanParameter";

/** Classify the submitted plan, even when a live or truncated view shows one value. */
export function splitScanParameters(parameters: readonly ScanParameter[] = []) {
  const axes: ScanParameter[] = [];
  const fixed: ScanParameter[] = [];
  for (const parameter of parameters) {
    if (!parameter.realtime && parameter.scan_values.length === 1) {
      fixed.push(parameter);
    } else {
      axes.push(parameter);
    }
  }
  return { axes, fixed };
}

/** Live device points qualify the saved variable ID with the device name. */
export function scanParameterKey(parameter: ScanParameter): string {
  return parameter.device
    ? `Device(${parameter.device.name}) ${parameter.variable_id}`
    : parameter.device_id != null
      ? `Device(${parameter.device_id}) ${parameter.variable_id}`
      : parameter.variable_id;
}

export function scanLabel(
  job: Pick<JobListItem, "num_scan_parameters" | "num_scan_axes">,
) {
  const dimensions = job.num_scan_axes ?? job.num_scan_parameters;
  if (dimensions > 0) return `${dimensions}D scan`;
  return job.num_scan_parameters > 0 ? "fixed settings" : "continuous scan";
}

/** Use the same namespace rule as the parameter editor and pre-processing worker. */
export function isGlobalSetting(parameter: ScanParameter) {
  if (parameter.device || parameter.device_id != null) return false;
  const match = parameter.variable_id.match(
    /(?:^|\s)namespace=(?:'([^']*)'|"([^"]*)")/,
  );
  return isGlobalNamespace(match?.[1] ?? match?.[2] ?? "");
}

/** Match the saved ID, never just the display name. Retain unmatched settings
 * so an older job remains readable when its experiment metadata changes. */
export function groupFixedSettings(
  fixed: readonly ScanParameter[],
  parameters: ExperimentMetadata["parameters"] = {},
) {
  const localValues = new Map<string, ParameterValueType>();
  const separate: ScanParameter[] = [];
  const groups = Object.values(parameters);
  for (const parameter of fixed) {
    const key = parameter.variable_id;
    if (
      !parameter.device &&
      parameter.device_id == null &&
      !isGlobalSetting(parameter) &&
      groups.some((group) => Object.hasOwn(group, key))
    ) {
      localValues.set(key, parameter.scan_values[0]);
    } else {
      separate.push(parameter);
    }
  }
  return { localValues, separate };
}
