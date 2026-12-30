import { useMemo } from "react";
import {
  Box,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Paper,
  Typography,
} from "@mui/material";
import { ExperimentData } from "../../types/ExperimentData";
import { ScanParameter } from "../../types/ScanParameter";
import { resultAxes, resultIndices } from "../../utils/resultAxes";
import { formatDateTime, formatTime, hasDayBreak } from "../../utils/timeUtils";

const TIMESTAMP_KEY = "timestamp";
const MAX_ROWS = 200;

// Clamp header labels to one line. Unlike nowrap, this lets a column shrink below its
// label, so labels only get an ellipsis once the table runs out of room.
const headerLabelSx = {
  display: "-webkit-box",
  WebkitLineClamp: 1,
  WebkitBoxOrient: "vertical",
  overflow: "hidden",
  whiteSpace: "normal",
  wordBreak: "break-all",
} as const;

function formatCell(value: number | boolean | string | undefined): string {
  if (value === undefined) return "—";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return String(value);
    // Show a compact but precise representation for floats.
    return Number.isInteger(value)
      ? String(value)
      : String(Number(value.toPrecision(6)));
  }
  return String(value);
}

/**
 * Tabular view of the scalar result-channel data behind a plot window.
 *
 * Renders one row per data-point index, with the timestamp, ordinary scan axes
 * in plan order, and each result channel in this window. It consumes
 * the same (already truncated) `experimentData` that feeds `ResultChannelPlot`,
 * so no additional data fetching is required.
 */
export const ResultChannelTable = ({
  experimentData,
  channelNames,
  scanParameters: axes = [],
  scanPlan = axes,
  windowSize = null,
}: {
  experimentData: ExperimentData;
  channelNames: string[];
  scanParameters?: ScanParameter[];
  scanPlan?: ScanParameter[];
  windowSize?: number | null;
}) => {
  const columns = useMemo(
    () =>
      resultAxes(axes, scanPlan, experimentData.scan_parameters).filter(
        (axis) => !axis.realtime,
      ),
    [axes, scanPlan, experimentData.scan_parameters],
  );

  // take main device for now:
  const deviceData = experimentData?.device_data?.[0];
  // Row indices: union of data-point indices present across this window's channels.
  const allIndices = useMemo(
    () => resultIndices(deviceData.readouts.result_channels, channelNames),
    [deviceData.readouts.result_channels, channelNames],
  );

  const rowIndices = allIndices
    .slice(-Math.min(windowSize ?? MAX_ROWS, MAX_ROWS))
    .reverse();

  const timestamps = experimentData.scan_parameters[TIMESTAMP_KEY];
  const formatTimestamp = hasDayBreak(
    rowIndices.map((idx) => String(timestamps?.[idx])),
  )
    ? formatDateTime
    : formatTime;

  return (
    <>
      <TableContainer component={Paper} sx={{ maxHeight: 400, overflow: "auto" }}>
        <Table
          stickyHeader
          size="small"
          sx={{ "& .MuiTableCell-root": { px: 1, whiteSpace: "nowrap" } }}
        >
          <TableHead>
            <TableRow>
              <TableCell>#</TableCell>
              <TableCell>{TIMESTAMP_KEY}</TableCell>
              {columns.map((axis) => {
                const label = axis.name || axis.variable_id;
                return (
                  <TableCell key={axis.id} title={label}>
                    <Box sx={headerLabelSx}>{label}</Box>
                  </TableCell>
                );
              })}
              {channelNames.map((channel) => (
                <TableCell key={`channel-${channel}`} align="right" title={channel}>
                  <Box sx={headerLabelSx}>{channel}</Box>
                </TableCell>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            {rowIndices.map((idx) => {
              const key = String(idx);
              return (
                <TableRow key={idx}>
                  <TableCell>{idx}</TableCell>
                  <TableCell>
                    {timestamps?.[key] !== undefined
                      ? formatTimestamp(String(timestamps[key]))
                      : "—"}
                  </TableCell>
                  {columns.map((axis) => (
                    <TableCell key={axis.id}>
                      {formatCell(axis.observed[key])}
                    </TableCell>
                  ))}
                  {channelNames.map((channel) => (
                    <TableCell key={`channel-${channel}`} align="right">
                      {formatCell(deviceData.readouts.result_channels[channel]?.[key])}
                    </TableCell>
                  ))}
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </TableContainer>
      {rowIndices.length < allIndices.length && (
        <Typography variant="caption" color="text.secondary">
          Showing last {rowIndices.length} of {allIndices.length} rows
        </Typography>
      )}
    </>
  );
};

export default ResultChannelTable;
