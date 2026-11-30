import { build2DHeatmapData } from "../../src/utils/build2DHeatmapData";

const ts = (s: number) => `2026-11-24T10:00:${String(s).padStart(2, "0")}Z`;

const ordinary = (scanValues: number[]) => ({ realtime: false, scanValues });
const realtime = { realtime: true, scanValues: [] };

describe("build2DHeatmapData", () => {
  it("labels each sweep with the timestamp of its first point (realtime y)", () => {
    // 3 x values, two complete sweeps; a pause between the sweeps
    const timestamps = [ts(0), ts(1), ts(2), ts(30), ts(31), ts(32)];
    const { points, sweepLabels } = build2DHeatmapData(
      ordinary([1, 2, 3]),
      realtime,
      6,
      timestamps,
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
    const { points, sweepLabels } = build2DHeatmapData(realtime, ordinary([7, 8]), 3, [
      ts(0),
      ts(1),
      ts(5),
    ]);

    expect(sweepLabels).toEqual([ts(0), ts(5)]);
    expect(points.map((p) => [p.x, p.y, p.timestamp])).toEqual([
      [ts(0), "7", ts(0)],
      [ts(0), "8", ts(1)],
      [ts(5), "7", ts(5)],
    ]);
  });

  it("builds the full grid when no axis is realtime", () => {
    const { points, sweepLabels } = build2DHeatmapData(
      ordinary([1, 2]),
      ordinary([3, 4]),
      4,
      [],
    );

    expect(sweepLabels).toEqual([]);
    expect(points.map((p) => [p.index, p.x, p.y])).toEqual([
      [0, "1", "3"],
      [1, "1", "4"],
      [2, "2", "3"],
      [3, "2", "4"],
    ]);
  });
});
