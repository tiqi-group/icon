interface Readouts {
  result_channels: Record<string, number>;
  vector_channels: Record<string, number[]>;
  shot_channels: Record<string, number[]>;
}

export interface ExperimentDeviceDataPoint {
  device_id: string;
  readouts: Readouts;
  hardware_instructions: string;
}

export interface ExperimentDataPoint {
  index: number;
  scan_params: Record<string, number | boolean | string>;
  timestamp: string;
  device_data: ExperimentDeviceDataPoint[];
}

interface PlotWindowMetadata {
  name: string;
  index: number;
  type: "readout" | "histogram" | "vector";
  channel_names: string[];
}

export interface PlotWindows {
  result_channels: PlotWindowMetadata[];
  shot_channels: PlotWindowMetadata[];
}

export interface ParameterValue {
  timestamp: string;
  value: string | number | boolean;
}

export interface FitResult {
  result_channel: string;
  func_type: string;
  x_range: [number, number] | null;
  init: Record<string, number>;
  result: Record<string, number>;
  goodness: Record<string, number>;
  success: boolean;
  message: string;
  fit_curve?: { x: number[]; y: number[] };
  /** 1-sigma errors of the entries of result, missing where they can't be estimated */
  errors?: Record<string, number>;
  /** Unit of the fitted scan parameter, if it is known */
  x_unit?: string | null;
  /** ID of the fitted scan parameter, if it is known */
  x_parameter?: string | null;
}

export interface ReadoutSequences<TShots = number[]> {
  result_channels: Record<string, Record<string, number>>;
  shot_channels: Record<string, TShots>;
}

export interface ExperimentDeviceData<TShots = number[]> {
  device_id: string;
  readouts: ReadoutSequences<TShots>;
  plot_windows: PlotWindows;
  fits: Record<string, FitResult>;
}

export interface ExperimentData<TShots = number[]> {
  device_data: ExperimentDeviceData<TShots>[];
  scan_parameters: Record<string, Record<string, number | boolean | string>>;
  parameters: Record<string, ParameterValue>;
  total_data_points: number;
}

/** Server payload: shots per channel are keyed by data point index. */
export type ExperimentDataPayload = ExperimentData<Record<string, number[]>>;
