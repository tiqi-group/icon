import { useContext, useEffect, useState } from "react";
import {
  Button,
  Card,
  CardContent,
  FormControl,
  Grid,
  InputLabel,
  MenuItem,
  Select,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  TextField,
  Typography,
  Accordion,
  AccordionSummary,
  AccordionDetails,
  Alert,
} from "@mui/material";
import { ExpandMore } from "@mui/icons-material";
import { useNotifications } from "@toolpad/core";
import { ExperimentData, FitResult } from "../../types/ExperimentData";
import { ScanParameter } from "../../types/ScanParameter";
import { runMethod } from "../../socket";
import { useBrowserSetting } from "../../hooks/useBrowserSetting";
import { ParameterDisplayGroupsContext } from "../../contexts/ParameterDisplayGroupsContext";
import {
  FIT_DEFAULT_UPDATE_PARAM,
  FIT_PARAM_NAMES,
  FIT_TYPES,
} from "../../utils/fitFunctions";
import { numberValid } from "../../utils/numberValid";
import { getParameterBoundsById } from "../../utils/scanUtils";

const DEFAULT_FUNC_TYPE = "lorentzian";

interface FitPanelProps {
  jobId: string;
  experimentSourceId: number;
  experimentData: ExperimentData;
  clickedX: number | null;
  scanParameters?: ScanParameter[];
}

