import Typography from "@mui/material/Typography";
import { useContext } from "react";
import { ParameterGroupDisplay } from "../components/ParameterGroupDisplay";
import { AccordionSummary, AccordionDetails } from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { ParameterDisplayGroupsContext } from "../contexts/ParameterDisplayGroupsContext";
import { RememberedAccordion } from "../components/RememberedAccordion";
import { isGlobalNamespace } from "../utils/experimentUtils";

const ParameterPage = () => {
  const { parameterNamespaceToDisplayGroups, parameterDisplayGroups } = useContext(
    ParameterDisplayGroupsContext,
  );

  // Experiment parameters are shown in the experiment details
  const globalNamespaces = Object.entries(parameterNamespaceToDisplayGroups).filter(
    ([namespace]) => isGlobalNamespace(namespace),
  );

  return (
    <>
      {globalNamespaces.flatMap(([namespace, displayGroupList]) =>
        displayGroupList.map((displayGroup) => {
          const groupKey = `${namespace} (${displayGroup})`;
          return (
            <RememberedAccordion
              key={groupKey}
              storageKey="expandedGlobalParameterGroups"
              name={groupKey}
              disableGutters
              square
              slotProps={{ transition: { unmountOnExit: true } }}
            >
              <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ m: 0 }}>
                <div>
                  <Typography variant="h6">{displayGroup}</Typography>
                  {globalNamespaces.length > 1 && (
                    <Typography variant="body2">{namespace}</Typography>
                  )}
                </div>
              </AccordionSummary>
              <AccordionDetails sx={{ m: 0 }}>
                <ParameterGroupDisplay
                  namespace={namespace}
                  displayGroup={displayGroup}
                  parameters={parameterDisplayGroups[groupKey] || {}}
                />
              </AccordionDetails>
            </RememberedAccordion>
          );
        }),
      )}
    </>
  );
};

export default ParameterPage;
