import * as echarts from "echarts";
import { installHeatmapRenderingFix } from "../../src/utils/heatmapRendering";

// Jest runs CommonJS. Use the same ECharts instance for the hook and the test.
jest.mock("echarts/core", () => jest.requireActual("echarts"));

// Inspect the real display list before painting. SVG SSR needs no browser or
// canvas shim and uses the same HeatmapView to construct the rectangles.
it("keeps non-progressive heatmap cells in one pass across data updates", () => {
  const chart = echarts.init(null, undefined, {
    renderer: "svg",
    ssr: true,
    width: 400,
    height: 200,
  });
  const cells = () =>
    chart
      .getZr()
      .storage.getDisplayList(true)
      .filter((el) => el instanceof echarts.graphic.Rect);

  try {
    const draw = (progressive: number, values: number[]) => {
      chart.setOption(
        {
          animation: false,
          xAxis: { type: "category", data: ["a", "b"] },
          yAxis: { type: "category", data: ["c"] },
          visualMap: { min: 0, max: 1, show: false },
          series: [
            {
              type: "heatmap",
              progressive,
              data: values.map((value, x) => [x, 0, value]),
            },
          ],
        },
        { notMerge: true },
      );
      return cells().map((cell) => cell.incremental);
    };

    const progressiveCells = draw(400, [0.1, 0.9]);
    installHeatmapRenderingFix();
    expect(draw(0, [0.1])).toEqual([0]);
    expect(draw(0, [0.1, 0.9])).toEqual([0, 0]);
    expect(draw(400, [0.1, 0.9])).toEqual(progressiveCells);
  } finally {
    chart.dispose();
  }
});
