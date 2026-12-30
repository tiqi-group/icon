import { renderToStaticMarkup } from "react-dom/server";
import { FixedScanSettings } from "../../src/components/jobView/FixedScanSettings";
import { ParameterDisplayGroupsContext } from "../../src/contexts/ParameterDisplayGroupsContext";
import { jobToListItem } from "../../src/contexts/JobsContext";
import { JobStatus } from "../../src/types/enums";
import type { ScanParameter } from "../../src/types/ScanParameter";
import {
  groupFixedSettings,
  scanLabel,
  splitScanParameters,
} from "../../src/utils/scanAxes";

function scan(id: number, values: number[], realtime = false): ScanParameter {
  return {
    id,
    job_id: 10,
    variable_id: `id-${id}`,
    name: `Parameter ${id}`,
    scan_values: values,
    realtime,
  };
}

test("only ordinary, single-entry lists are fixed settings", () => {
  const time = scan(1, [], true);
  const setting = scan(2, [0]);
  const repeated = scan(3, [4, 4]);
  const finiteTime = scan(4, [1], true);
  const sweep = scan(5, [3, 1, 2]);
  const plan = Object.freeze([time, setting, repeated, finiteTime, sweep]);
  expect(splitScanParameters(plan)).toEqual({
    axes: [time, repeated, finiteTime, sweep],
    fixed: [setting],
  });
});

test("new jobs and saved summaries use the axis count and keep the raw count", () => {
  const item = jobToListItem({
    id: 10,
    created: "2025-01-01",
    experiment_source: { id: 1, experiment_id: "demo.Experiment (Demo)" },
    experiment_source_id: 1,
    status: JobStatus.SUBMITTED,
    debug_mode: false,
    auto_calibration: false,
    priority: 1,
    local_parameters_timestamp: "2025-01-01",
    repetitions: 1,
    scan_parameters: [scan(1, [0]), scan(2, [1, 2, 3]), scan(3, [5])],
  });
  expect(item).toMatchObject({ num_scan_parameters: 3, num_scan_axes: 1 });
  expect(scanLabel(item)).toBe("1D scan");
  expect(scanLabel({ num_scan_parameters: 4, num_scan_axes: 2 })).toBe("2D scan");
  expect(scanLabel({ num_scan_parameters: 2, num_scan_axes: 0 })).toBe(
    "fixed settings",
  );
  expect(scanLabel({ num_scan_parameters: 0 })).toBe("continuous scan");
  expect(scanLabel({ num_scan_parameters: 2 })).toBe("2D scan");
});

const power = {
  display_name: "Power",
  default_value: 90,
  unit: "mW",
  min_value: 0,
  max_value: 100,
};
const globalPower = {
  ...scan(1, [0]),
  name: "Power",
  variable_id:
    "namespace='example.globals.settings' parameter_group='Readout' name='Power'",
};

test("place only matching local settings in the experiment groups", () => {
  const local = { ...scan(2, [0]), name: "Power" };
  const device = { ...scan(3, [7]), name: "Power", device: { id: 1, name: "Source" } };
  const removed = { ...scan(4, [6]), name: "Power" };
  const fixed = [globalPower, local, device, removed];
  const groups = {
    Readout: {
      [local.variable_id]: power,
      [globalPower.variable_id]: power,
      [device.variable_id]: power,
    },
  };
  const { localValues, separate } = groupFixedSettings(fixed, groups);
  expect([...localValues]).toEqual([[local.variable_id, 0]]);
  expect(separate).toEqual([globalPower, device, removed]);
  expect(groupFixedSettings(fixed).separate).toEqual(fixed);
});

test("show global settings with their group and unit, never their current default", () => {
  const html = renderToStaticMarkup(
    <ParameterDisplayGroupsContext.Provider
      value={{
        parameterDisplayGroups: {
          "example.globals.settings (Readout)": { [globalPower.variable_id]: power },
        },
        parameterNamespaceToDisplayGroups: {},
      }}
    >
      <FixedScanSettings fixed={[globalPower]} />
    </ParameterDisplayGroupsContext.Provider>,
  );
  expect(html).toContain("Fixed global settings (1)");
  expect(html).toContain(">Readout<");
  expect(html).toContain(">0 mW<");
  expect(html).not.toContain("90 mW");
  expect(renderToStaticMarkup(<FixedScanSettings fixed={[]} />)).toBe("");
});
