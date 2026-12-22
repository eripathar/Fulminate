import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import type { GuideGroup } from "./workflows";

type Props = {
  completed: ReadonlySet<string>;
  groups: { group: GuideGroup; available: boolean }[];
  onChoose: (group: GuideGroup) => void;
  onClose: () => void;
};

export function WorkflowChooser({ completed, groups, onChoose, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    element.showModal();
    return () => element.close();
  }, []);

  return createPortal(
    <dialog className="fulminate-workflow-dialog" aria-label="Workflow help" ref={dialog} onCancel={(event) => {
      event.preventDefault();
      onClose();
    }}>
      <header><button type="button" className="pill-button" onClick={onClose}>Close</button></header>
      <div className="fulminate-workflow-list">
        {groups.map(({ group, available }) => {
          const finished = completed.has(group.label);
          return (
            <button key={group.label} type="button" className="fulminate-workflow-option" disabled={!available} onClick={() => onChoose(group)}>
              <strong className="fulminate-workflow-label">{group.label}</strong>
              <span className="fulminate-workflow-detail">{available ? group.description : "Unavailable in this workspace."}</span>
              <span className="fulminate-workflow-card-footer">
                {finished && available ? <span className="fulminate-workflow-complete">Completed</span> : null}
                <span className="fulminate-workflow-action">{!available ? "Unavailable" : finished ? "Replay" : "Start"}</span>
              </span>
            </button>
          );
        })}
      </div>
    </dialog>,
    document.body,
  );
}
