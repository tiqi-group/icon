import { useContext } from "react";
import { Paper, Table, TableBody, TableCell, TableHead, TableRow } from "@mui/material";
import { ParameterDisplayGroupsContext } from "../../contexts/ParameterDisplayGroupsContext";
import type { ScanParameter } from "../../types/ScanParameter";
import { isGlobalSetting, scanParameterKey } from "../../utils/scanAxes";

/** Settings outside this experiment's parameter groups, including older unknown IDs. */
export function FixedScanSettings({ fixed }: { fixed: readonly ScanParameter[] }) {
  const { parameterDisplayGroups } = useContext(ParameterDisplayGroupsContext);
  if (!fixed.length) return null;
  const title = fixed.every(isGlobalSetting)
    ? "Fixed global settings"
    : "Fixed settings";
  const groups = Object.entries(parameterDisplayGroups);
  return (
    <Paper
      component="details"
      variant="outlined"
      sx={{
        "& summary": { cursor: "pointer", px: 1.5, py: 0.75, fontWeight: 500 },
        "& th, & td": { overflowWrap: "anywhere" },
      }}
    >
      <summary>
        {title} ({fixed.length})
      </summary>
      <Table size="small" aria-label={title}>
        <TableHead>
          <TableRow>
            <TableCell>Parameter</TableCell>
            <TableCell>Group / device</TableCell>
            <TableCell align="right">Submitted value</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {fixed.map((parameter) => {
            const key = scanParameterKey(parameter);
            const group = groups.find(([, entries]) => Object.hasOwn(entries, key));
            const metadata = group?.[1][key];
            const groupName =
              group?.[0].match(/\((.*)\)$/)?.[1] ??
              group?.[0] ??
              key.match(/parameter_group=['"]([^'"]+)['"]/)?.[1];
            return (
              <TableRow key={parameter.id}>
                <TableCell component="th" scope="row" title={key}>
                  {parameter.name || metadata?.display_name || parameter.variable_id}
                </TableCell>
                <TableCell>
                  {parameter.device?.name ??
                    (parameter.device_id != null
                      ? `Device ${parameter.device_id}`
                      : (groupName ?? key))}
                </TableCell>
                <TableCell align="right" sx={{ fontVariantNumeric: "tabular-nums" }}>
                  {String(parameter.scan_values[0])}
                  {metadata?.unit && ` ${metadata.unit}`}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </Paper>
  );
}
