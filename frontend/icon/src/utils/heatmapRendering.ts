import * as echarts from "echarts/core";

// In ECharts 6.1.0 HeatmapView omits the incremental flag for a full render.
// getIncrementalId defaults it to true, so zrender can clear and repaint the
// cells over several frames even with progressive: 0. Honor that opt-out
// after the cells are created and before the canvas is flushed.
export function installHeatmapRenderingFix() {
  if (echarts.version !== "6.1.0") return;

  echarts.registerPostUpdate((model) => {
    model.eachSeriesByType("heatmap", (series) => {
      if (series.getProgressive() !== 0) return;
      series.getData().eachItemGraphicEl((cell) => {
        if (cell instanceof echarts.graphic.Rect) cell.incremental = 0;
      });
    });
  });
}
