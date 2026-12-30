import type { ScanParameter } from "../../src/types/ScanParameter";
import {
  buildResultChannelChartSeries,
  buildTimeChartSeries,
} from "../../src/utils/buildResultChannelChartSeries";
import {
  fittingAxis,
  fitUpdateParameterId,
  resultAxes,
  resultIndices,
} from "../../src/utils/resultAxes";
import { splitScanParameters } from "../../src/utils/scanAxes";

const fixed: ScanParameter = {
  id: 1,
  job_id: 1,
  variable_id: "offset",
  name: "Offset",
  realtime: false,
  scan_values: [42],
};
const sweep = {
  ...fixed,
  id: 2,
  name: "Frequency",
  variable_id: "freq",
  scan_values: [30, 10, 20],
};
const time = { ...fixed, id: 3, realtime: true, variable_id: "Real Time" };

describe("result channels", () => {
  it("joins a window of sparse readings to the selected axis before sorting by x", () => {
    const plan = [fixed, sweep];
    const { axes } = splitScanParameters(plan);
    const [axis] = resultAxes(axes, plan, {
      offset: { 5: 42, 6: 42, 7: 42, 8: 42 },
      freq: { 5: 20, 6: 30, 7: 10, 8: 20 },
    });
    const channels = { a: { 5: 1, 6: 2, 7: 3 }, b: { 6: 4, 8: 5 } };
    const indices = resultIndices(channels, ["a", "b"]);
    const series = buildResultChannelChartSeries(
      axis,
      indices,
      Object.entries(channels).map(([name, data]) => ({ name, data })),
      3,
      true,
      3,
    );
    const data = [
      [10, 3, NaN],
      [20, NaN, 5],
      [30, 2, 4],
    ];
    expect(series).toMatchObject([
      { name: "a", data },
      { name: "b", data },
    ]);
  });

  it("keeps repetition numbers and averages aligned across a truncated prefix", () => {
    const [axis] = resultAxes([sweep], [sweep], {
      freq: { 2: 20, 3: 30, 4: 10, 5: 20 },
    });
    const series = buildResultChannelChartSeries(
      axis,
      [2, 3, 4, 5],
      [{ name: "a", data: { 2: 2, 3: 3, 4: 4, 5: 6 } }],
      2,
      true,
      10,
    );
    expect(series).toMatchObject([
      {
        name: "a",
        data: [
          [10, 4],
          [20, 4],
          [30, 3],
        ],
      },
      {
        name: "a (rep 1)",
        data: [
          [10, NaN],
          [20, 2],
          [30, NaN],
        ],
      },
      {
        name: "a (rep 2)",
        data: [
          [10, 4],
          [20, 6],
          [30, 3],
        ],
      },
    ]);
  });

  it("keeps one observed point on its planned sweep and skips unmatched readings", () => {
    const [axis] = resultAxes([sweep], [fixed, sweep], {
      offset: { 0: 42, 1: 42 },
      freq: { 1: 10 },
    });
    expect(
      buildResultChannelChartSeries(
        axis,
        [0, 1],
        [{ name: "a", data: { 0: 9, 1: 4 } }],
        1,
        false,
        null,
      ),
    ).toMatchObject([{ showSymbol: true, data: [[10, 4]] }]);
  });

  it("makes a lone time sample visible and matches it by acquisition index", () => {
    const last = "2026-01-01T10:00:01Z";
    const { series, times } = buildTimeChartSeries(
      { 8: "2026-01-01T10:00:00Z", 9: last },
      [8, 9],
      [{ name: "a", data: { 8: 8, 9: 9 } }],
      1,
    );
    expect(times).toEqual([last]);
    expect(series).toMatchObject([{ showSymbol: true, data: [[last, 9]] }]);
  });
});

describe("axis identity and fitting", () => {
  const device = { ...sweep, device: { id: 1, name: "Source" } };
  it("combines unambiguous bare and qualified points, preferring qualified values", () => {
    const [axis] = resultAxes([device], [device], {
      freq: { 0: 30, 1: 1 },
      "Device(Source) freq": { 1: 10 },
    });
    expect(axis.observed).toEqual({ 0: 30, 1: 10 });
  });

  it("does not attribute a fixed database value to a device with the same ID", () => {
    const plan = [{ ...fixed, variable_id: "freq" }, device];
    const [axis] = resultAxes([device], plan, {
      freq: { 0: 42, 1: 42 },
      "Device(Source) freq": { 1: 10 },
    });
    expect(axis.observed).toEqual({ 1: 10 });
    expect(fitUpdateParameterId(device)).toBeUndefined();
    expect(fitUpdateParameterId({ ...sweep, device_id: 1 })).toBeUndefined();
  });

  it("does not plot a fixed device value under a database axis with the same ID", () => {
    const plan = [{ ...device, scan_values: [42] }, sweep];
    const [axis] = resultAxes([sweep], plan, { freq: { 0: 42, 1: 42 } });
    expect(axis.observed).toEqual({});
  });

  it("offers fits only for an ordinary numeric 1D plan and targets that axis", () => {
    const { axes } = splitScanParameters([fixed, sweep]);
    expect(fittingAxis(axes)).toBe(sweep);
    expect(fitUpdateParameterId(sweep)).toBe("freq");
    expect(fittingAxis([])).toBeUndefined();
    expect(fittingAxis([time])).toBeUndefined();
    expect(fittingAxis([sweep, time])).toBeUndefined();
    expect(fittingAxis([sweep, device])).toBeUndefined();
  });
});
