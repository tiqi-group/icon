import { useId, useMemo } from "react";
import { Paper } from "@mui/material";
import ChevronRightIcon from "@mui/icons-material/ChevronRight";
import { ExperimentMetadata } from "../../types/ExperimentMetadata";
import {
  SavedScanParameter,
  resultScanIdentity,
  resultScanKey,
  resultScanSpacing,
  scanBounds,
} from "../../utils/resultScanParameters";
import "./ResultScanParameters.css";

function SavedField({
  label,
  value,
  unit,
  helperText,
}: {
  label: string;
  value: string;
  unit?: string;
  helperText?: string;
}) {
  const labelId = useId();
  return (
    <div className="result-scan-field">
      <dt id={labelId}>{unit ? `${label} (${unit})` : label}</dt>
      <dd aria-labelledby={labelId}>{value}</dd>
      {helperText && <small>{helperText}</small>}
    </div>
  );
}

/** A read-only summary derived from the job’s submitted scan values. */
export function ResultScanParameters({
  parameters,
  scanParameters,
  experimentId,
}: {
  parameters: ExperimentMetadata["parameters"];
  scanParameters: SavedScanParameter[];
  experimentId?: string;
}) {
  const scans = useMemo(
    () =>
      scanParameters.flatMap((scan, index) =>
        scan.realtime
          ? []
          : [
              {
                scan,
                index,
                identity: resultScanIdentity(scan, parameters, experimentId),
                bounds: scanBounds(scan.scan_values),
                spacing: resultScanSpacing(scan.scan_values),
              },
            ],
      ),
    [scanParameters, parameters, experimentId],
  );
  if (!scans.length) return null;
  return (
    <Paper
      component="details"
      open
      variant="outlined"
      aria-label="Scan Parameters"
      className="result-scan-frame"
      sx={(theme) => ({
        borderColor: "var(--scan-frame)",
        borderRadius: "2px",
        color: "var(--scan-text)",
        "--scan-frame": "#9ba4ad",
        "--scan-rule": "#d1d7dc",
        "--scan-header": "#e6e8eb",
        "--scan-labels": "#f7f8fa",
        "--scan-active": "#edf1f4",
        "--scan-text": "#202b35",
        "--scan-muted": "#52616e",
        "--scan-focus": theme.palette.primary.main,
        ...theme.applyStyles("dark", {
          "--scan-frame": "#647383",
          "--scan-rule": "#40505f",
          "--scan-header": "#29343f",
          "--scan-labels": "#222d37",
          "--scan-active": "#303f4d",
          "--scan-text": "#edf2f6",
          "--scan-muted": "#b6c4d1",
          "--scan-focus": "#90caf9",
        }),
      })}
    >
      <summary className="result-scan-summary result-scan-heading">
        <ChevronRightIcon fontSize="small" aria-hidden="true" />
        <strong>Scan Parameters</strong>
        <span className="result-scan-total">
          {scans.length} {scans.length === 1 ? "scan" : "scans"}
        </span>
      </summary>
      <div
        className="result-scan-columns result-scan-column-headings"
        aria-hidden="true"
      >
        <span className="result-scan-column-scan">Scan</span>
        <span>Parameter</span>
        <span>Namespace</span>
        <span>Group / device</span>
        <span className="result-scan-points">Points</span>
      </div>
      {scans.map(({ scan, index, identity, bounds, spacing }) => {
        const span = bounds ? bounds[1] - bounds[0] : NaN;
        const center = bounds
          ? Number.isFinite(span)
            ? bounds[0] + span / 2
            : bounds[0] / 2 + bounds[1] / 2
          : NaN;
        return (
          <details
            key={scan.id ?? resultScanKey(scan)}
            aria-label={`Scan ${index + 1}`}
            className="result-scan-row"
          >
            <summary className="result-scan-summary result-scan-columns">
              <span className="result-scan-axis">
                <ChevronRightIcon fontSize="small" aria-hidden="true" />
                <span className="result-scan-narrow">Scan </span>
                {index + 1}
              </span>
              <strong className="result-scan-parameter" title={scan.variable_id}>
                {identity.name}
              </strong>
              <span className="result-scan-namespace" title={identity.namespace}>
                <span className="result-scan-narrow result-scan-cell-label">
                  Namespace{" "}
                </span>
                {identity.namespaceLabel}
              </span>
              <span className="result-scan-group">
                <span className="result-scan-narrow result-scan-cell-label">
                  {identity.groupLabel}{" "}
                </span>
                {identity.group}
              </span>
              <span className="result-scan-points">
                {scan.scan_values.length}
                <span className="result-scan-narrow">
                  {" "}
                  {scan.scan_values.length === 1 ? "point" : "points"}
                </span>
              </span>
            </summary>
            <div
              className={
                bounds
                  ? "result-scan-details"
                  : "result-scan-details result-scan-details-categorical"
              }
            >
              <dl className="result-scan-range">
                {bounds ? (
                  <>
                    <SavedField
                      label="Min"
                      value={String(bounds[0])}
                      unit={identity.unit}
                    />
                    <SavedField
                      label="Max"
                      value={String(bounds[1])}
                      unit={identity.unit}
                    />
                  </>
                ) : (
                  <SavedField
                    label="Values"
                    value={
                      scan.scan_values.length
                        ? scan.scan_values
                            .map((value) =>
                              typeof value === "string"
                                ? JSON.stringify(value)
                                : String(value),
                            )
                            .join(", ")
                        : "Range unavailable"
                    }
                  />
                )}
              </dl>
              <dl className="result-scan-metrics">
                <SavedField label="Span" value={spacing.span} unit={identity.unit} />
                <SavedField
                  label="Center"
                  value={Number.isFinite(center) ? String(center) : "Unavailable"}
                  unit={identity.unit}
                />
                <SavedField
                  label="Step size"
                  value={spacing.step}
                  unit={
                    Number.isFinite(Number(spacing.step)) ? identity.unit : undefined
                  }
                  helperText={
                    spacing.reordered ? "Grid spacing; scan order varies" : undefined
                  }
                />
              </dl>
              {(identity.namespace !== identity.namespaceLabel ||
                identity.groupFromIdentifier) && (
                <div className="result-scan-provenance">
                  {identity.namespace !== identity.namespaceLabel && (
                    <span>
                      <strong>Saved namespace</strong> {identity.namespace}
                    </span>
                  )}
                  {identity.groupFromIdentifier && (
                    <span>Group from saved parameter ID</span>
                  )}
                </div>
              )}
            </div>
          </details>
        );
      })}
    </Paper>
  );
}
