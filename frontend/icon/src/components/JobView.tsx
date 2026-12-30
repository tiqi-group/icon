import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Alert,
  Button,
  Card,
  CardContent,
  CircularProgress,
  Grid,
  Typography,
  IconButton,
  Switch,
  TextField,
  Tooltip,
  Divider,
  ToggleButton,
  ToggleButtonGroup,
} from "@mui/material";
import { ExpandLess, ExpandMore, RestartAlt } from "@mui/icons-material";
import ResultChannelPlot from "../components/ResultChannelPlot";
import ResultChannelTable from "./jobView/ResultChannelTable";
import { JobStatusIndicator } from "../components/JobStatusIndicator";
import { ParameterGroupDisplay } from "../components/ParameterGroupDisplay";
import { useExperimentData } from "../hooks/useExperimentData";
import { useJobRunInfo } from "../hooks/useJobRunInfo";
import { useJobInfo } from "../hooks/useJobInfo";
import { useBrowserSetting } from "../hooks/useBrowserSetting";
import { useStoredFlags } from "../hooks/useStoredFlags";
import { DEFAULT_WINDOW_SIZE } from "../pages/settings";
import { runMethod } from "../socket";
import { ExperimentMetadata } from "../types/ExperimentMetadata";
import { SerializedObject } from "../types/SerializedObject";
import { JobRunStatus, JobStatus } from "../types/enums";
import { deserialize } from "../utils/deserializer";
import {
  groupFixedSettings,
  scanParameterKey,
  splitScanParameters,
} from "../utils/scanAxes";
import { fittingAxis } from "../utils/resultAxes";
import { updateJobParams } from "../utils/updateJobParams";
import { cancelJob } from "../utils/cancelJob";
import { pauseJob } from "../utils/pauseJob";
import { resumeJob } from "../utils/resumeJob";
import HistogramPlot from "./jobView/HistogramPlot";
import FitPanel from "./jobView/FitPanel";
import { FixedScanSettings } from "./jobView/FixedScanSettings";

const PLOT_CARD_CONTENT_SX = {
  padding: 1,
  "&:last-child": { paddingBottom: 1 },
};

const plotCardHeaderStyle: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  justifyContent: "flex-end",
  minHeight: 30,
};

function changedByStepper(
  event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>,
): boolean {
  return !(event.nativeEvent as InputEvent).inputType;
}

function getPlotTitle(scheduledTime?: string, experimentName?: string): string {
  if (!scheduledTime) return experimentName || "";
  const baseTime = scheduledTime.split("+")[0].replace("T", " ");
  return `${baseTime}_${experimentName || ""}`;
}

const StatusCard = ({
  message,
  showSpinner = false,
}: {
  message: string;
  showSpinner?: boolean;
}) => (
  <Grid size={{ xs: 12 }}>
    <Card>
      <CardContent
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          gap: 2,
          py: 6,
        }}
      >
        {showSpinner && <CircularProgress size={24} disableShrink />}
        <Typography variant="body1" color="text.secondary">
          {message}
        </Typography>
      </CardContent>
    </Card>
  </Grid>
);

