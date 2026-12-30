import { EChartsOption } from "echarts";
import type { ResultAxis } from "./resultAxes";

interface Channel {
  name: string;
  data: Record<string, number>;
}

/**
 * Build chart series for result channels with optional repetition traces.
 *
 * - Computes a merged dataset by averaging all repetitions for each channel.
 * - Always creates one "merged" series per channel.
 * - Optionally creates one series per channel per repetition (if `showRepetitions` is
 *   true). These repetition series are appended after the merged series and drawn in
 *   lower opacity.
 *
 * A limited window shows individual samples. Otherwise, group repetitions by
 * their original position in the sweep, even when a prefix is missing or a
 * forward/reverse sweep contains the same x value more than once.
 */
export function buildResultChannelChartSeries(
  axis: ResultAxis,
  indices: number[],
  resultChannels: Channel[],
  repetitions: number,
  showRepetitions: boolean,
  windowSize: number | null,
): EChartsOption["series"] {
  const xLen = axis.scan_values.length;
  const windowed = windowSize != null && indices.length > windowSize;
  const nReps = windowed ? 1 : repetitions;
  const positions = new Map<number, number | string>();
  for (const index of windowed ? indices.slice(-windowSize) : indices) {
    const x = axis.observed[index];
    if (x === undefined) continue;
    const position = nReps > 1 && xLen > 0 ? index % xLen : index;
    positions.set(position, typeof x === "number" ? x : String(x));
  }
  const points = Array.from(positions).sort(([, a], [, b]) =>
    typeof a === "number" && typeof b === "number" ? a - b : 0,
  );

  const getVal = (ch: Channel, rep: number, i: number): number => {
    const index = rep * xLen + i;
    return axis.observed[index] !== undefined && Number.isFinite(ch.data[index])
      ? ch.data[index]
      : Number.NaN;
  };

  // merged data — sorted by x so lines connect points in scan-parameter order
  const fullDataSet = points.map(([i, x]) => {
    const ys = resultChannels.map((ch) => {
      let sum = 0,
        cnt = 0;
      for (let r = 0; r < nReps; r++) {
        const v = getVal(ch, r, i);
        if (Number.isFinite(v)) {
          sum += v;
          cnt++;
        }
      }
      return cnt ? sum / cnt : Number.NaN;
    });
    return [x, ...ys];
  });

  // merged series
  const chartSeries: EChartsOption["series"] = resultChannels.map((ch, chIdx) => ({
    name: ch.name,
    type: "line",
    clip: true,
    sampling: "minmax",
    encode: { x: 0, y: chIdx + 1 },
    data: fullDataSet,
    showSymbol: true,
    lineStyle: { width: 2 },
  }));

  if (showRepetitions && nReps > 1) {
    for (let r = 0; r < nReps; r++) {
      const repData = points.map(([i, x]) => [
        x,
        ...resultChannels.map((ch) => getVal(ch, r, i)),
      ]);

      for (let chIdx = 0; chIdx < resultChannels.length; chIdx++) {
        chartSeries.push({
          name: `${resultChannels[chIdx].name} (rep ${r + 1})`,
          type: "line",
          clip: true,
          sampling: "minmax",
          encode: { x: 0, y: chIdx + 1 },
          data: repData,
          showSymbol: false,
          lineStyle: { width: 1, opacity: 0.5 },
        });
      }
    }
  }

  return chartSeries;
}

/** Time plots use the same acquisition indices as the readings in the window. */
export function buildTimeChartSeries(
  timestamps: Record<string, string>,
  indices: number[],
  resultChannels: Channel[],
  windowSize: number | null,
) {
  const visible = (windowSize == null ? indices : indices.slice(-windowSize)).filter(
    (index) => timestamps[index] !== undefined,
  );
  const series: EChartsOption["series"] = resultChannels.map((channel) => {
    const data = visible
      .filter((index) => Number.isFinite(channel.data[index]))
      .map((index) => [timestamps[index], channel.data[index]]);
    return {
      name: channel.name,
      type: "line",
      clip: true,
      sampling: "minmax",
      data,
      showSymbol: data.length === 1,
    };
  });
  return { series, times: visible.map((index) => timestamps[index]) };
}