export default function FitPanel({
  jobId,
  experimentSourceId,
  experimentData,
  clickedX,
  scanParameters = [],
}: FitPanelProps) {
  const notifications = useNotifications();
  // Take main device for now:
  const deviceData = experimentData?.device_data?.[0];
  const deviceId = deviceData?.device_id;
  const channelNames = Object.keys(deviceData?.readouts?.result_channels ?? []);
  // The channel and model are remembered per experiment
  const [storedChannel, setSelectedChannel] = useBrowserSetting<string>(
    `fitChannel_${experimentSourceId}`,
    "",
  );
  const selectedChannel = channelNames.includes(storedChannel)
    ? storedChannel
    : (channelNames[0] ?? "");
  const [storedFuncType, setFuncType] = useBrowserSetting<string>(
    `fitModel_${experimentSourceId}`,
    DEFAULT_FUNC_TYPE,
  );
  const funcType = FIT_TYPES.some((ft) => ft === storedFuncType)
    ? storedFuncType
    : DEFAULT_FUNC_TYPE;
  const [xMin, setXMin] = useState<string>("");
  const [xMax, setXMax] = useState<string>("");
  const [initOverrides, setInitOverrides] = useState<Record<string, string>>({});
  const [fitting, setFitting] = useState(false);

  const [updateParamId, setUpdateParamId] = useState<string>("");
  const [updateValue, setUpdateValue] = useState<string>("");

  // Validate the update value like the Parameters page does: a complete number
  // within the parameter's min/max bounds, or nothing is sent.
  const { parameterDisplayGroups } = useContext(ParameterDisplayGroupsContext);
  const updateBounds = getParameterBoundsById(updateParamId, parameterDisplayGroups);
  const updateValueIsNumber = numberValid(
    updateValue,
    Number.NEGATIVE_INFINITY,
    Number.POSITIVE_INFINITY,
  );
  const updateValueValid = numberValid(
    updateValue,
    updateBounds.min ?? Number.NEGATIVE_INFINITY,
    updateBounds.max ?? Number.POSITIVE_INFINITY,
  );
  const updateValueError = updateValue !== "" && !updateValueValid;
  const updateErrorText = !updateValueIsNumber
    ? "Not a valid number"
    : updateBounds.min !== null && updateBounds.max !== null
      ? `Allowed: ${updateBounds.min} to ${updateBounds.max}`
      : updateBounds.min !== null
        ? `Allowed: ≥ ${updateBounds.min}`
        : `Allowed: ≤ ${updateBounds.max}`;

  // Reset form state when switching jobs
  useEffect(() => {
    setInitOverrides({});
    setXMin("");
    setXMax("");
    setUpdateParamId("");
    setUpdateValue("");
  }, [jobId]);

  const fit: FitResult | undefined = deviceData?.fits?.[selectedChannel];
  const paramNames = FIT_PARAM_NAMES[funcType] ?? [];

  // Non-realtime scan parameters (the ones relevant for fitting)
  const ordinaryScanParams = scanParameters.filter((sp) => !sp.realtime);

  // Pre-fill update parameter and value when a new fit arrives
  const defaultParam = fit?.success
    ? FIT_DEFAULT_UPDATE_PARAM[fit.func_type]
    : undefined;
  const defaultValue =
    defaultParam && fit?.result && defaultParam in fit.result
      ? fit.result[defaultParam]
      : undefined;

  useEffect(() => {
    if (!fit?.success) return;
    if (ordinaryScanParams.length > 0 && !updateParamId) {
      setUpdateParamId(ordinaryScanParams[0].variable_id);
    }
    if (defaultValue !== undefined) {
      setUpdateValue(String(defaultValue));
    }
  }, [fit?.success, defaultValue]);

  // Pre-fill x0 from click (only if user hasn't touched x0 at all)
  const effectiveInit = { ...initOverrides };
  if (clickedX !== null && paramNames.includes("x0") && !("x0" in initOverrides)) {
    effectiveInit["x0"] = String(clickedX);
  }

  const handleFit = () => {
    setFitting(true);
    const xRange =
      xMin !== "" && xMax !== "" ? [parseFloat(xMin), parseFloat(xMax)] : null;

    const init: Record<string, number> = {};
    for (const [key, val] of Object.entries(effectiveInit)) {
      if (val !== "") init[key] = parseFloat(val);
    }

    if (deviceId) {
      runMethod(
        "data.run_fit",
        [],
        {
          job_id: Number(jobId),
          device_id: deviceId,
          result_channel: selectedChannel,
          func_type: funcType,
          x_range: xRange,
          init: Object.keys(init).length > 0 ? init : null,
        },
        () => setFitting(false),
      );
    }
  };

  const handleDelete = () => {
    if (deviceId) {
      runMethod("data.delete_fit", [], {
        job_id: Number(jobId),
        result_channel: selectedChannel,
        device_id: deviceId,
      });
    }
  };

  const handleUpdateParameter = () => {
    if (!updateParamId || !updateValueValid) return;
    const displayName =
      ordinaryScanParams.find((sp) => sp.variable_id === updateParamId)?.name ??
      updateParamId;
    runMethod(
      "parameters.update_parameter_by_id",
      [updateParamId, parseFloat(updateValue)],
      {},
      () =>
        notifications.show(`Updated ${displayName} to ${updateValue}`, {
          autoHideDuration: 3000,
          severity: "success",
        }),
    );
  };

  return (
    <Card>
      <CardContent>
        <Typography variant="h6" gutterBottom>
          Curve Fitting
        </Typography>

        <Grid container spacing={2} alignItems="center">
          <Grid size={{ xs: 12, sm: 4 }}>
            <FormControl fullWidth size="small">
              <InputLabel>Channel</InputLabel>
              <Select
                value={selectedChannel}
                label="Channel"
                onChange={(e) => setSelectedChannel(e.target.value)}
              >
                {channelNames.map((ch) => (
                  <MenuItem key={ch} value={ch}>
                    {ch}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>

          <Grid size={{ xs: 12, sm: 4 }}>
            <FormControl fullWidth size="small">
              <InputLabel>Model</InputLabel>
              <Select
                value={funcType}
                label="Model"
                onChange={(e) => {
                  setFuncType(e.target.value);
                  setInitOverrides({});
                }}
              >
                {FIT_TYPES.map((ft) => (
                  <MenuItem key={ft} value={ft}>
                    {ft}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>

          <Grid size={{ xs: 6, sm: 2 }}>
            <TextField
              size="small"
              label="X min"
              type="number"
              fullWidth
              value={xMin}
              onChange={(e) => setXMin(e.target.value)}
            />
          </Grid>
          <Grid size={{ xs: 6, sm: 2 }}>
            <TextField
              size="small"
              label="X max"
              type="number"
              fullWidth
              value={xMax}
              onChange={(e) => setXMax(e.target.value)}
            />
          </Grid>
        </Grid>

        <Accordion sx={{ mt: 1 }}>
          <AccordionSummary expandIcon={<ExpandMore />}>
            <Typography variant="body2">Initial parameter overrides</Typography>
          </AccordionSummary>
          <AccordionDetails>
            <Grid container spacing={1}>
              {paramNames.map((name) => (
                <Grid size={{ xs: 6, sm: 3 }} key={name}>
                  <TextField
                    size="small"
                    label={name}
                    type="number"
                    fullWidth
                    value={effectiveInit[name] ?? ""}
                    onChange={(e) =>
                      setInitOverrides((prev) => ({
                        ...prev,
                        [name]: e.target.value,
                      }))
                    }
                  />
                </Grid>
              ))}
            </Grid>
            {clickedX !== null && paramNames.includes("x0") && (
              <Typography variant="caption" sx={{ mt: 1, display: "block" }}>
                Clicked x = {clickedX.toFixed(4)} (used as x0 hint if not overridden)
              </Typography>
            )}
          </AccordionDetails>
        </Accordion>

        <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
          <Button
            variant="contained"
            onClick={handleFit}
            disabled={fitting || !selectedChannel}
          >
            {fitting ? "Fitting..." : "Run Fit"}
          </Button>
          {fit && (
            <Button variant="outlined" color="error" onClick={handleDelete}>
              Delete Fit
            </Button>
          )}
        </div>

        {fit && (
          <div style={{ marginTop: 16 }}>
            {!fit.success && (
              <Alert severity="error" sx={{ mb: 1 }}>
                {fit.message}
              </Alert>
            )}
            {fit.success && (
              <>
                <Typography variant="subtitle2">
                  Fit Results ({fit.func_type})
                </Typography>
                <Table size="small" sx={{ maxWidth: 400 }}>
                  <TableHead>
                    <TableRow>
                      <TableCell>Parameter</TableCell>
                      <TableCell>Value</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {Object.entries(fit.result).map(([key, val]) => (
                      <TableRow key={key}>
                        <TableCell>{key}</TableCell>
                        <TableCell>{val.toFixed(6)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>

                <Typography variant="subtitle2" sx={{ mt: 1 }}>
                  Goodness of Fit
                </Typography>
                <Table size="small" sx={{ maxWidth: 400 }}>
                  <TableBody>
                    {Object.entries(fit.goodness).map(([key, val]) => (
                      <TableRow key={key}>
                        <TableCell>{key}</TableCell>
                        <TableCell>{val.toFixed(6)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>

                <Typography variant="subtitle2" sx={{ mt: 2 }}>
                  Update Parameter
                </Typography>
                <Grid container spacing={1} alignItems="center" sx={{ mt: 0.5 }}>
                  <Grid size={{ xs: 5 }}>
                    <FormControl fullWidth size="small">
                      <InputLabel>Parameter</InputLabel>
                      <Select
                        value={updateParamId}
                        label="Parameter"
                        onChange={(e) => setUpdateParamId(e.target.value)}
                      >
                        {ordinaryScanParams.map((sp) => (
                          <MenuItem key={sp.variable_id} value={sp.variable_id}>
                            {sp.name}
                          </MenuItem>
                        ))}
                      </Select>
                    </FormControl>
                  </Grid>
                  <Grid size={{ xs: 4 }}>
                    <TextField
                      size="small"
                      label="Value"
                      type="number"
                      fullWidth
                      value={updateValue}
                      onChange={(e) => setUpdateValue(e.target.value)}
                      error={updateValueError}
                      helperText={updateValueError ? updateErrorText : undefined}
                      slotProps={{
                        input: {
                          inputProps: {
                            min: updateBounds.min ?? undefined,
                            max: updateBounds.max ?? undefined,
                          },
                        },
                      }}
                    />
                  </Grid>
                  <Grid size={{ xs: 3 }}>
                    <Button
                      variant="outlined"
                      size="small"
                      onClick={handleUpdateParameter}
                      disabled={!updateParamId || !updateValueValid}
                    >
                      Update
                    </Button>
                  </Grid>
                </Grid>
              </>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