export const JobView = ({
  jobId,
  onLoaded,
  showFitPanel = false,
}: {
  jobId: string | undefined;
  onLoaded?: () => void;
  showFitPanel?: boolean;
}) => {
  const [experimentMetadata, setExperimentMetadata] =
    useState<ExperimentMetadata | null>(null);

  const jobInfo = useJobInfo(jobId);
  const jobRunInfo = useJobRunInfo(jobId);
  const { experimentData, experimentDataError, loading } = useExperimentData(jobId);
  const { axes, fixed } = useMemo(
    () => splitScanParameters(jobInfo?.scan_parameters),
    [jobInfo?.scan_parameters],
  );
  const { localValues, separate } = useMemo(
    () => groupFixedSettings(fixed, experimentMetadata?.parameters),
    [fixed, experimentMetadata?.parameters],
  );
  const is1D = axes.length === 1 && !axes[0].realtime;
  const is2D = axes.length >= 2;
  const fitAxis = showFitPanel ? fittingAxis(axes) : undefined;

  const [defaultWindowSize] = useBrowserSetting<number>(
    "defaultWindowSize",
    DEFAULT_WINDOW_SIZE,
  );
  // null: the user has not set a window size, so the default is used
  const [windowSize, setWindowSize] = useState<number | null>(null);
  const effectiveWindowSize = windowSize ?? defaultWindowSize;
  const [yMin, setYMin] = useState<number | null>(null);
  const [yMax, setYMax] = useState<number | null>(null);
  // Stable so that the plots don't recompute their options on every render
  const yRange = useMemo(() => ({ min: yMin, max: yMax }), [yMin, yMax]);

  const hasRepetitions = (jobInfo?.repetitions ?? 0) > 1;
  // take main device for now:
  const deviceData = experimentData?.device_data?.[0];
  const resultChannels = deviceData?.readouts?.result_channels;

  const autoYBounds = useMemo(() => {
    if (!resultChannels) return { min: 0, max: 0 };

    let min = Infinity;
    let max = -Infinity;

    for (const channelData of Object.values(resultChannels)) {
      let values = Object.values(channelData) as number[];
      if (values.length > effectiveWindowSize) {
        values = values.slice(-effectiveWindowSize);
      }
      for (const v of values) {
        if (Number.isFinite(v)) {
          if (v < min) min = v;
          if (v > max) max = v;
        }
      }
    }

    if (!Number.isFinite(min)) return { min: 0, max: 0 };
    return { min, max };
  }, [experimentData, effectiveWindowSize]);

  const loadedDataPoints = Object.keys(
    Object.values(resultChannels ?? {})[0] ?? {},
  ).length;
  const isTruncated =
    experimentData.total_data_points > 0 &&
    loadedDataPoints < experimentData.total_data_points;

  const hasPlotWindows =
    (deviceData?.plot_windows?.shot_channels?.length ?? 0) > 0 ||
    (deviceData?.plot_windows?.result_channels?.length ?? 0) > 0;

  const jobIsFinished =
    jobInfo?.status === JobStatus.PROCESSED ||
    jobRunInfo?.status === JobRunStatus.DONE ||
    jobRunInfo?.status === JobRunStatus.FAILED ||
    jobRunInfo?.status === JobRunStatus.CANCELLED;

  const [clickedX, setClickedX] = useState<number | null>(null);
  const handleChartClick = useCallback((x: number) => setClickedX(x), []);

  // Reset clicked position when switching jobs
  useEffect(() => setClickedX(null), [jobId]);

  const [showRepetitions, setShowRepetitions] = useState<boolean>(() => {
    const v = localStorage.getItem("showRepetitions");
    return v ? JSON.parse(v) : false;
  });

  const [isShotChannelCollapsed, setShotChannelCollapsed] = useStoredFlags(
    `collapsedShotChannels_${jobInfo?.experiment_source_id}`,
  );
  const [isResultChannelCollapsed, setResultChannelCollapsed] = useStoredFlags(
    `collapsedResultChannels_${jobInfo?.experiment_source_id}`,
  );
  const [isParameterGroupCollapsed, setParameterGroupCollapsed] = useStoredFlags(
    `collapsedParameterValueGroups_${jobInfo?.experiment_source_id}`,
  );

  // Per-result-window view mode: "plot" (default) or "table".
  const [resultViewMode, setResultViewMode] = useState<
    Record<string, "plot" | "table">
  >({});

  const setResultWindowView = (name: string, mode: "plot" | "table") => {
    const newState = { ...resultViewMode, [name]: mode };
    setResultViewMode(newState);
    localStorage.setItem(
      `resultViewMode_${jobInfo?.experiment_source_id}`,
      JSON.stringify(newState),
    );
  };

  // Load the plot settings from localStorage once after jobInfo has loaded
  useEffect(() => {
    if (jobInfo) {
      const storedResultViewMode = localStorage.getItem(
        `resultViewMode_${jobInfo.experiment_source_id}`,
      );
      setResultViewMode(storedResultViewMode ? JSON.parse(storedResultViewMode) : {});

      const storedWindowSize = localStorage.getItem(
        `windowSize_${jobInfo.experiment_source_id}`,
      );
      setWindowSize(storedWindowSize !== null ? Number(storedWindowSize) : null);

      const storedYMin = localStorage.getItem(`yMin_${jobInfo.experiment_source_id}`);
      setYMin(storedYMin !== null ? Number(storedYMin) : null);

      const storedYMax = localStorage.getItem(`yMax_${jobInfo.experiment_source_id}`);
      setYMax(storedYMax !== null ? Number(storedYMax) : null);
    }
  }, [jobInfo]);

  useEffect(() => setExperimentMetadata(null), [jobId]);

  useEffect(() => {
    let stale = false;

    if (jobInfo?.experiment_source.experiment_id)
      runMethod(
        "experiments.get_metadata",
        [jobInfo?.experiment_source.experiment_id],
        {},
        (ack) => {
          if (stale) return;
          setExperimentMetadata(
            deserialize(ack as SerializedObject) as ExperimentMetadata,
          );
        },
      );

    return () => {
      stale = true;
    };
  }, [jobInfo]);

  useEffect(() => {
    localStorage.setItem("showRepetitions", JSON.stringify(showRepetitions));
  }, [showRepetitions]);

  useEffect(() => {
    if (!jobInfo) return;
    const id = jobInfo.experiment_source_id;

    const persist = (key: string, value: number | null) => {
      if (value === null) localStorage.removeItem(`${key}_${id}`);
      else localStorage.setItem(`${key}_${id}`, String(value));
    };

    persist("windowSize", windowSize);
    persist("yMin", yMin);
    persist("yMax", yMax);
  }, [windowSize, yMin, yMax, jobInfo]);

  useEffect(() => {
    if (!loading && !experimentDataError && onLoaded) {
      onLoaded();
    }
  }, [loading, experimentDataError, onLoaded]);

  return (
    <div style={{ padding: 16 }}>
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, sm: 12, lg: 12 }}>
          <Card>
            <CardContent>
              <div style={{ display: "flex", alignItems: "center" }}>
                <JobStatusIndicator status={jobRunInfo?.status} log={jobRunInfo?.log} />
                <Typography variant="h6">
                  {jobId}
                  {experimentMetadata?.constructor_kwargs?.name && (
                    <>
                      {" "}
                      - {experimentMetadata?.constructor_kwargs?.name} (
                      {experimentMetadata?.class_name})
                    </>
                  )}
                </Typography>
                {jobInfo?.status !== JobStatus.PROCESSED && (
                  <>
                    <div style={{ flexGrow: 1 }} />
                    <Button
                      variant="contained"
                      color="primary"
                      disabled={jobRunInfo?.status !== JobRunStatus.PAUSED}
                      size="small"
                      onClick={() => {
                        if (jobId) resumeJob(Number(jobId));
                      }}
                    >
                      Resume
                    </Button>
                    <Button
                      variant="contained"
                      color="primary"
                      disabled={jobRunInfo?.status !== JobRunStatus.PROCESSING}
                      size="small"
                      sx={{ ml: 1 }}
                      onClick={() => {
                        if (jobId) pauseJob(Number(jobId));
                      }}
                    >
                      Pause
                    </Button>
                    <Button
                      variant="contained"
                      color="error"
                      disabled={jobInfo === null}
                      size="small"
                      sx={{ ml: 1 }}
                      onClick={() => {
                        if (jobId) cancelJob(Number(jobId));
                      }}
                    >
                      Cancel
                    </Button>
                  </>
                )}
              </div>
              <Typography variant="body2">
                {jobRunInfo?.scheduled_time ? (
                  <>Scheduled: {jobRunInfo.scheduled_time}</>
                ) : (
                  <>Created: {jobInfo?.created}</>
                )}
              </Typography>
              <Typography variant="body1">{jobInfo?.status}</Typography>
              <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <Typography variant="body2">Show repetitions</Typography>
                <Tooltip
                  title={
                    is1D && hasRepetitions
                      ? ""
                      : is1D
                        ? "Scan has no repetitions"
                        : "Repetitions can only be shown for 1D scans"
                  }
                  disableHoverListener={is1D && hasRepetitions}
                >
                  <span>
                    <Switch
                      checked={is1D && hasRepetitions ? showRepetitions : false}
                      onChange={(_, v) => setShowRepetitions(v)}
                      disabled={!(is1D && hasRepetitions)}
                    />
                  </span>
                </Tooltip>
              </div>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  flexWrap: "wrap",
                }}
              >
                <Typography variant="body2">Window size</Typography>
                <TextField
                  size="small"
                  type="number"
                  disabled={is2D}
                  value={windowSize ?? ""}
                  placeholder={String(defaultWindowSize)}
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val === "") {
                      setWindowSize(null);
                    } else if (windowSize === null && changedByStepper(e)) {
                      setWindowSize(defaultWindowSize);
                    } else {
                      const num = Number(val);
                      if (num >= 1) setWindowSize(num);
                    }
                  }}
                  slotProps={{
                    input: {
                      inputProps: { min: 1, style: { width: 80 } },
                    },
                  }}
                  sx={{ width: 120 }}
                />
                <Typography variant="body2" sx={{ ml: 1 }}>
                  Y min
                </Typography>
                <TextField
                  size="small"
                  type="number"
                  disabled={is2D}
                  value={yMin ?? ""}
                  placeholder="Auto"
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val === "") {
                      setYMin(null);
                    } else if (yMin === null && changedByStepper(e)) {
                      setYMin(Math.floor(autoYBounds.min));
                    } else {
                      setYMin(Number(val));
                    }
                  }}
                  slotProps={{
                    input: {
                      inputProps: { style: { width: 60 } },
                    },
                  }}
                  sx={{ width: 100 }}
                />
                <Typography variant="body2">Y max</Typography>
                <TextField
                  size="small"
                  type="number"
                  disabled={is2D}
                  value={yMax ?? ""}
                  placeholder="Auto"
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val === "") {
                      setYMax(null);
                    } else if (yMax === null && changedByStepper(e)) {
                      setYMax(Math.ceil(autoYBounds.max));
                    } else {
                      setYMax(Number(val));
                    }
                  }}
                  slotProps={{
                    input: {
                      inputProps: { style: { width: 60 } },
                    },
                  }}
                  sx={{ width: 100 }}
                />
                <Tooltip title="Reset window and y-range">
                  <span>
                    <IconButton
                      size="small"
                      disabled={windowSize === null && yMin === null && yMax === null}
                      onClick={() => {
                        setWindowSize(null);
                        setYMin(null);
                        setYMax(null);
                      }}
                    >
                      <RestartAlt />
                    </IconButton>
                  </span>
                </Tooltip>
              </div>
            </CardContent>
          </Card>
        </Grid>

        {separate.length > 0 && (
          <Grid size={{ xs: 12 }}>
            <FixedScanSettings key={jobId} fixed={separate} />
          </Grid>
        )}

        {loading && <StatusCard message="Loading data..." showSpinner />}

        {!loading &&
          !experimentDataError &&
          !hasPlotWindows &&
          (jobIsFinished ? (
            <StatusCard message="No data available for this job." />
          ) : (
            <StatusCard message="Waiting for data..." showSpinner />
          ))}

        {experimentDataError && (
          <Grid size={{ xs: 12 }}>
            <Alert severity="error">
              Failed to load experiment data: {experimentDataError.message}
            </Alert>
          </Grid>
        )}

        {isTruncated && (
          <Grid size={{ xs: 12 }}>
            <Alert severity="info">
              Showing last {loadedDataPoints.toLocaleString()} of{" "}
              {experimentData.total_data_points.toLocaleString()} data points.
            </Alert>
          </Grid>
        )}

        {deviceData?.plot_windows?.shot_channels?.map((win) => (
          <Grid size={{ xs: 12, sm: 12, lg: 6 }} key={`shot-${win.index}`}>
            <Card
              sx={{
                height: isShotChannelCollapsed(win.name) ? "auto" : "100%",
              }}
            >
              <CardContent sx={PLOT_CARD_CONTENT_SX}>
                <div style={plotCardHeaderStyle}>
                  {isShotChannelCollapsed(win.name) && (
                    <Typography variant="subtitle1" noWrap sx={{ mr: "auto", pl: 0.5 }}>
                      {win.name}
                    </Typography>
                  )}
                  <IconButton
                    size="small"
                    title={isShotChannelCollapsed(win.name) ? "Expand" : "Collapse"}
                    onClick={() =>
                      setShotChannelCollapsed(
                        win.name,
                        !isShotChannelCollapsed(win.name),
                      )
                    }
                  >
                    {isShotChannelCollapsed(win.name) ? <ExpandMore /> : <ExpandLess />}
                  </IconButton>
                </div>
                {!isShotChannelCollapsed(win.name) && (
                  <HistogramPlot
                    key={jobId}
                    experimentData={experimentData}
                    channelNames={win.channel_names}
                    loading={loading}
                    title={win.name}
                    subtitle={getPlotTitle(
                      jobRunInfo?.scheduled_time,
                      experimentMetadata?.constructor_kwargs?.name,
                    )}
                  />
                )}
              </CardContent>
            </Card>
          </Grid>
        ))}

        {deviceData?.plot_windows?.result_channels?.map((win) => (
          <Grid size={{ xs: 12, sm: 12, lg: 6 }} key={`result-${win.index}`}>
            <Card
              sx={{
                height: isResultChannelCollapsed(win.name) ? "auto" : "100%",
              }}
            >
              <CardContent sx={PLOT_CARD_CONTENT_SX}>
                <div style={plotCardHeaderStyle}>
                  {isResultChannelCollapsed(win.name) && (
                    <Typography variant="subtitle1" noWrap sx={{ mr: "auto", pl: 0.5 }}>
                      {win.name}
                    </Typography>
                  )}
                  <div style={{ flexGrow: 1 }} />
                  {!isResultChannelCollapsed(win.name) && (
                    <ToggleButtonGroup
                      size="small"
                      exclusive
                      value={resultViewMode[win.name] ?? "plot"}
                      onChange={(_, mode) => {
                        if (mode) setResultWindowView(win.name, mode);
                      }}
                      sx={{ mr: 1 }}
                    >
                      <ToggleButton value="plot">Plot</ToggleButton>
                      <ToggleButton value="table">Table</ToggleButton>
                    </ToggleButtonGroup>
                  )}
                  <IconButton
                    size="small"
                    title={isResultChannelCollapsed(win.name) ? "Expand" : "Collapse"}
                    onClick={() =>
                      setResultChannelCollapsed(
                        win.name,
                        !isResultChannelCollapsed(win.name),
                      )
                    }
                  >
                    {isResultChannelCollapsed(win.name) ? (
                      <ExpandMore />
                    ) : (
                      <ExpandLess />
                    )}
                  </IconButton>
                </div>
                {!isResultChannelCollapsed(win.name) &&
                  (resultViewMode[win.name] === "table" ? (
                    <ResultChannelTable
                      experimentData={experimentData}
                      channelNames={win.channel_names}
                      scanParameters={axes}
                      scanPlan={jobInfo?.scan_parameters}
                      windowSize={is2D ? null : effectiveWindowSize}
                    />
                  ) : (
                    <ResultChannelPlot
                      experimentData={experimentData}
                      channelNames={win.channel_names}
                      loading={loading}
                      title={win.name}
                      subtitle={getPlotTitle(
                        jobRunInfo?.scheduled_time,
                        experimentMetadata?.constructor_kwargs?.name,
                      )}
                      repetitions={jobInfo?.repetitions}
                      showRepetitions={showRepetitions}
                      scanParameters={axes}
                      scanPlan={jobInfo?.scan_parameters}
                      windowSize={effectiveWindowSize}
                      yRange={yRange}
                      fits={fitAxis ? deviceData.fits : undefined}
                      onChartClick={fitAxis ? handleChartClick : undefined}
                      hiddenTracesKey={`hiddenTraces_${jobInfo?.experiment_source_id}_${win.name}`}
                    />
                  ))}
              </CardContent>
            </Card>
          </Grid>
        ))}
        {fitAxis && jobId && jobInfo?.status === JobStatus.PROCESSED && (
          <Grid size={{ xs: 12 }}>
            <FitPanel
              jobId={jobId}
              experimentSourceId={jobInfo.experiment_source_id}
              experimentData={experimentData}
              clickedX={clickedX}
              scanParameter={fitAxis}
            />
          </Grid>
        )}

        <Grid size={{ xs: 12 }}>
          <Card>
            <CardContent>
              <div style={{ display: "flex", flexDirection: "column" }}>
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: 8,
                  }}
                >
                  <Typography variant="h6">Parameter Values</Typography>
                  <div style={{ flexGrow: 1 }} />
                  <Button
                    variant="outlined"
                    color="primary"
                    disabled={jobInfo === null}
                    size="small"
                    title="Refresh the running job from the parameter database. Submitted scan values still take precedence."
                    onClick={() => {
                      if (jobId) updateJobParams(Number(jobId));
                    }}
                  >
                    Update global and local parameters
                  </Button>
                </div>
                {Object.entries(experimentMetadata?.parameters || {}).map(
                  ([displayGroup, parameters], index) => (
                    <div key={displayGroup}>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          cursor: "pointer",
                        }}
                        onClick={() =>
                          setParameterGroupCollapsed(
                            displayGroup,
                            !isParameterGroupCollapsed(displayGroup),
                          )
                        }
                      >
                        <Typography variant="h6" sx={{ flexGrow: 1 }}>
                          {displayGroup}
                        </Typography>
                        <IconButton
                          size="small"
                          title={
                            isParameterGroupCollapsed(displayGroup)
                              ? "Expand"
                              : "Collapse"
                          }
                        >
                          {isParameterGroupCollapsed(displayGroup) ? (
                            <ExpandMore />
                          ) : (
                            <ExpandLess />
                          )}
                        </IconButton>
                      </div>
                      {!isParameterGroupCollapsed(displayGroup) && (
                        <ParameterGroupDisplay
                          displayGroup={displayGroup}
                          parameters={parameters}
                          values={experimentData.parameters}
                          readOnlyFixedValues={localValues}
                          readOnlyScanKeys={axes.map(scanParameterKey)}
                          readOnly={true}
                        />
                      )}
                      {index <
                        Object.keys(experimentMetadata?.parameters || {}).length -
                          1 && <Divider sx={{ pt: 2 }} />}
                    </div>
                  ),
                )}
              </div>
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </div>
  );
};
