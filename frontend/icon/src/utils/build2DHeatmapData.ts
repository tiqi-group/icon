export interface HeatmapPoint {
  /** Position of the data point among the loaded data points */
  index: number;
  /** Category on the x axis */
  x: string;
  /** Category on the y axis */
  y: string;
  /** Time at which the data point was acquired, if known */
  timestamp?: string;
}

interface Axis {
  realtime: boolean;
  scanValues: number[];
}

/**
 * Places the data points of a 2D scan on the heatmap.
 *
 * Data points are ordered by acquisition index. If one of the axes is a realtime
 * axis, the ordinary parameter is swept once per realtime step, i.e. data point `i`
 * belongs to sweep `floor(i / n)` and ordinary scan point `i % n`, where `n` is the
 * number of ordinary scan values. The realtime axis category of a sweep is the
 * timestamp of the first data point of that sweep.
 *
 * Otherwise the points fill the grid of the two parameters, x by x.
 *
 * @param x - The x scan parameter.
 * @param y - The y scan parameter.
 * @param pointCount - Number of data points.
 * @param timestamps - Acquisition timestamps, ordered by acquisition index.
 * @returns The position of each data point and, for a realtime axis, the category
 *   of each sweep.
 */
export function build2DHeatmapData(
  x: Axis,
  y: Axis,
  pointCount: number,
  timestamps: string[],
): { points: HeatmapPoint[]; sweepLabels: string[] } {
  const points: HeatmapPoint[] = [];
  const sweepLabels: string[] = [];

  if (x.realtime || y.realtime) {
    const ordinary = x.realtime ? y.scanValues : x.scanValues;
    const n = ordinary.length;
    if (n === 0) return { points, sweepLabels };

    for (let index = 0; index < pointCount; index++) {
      const sweep = Math.floor(index / n);
      if (index % n === 0) sweepLabels.push(timestamps[index] ?? String(sweep));
      const sweepLabel = sweepLabels[sweep];
      const ordinaryValue = String(ordinary[index % n]);
      points.push({
        index,
        x: x.realtime ? sweepLabel : ordinaryValue,
        y: x.realtime ? ordinaryValue : sweepLabel,
        timestamp: timestamps[index],
      });
    }
    return { points, sweepLabels };
  }

  const ny = y.scanValues.length;
  for (let i = 0; i < x.scanValues.length; i++) {
    for (let j = 0; j < ny; j++) {
      const index = i * ny + j;
      points.push({
        index,
        x: String(x.scanValues[i]),
        y: String(y.scanValues[j]),
        timestamp: timestamps[index],
      });
    }
  }
  return { points, sweepLabels };
}
