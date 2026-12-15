export interface HeatmapPoint {
  /** Acquisition index of the data point */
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
 * Data points are identified by their acquisition index. Long scans are loaded
 * without their oldest data points, so the first loaded index is not always 0 and
 * the position of a point must be derived from its index, not from its position
 * among the loaded points.
 *
 * If one of the axes is a realtime axis, the ordinary parameter is swept once per
 * realtime step, i.e. data point `i` belongs to sweep `floor(i / n)` and ordinary
 * scan point `i % n`, where `n` is the number of ordinary scan values. The realtime
 * axis category of a sweep is the timestamp of the first data point of that sweep
 * (of its first loaded point if the sweep is not loaded completely).
 *
 * Otherwise the points fill the grid of the two parameters, x by x. Of the
 * repetitions of a grid point, the first loaded one is used.
 *
 * @param x - The x scan parameter.
 * @param y - The y scan parameter.
 * @param indices - Acquisition indices of the loaded data points, ascending.
 * @param timestamps - Acquisition timestamps by acquisition index.
 * @returns The position of each data point and, for a realtime axis, the category
 *   of each sweep.
 */
export function build2DHeatmapData(
  x: Axis,
  y: Axis,
  indices: number[],
  timestamps: Record<string, string>,
): { points: HeatmapPoint[]; sweepLabels: string[] } {
  const points: HeatmapPoint[] = [];
  const sweepLabels: string[] = [];

  if (x.realtime || y.realtime) {
    const ordinary = x.realtime ? y.scanValues : x.scanValues;
    const n = ordinary.length;
    if (n === 0) return { points, sweepLabels };

    let labelledSweep = -1;
    for (const index of indices) {
      const sweep = Math.floor(index / n);
      if (sweep !== labelledSweep) {
        sweepLabels.push(timestamps[sweep * n] ?? timestamps[index] ?? String(sweep));
        labelledSweep = sweep;
      }
      const sweepLabel = sweepLabels[sweepLabels.length - 1];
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
  const gridSize = x.scanValues.length * ny;
  if (gridSize === 0) return { points, sweepLabels };

  const filled = new Set<number>();
  for (const index of indices) {
    const gridPoint = index % gridSize;
    if (filled.has(gridPoint)) continue;
    filled.add(gridPoint);
    points.push({
      index,
      x: String(x.scanValues[Math.floor(gridPoint / ny)]),
      y: String(y.scanValues[gridPoint % ny]),
      timestamp: timestamps[index],
    });
  }
  return { points, sweepLabels };
}
