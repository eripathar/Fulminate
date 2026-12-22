import { createContext, useContext } from "react";
import { CirclePause } from "lucide-react";
import "../../styles/workflow-activity.css";

// The owning prompt supplies this flag. It never decides backend job state.
export const WorkflowWaitingContext = createContext(false);

export function WorkflowWaitingStatus() {
  const waiting = useContext(WorkflowWaitingContext);
  return waiting ? <p className="workflow-activity__attention" role="status"><CirclePause aria-hidden="true" />Awaiting user action</p> : null;
}
