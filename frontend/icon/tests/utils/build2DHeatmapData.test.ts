import { build2DHeatmapData } from "../../src/utils/build2DHeatmapData";

const ts = (s: number) => `2026-11-24T10:00:${String(s).padStart(2, "0")}Z`;

/** Values keyed by acquisition index, as the plot receives them */
const byIndex = <T>(values: T[], firstIndex = 0): Record<string, T> =>
  Object.fromEntries(values.map((value, i) => [firstIndex + i, value]));

const range = (first: number, count: number) =>
  Array.from({ length: count }, (_, i) => first + i);

const ordinary = (scanValues: number[]) => ({ realtime: false, scanValues });
const realtime = { realtime: true, scanValues: [] };

describe("build2DHeatmapData", () => {
  it("labels each sweep with the timestamp of its first point (realtime y)", () => {
    // 3 x values, two complete sweeps; a pause between the sweeps
    const timestamps = [ts(0), ts(1), ts(2), ts(30), ts(31), ts(32)];
    const { points, sweepLabels } = build2DHeatmapData(
      ordinary([1, 2, 3]),
      realtime,
      range(0, 6),
      byIndex(timestamps),
    );

    expect(sweepLabels).toEqual([ts(0), ts(30)]);
    expect(points.map((p) => [p.index, p.x, p.y])).toEqual([
      [0, "1", ts(0)],
      [1, "2", ts(0)],
      [2, "3", ts(0)],
      [3, "1", ts(30)],
      [4, "2", ts(30)],
      [5, "3", ts(30)],
    ]);
    expect(points.map((p) => p.timestamp)).toEqual(timestamps);
  });

  it("handles a realtime x axis and an incomplete last sweep", () => {
    const { points, sweepLabels } = build2DHeatmapData(
      realtime,
      ordinary([7, 8]),
      range(0, 3),
      byIndex([ts(0), ts(1), ts(5)]),
    );

    expect(sweepLabels).toEqual([ts(0), ts(5)]);
    expect(points.map((p) => [p.x, p.y, p.timestamp])).toEqual([
      [ts(0), "7", ts(0)],
      [ts(0), "8", ts(1)],
      [ts(5), "7", ts(5)],
    ]);
  });

  it("places points by acquisition index when the oldest points are not loaded", () => {
    // 3 x values; loading starts at index 4, in the middle of the second sweep
    const { points, sweepLabels } = build2DHeatmapData(
      ordinary([1, 2, 3]),
      realtime,
      range(4, 4),
      byIndex([ts(4), ts(5), ts(30), ts(31)], 4),
    );

    // The second sweep is labelled with its first loaded point
    expect(sweepLabels).toEqual([ts(4), ts(30)]);
    expect(points.map((p) => [p.index, p.x, p.y])).toEqual([
      [4, "2", ts(4)],
      [5, "3", ts(4)],
      [6, "1", ts(30)],
      [7, "2", ts(30)],
    ]);
  });

  it("builds the full grid when no axis is realtime", () => {
    const { points, sweepLabels } = build2DHeatmapData(
      ordinary([1, 2]),
      ordinary([3, 4]),
      range(0, 4),
      {},
    );

    expect(sweepLabels).toEqual([]);
    expect(points.map((p) => [p.index, p.x, p.y])).toEqual([
      [0, "1", "3"],
      [1, "1", "4"],
      [2, "2", "3"],
      [3, "2", "4"],
    ]);
  });

  it("uses the first repetition of each grid point", () => {
    const { points } = build2DHeatmapData(
      ordinary([1, 2]),
      ordinary([3, 4]),
      range(0, 8),
      {},
    );

    expect(points.map((p) => p.index)).toEqual([0, 1, 2, 3]);
  });

  it("uses the first loaded repetition where older points are not loaded", () => {
    // Loading starts at index 2: the first repetition lacks its first x value
    const { points } = build2DHeatmapData(
      ordinary([1, 2]),
      ordinary([3, 4]),
      range(2, 6),
      {},
    );

    expect(points.map((p) => [p.index, p.x, p.y])).toEqual([
      [2, "2", "3"],
      [3, "2", "4"],
      [4, "1", "3"],
      [5, "1", "4"],
    ]);
  });

  it("leaves out grid points that are not loaded", () => {
    const { points } = build2DHeatmapData(
      ordinary([1, 2]),
      ordinary([3, 4]),
      range(2, 2),
      {},
    );

    expect(points.map((p) => [p.x, p.y])).toEqual([
      ["2", "3"],
      ["2", "4"],
    ]);
  });
});
