import { useEffect, useRef, useState } from "react";
import { WorkflowChooser } from "./WorkflowChooser";
import { availableChoices, createWalkthrough } from "./walkthrough";
import { groups, type GuideGroup } from "./workflows";
import "driver.js/dist/driver.css";
import "./dashboard-help.css";

type Props = { onClose: () => void; onOverview: () => void };
const completed = new Set<string>();

export default function DashboardHelp(props: Props) {
  const callbacks = useRef(props);
  callbacks.current = props;
  const walkthrough = useRef<ReturnType<typeof createWalkthrough> | undefined>(undefined);
  const [chooserOpen, setChooserOpen] = useState(true);

  useEffect(() => {
    const guide = createWalkthrough({
      showChooser: () => setChooserOpen(true),
      onClose: () => callbacks.current.onClose(),
      onOverview: () => callbacks.current.onOverview(),
      completed,
    });
    walkthrough.current = guide;
    return () => {
      walkthrough.current = undefined;
      guide.dispose();
    };
  }, []);

  function choose(group: GuideGroup) {
    setChooserOpen(false);
    walkthrough.current?.choose(group);
  }

  if (!chooserOpen) return null;
  return <WorkflowChooser
    completed={completed}
    groups={groups.map((group) => ({ group, available: availableChoices(group).length > 0 }))}
    onChoose={choose}
    onClose={props.onClose}
  />;
}
