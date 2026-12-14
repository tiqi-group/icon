import type { ECharts } from "echarts/core";
import type { ShowNotification } from "@toolpad/core";
import { copyEChartsToClipboard } from "./copyEChartsToClipboard";
import { wrapText } from "./wrapText";

/**
 * Layout shared by all plots of the job view.
 *
 * Every plot uses the same canvas height and the same header layout, so that
 * neighbouring cards line up and the plot areas start at the same y position:
 *
 *   y  0 .. 20   title (left)                            toolbox (right)
 *   y 20 .. 34   subtitle (left)
 *   y 36 .. 54   legend (centred, scrollable)
 *   y 60 ..      plot area
 *
 * The header is left aligned so that a long title or subtitle is only ever cut
 * off on the right instead of on both sides, and so that it can never collide
 * with the toolbox icons in the top right corner.
 */
export const CHART_HEIGHT = 300;

const COPY_TO_CLIPBOARD_ICON =
  "path://M48.7643 38.2962H100.5807a6.0158 6.0158 0 0 1 6.0158 6.0158V115.2992a6.0158 6.0158 0 0 1-6.0158 6.0158H48.7643a6.0158 6.0158 0 0 1-6.0158-6.0158V44.312a6.0158 6.0158 0 0 1 6.0158-6.0158zM31.3642 21.6047c-3.3328 0-6.0162 2.6829-6.0162 6.0157v70.9874c0 3.3328 2.6834 6.0157 6.0162 6.0157H42.7485V44.3119c0-3.3328 2.6829-6.0157 6.0157-6.0157h40.4322V27.6204c0-3.3328-2.6829-6.0157-6.0157-6.0157z";

export const CHART_TEXT_STYLE = { fontFamily: "sans-serif", fontSize: 12 } as const;

export const chartTitle = (text: string, subtext: string) =>
  ({
    text,
    subtext,
    left: 4,
    top: 2,
    itemGap: 4,
    textStyle: { fontSize: 14, fontWeight: "bold" },
    subtextStyle: { fontSize: 11, lineHeight: 12 },
  }) as const;

export const chartToolbox = (
  getChart: () => ECharts | null,
  showNotification: ShowNotification,
  jobId?: string,
) =>
  ({
    top: 0,
    right: 4,
    itemSize: 14,
    itemGap: 10,
    feature: {
      dataZoom: { yAxisIndex: "none" },
      myCopyWithLink: {
        show: jobId !== undefined && /^\d+$/.test(jobId),
        title: "Copy chart and result link",
        icon: "path://M3.9 12a3.1 3.1 0 0 1 3.1-3.1h4V7H7a5 5 0 0 0 0 10h4v-1.9H7A3.1 3.1 0 0 1 3.9 12zM8 13h8v-2H8v2zm9-6h-4v1.9h4a3.1 3.1 0 0 1 0 6.2h-4V17h4a5 5 0 0 0 0-10z",
        onclick: () => copyEChartsToClipboard(getChart(), showNotification, jobId),
      },
      myCopyToClipboard: {
        show: true,
        title: "Copy to Clipboard",
        icon: COPY_TO_CLIPBOARD_ICON,
        onclick: () => copyEChartsToClipboard(getChart(), showNotification),
      },
    },
  }) as const;

export const CHART_LEGEND = {
  type: "scroll",
  top: 36,
  left: "center",
  itemHeight: 10,
  textStyle: { fontSize: 11 },
} as const;

export const CHART_GRID = {
  left: 8,
  right: 8,
  bottom: 8,
  top: 60,
  outerBoundsMode: "same",
  outerBoundsContain: "all",
} as const;

const AXIS_NAME_LINE_HEIGHT = 14;

/** Axis name placement: the name is kept just outside the tick labels. */
export const CHART_AXIS_NAME = {
  nameLocation: "middle",
  nameGap: 8,
  nameMoveOverlap: true,
  nameTextStyle: { lineHeight: AXIS_NAME_LINE_HEIGHT },
} as const;

const AXIS_NAME_MAX_LINES = 3;
/** Height of the tick labels below the plot area and the gaps around them */
const X_TICK_LABELS_HEIGHT = 30;
/** Usual width of the y axis name and tick labels left of the plot area */
const Y_AXIS_WIDTH = 80;

let measureContext: CanvasRenderingContext2D | null | undefined;

const measureAxisName = (text: string): number => {
  if (measureContext === undefined) {
    measureContext = document.createElement("canvas").getContext("2d");
    if (measureContext)
      measureContext.font = `${CHART_TEXT_STYLE.fontSize}px ${CHART_TEXT_STYLE.fontFamily}`;
  }
  return measureContext?.measureText(text).width ?? text.length * 7;
};

/**
 * Wraps the axis names of a plot onto several lines, so that they are not longer
 * than their axes. The grid keeps the axis names inside the canvas, a longer name
 * would therefore squeeze the plot area.
 *
 * @param chartWidth Width of the canvas in pixels, its height is `CHART_HEIGHT`
 * @param grid Margins of the grid in pixels
 */
export const wrapAxisNames = (
  names: { x?: string; y?: string },
  chartWidth: number,
  grid: { left: number; right: number; top: number; bottom: number },
): { x?: string; y?: string } => {
  const wrap = (name: string | undefined, maxWidth: number) =>
    name === undefined
      ? undefined
      : wrapText(name, maxWidth, AXIS_NAME_MAX_LINES, measureAxisName);

  const x = wrap(names.x, chartWidth - grid.left - grid.right - Y_AXIS_WIDTH);
  const y = wrap(
    names.y,
    CHART_HEIGHT -
      grid.top -
      grid.bottom -
      X_TICK_LABELS_HEIGHT -
      (x?.length ?? 1) * AXIS_NAME_LINE_HEIGHT,
  );
  return { x: x?.join("\n"), y: y?.join("\n") };
};
