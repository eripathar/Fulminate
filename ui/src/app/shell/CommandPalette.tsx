import { useEffect, useMemo, useRef, useState } from "react";
import { useModalAccessibility } from "../../shared/hooks/useModalAccessibility";
import { getCommandMode, searchCommands } from "../commands/commandSearch";
import type { WorkspaceCommand } from "../commands/commandTypes";
import { useModuleRegistry } from "../modules/useModuleRegistry";
import { WorkspaceIcon } from "./WorkspaceIcon";

type CommandPaletteProps = {
  isOpen: boolean;
  commands: WorkspaceCommand[];
  onClose: () => void;
  onExecute: (command: WorkspaceCommand) => void;
};

function buildSections(commands: WorkspaceCommand[]) {
  const grouped = new Map<string, WorkspaceCommand[]>();
  for (const command of commands) {
    const bucket = grouped.get(command.group) ?? [];
    bucket.push(command);
    grouped.set(command.group, bucket);
  }
  return [...grouped.entries()];
}

export function CommandPalette({ isOpen, commands, onClose, onExecute }: CommandPaletteProps) {
  const { hasModule } = useModuleRegistry();
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const modalRef = useModalAccessibility<HTMLDivElement>({ onClose, enabled: isOpen });

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    setQuery("");
    setActiveIndex(0);
    window.setTimeout(() => inputRef.current?.focus(), 0);
  }, [isOpen]);

  const visibleCommands = useMemo(
    () => commands.filter((command) => !command.requiredModule || hasModule(command.requiredModule)),
    [commands, hasModule],
  );
  const results = useMemo(() => searchCommands(visibleCommands, query), [query, visibleCommands]);
  const flattenedResults = useMemo(() => results.map((entry) => entry.command), [results]);
  const sections = useMemo(() => buildSections(flattenedResults), [flattenedResults]);
  const mode = getCommandMode(query);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  if (!isOpen) {
    return null;
  }

  const executeAtIndex = (index: number) => {
    const target = flattenedResults[index];
    if (!target) {
      return;
    }
    onExecute(target);
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!flattenedResults.length) {
        return;
      }
      setActiveIndex((current) => (current + 1) % flattenedResults.length);
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      if (!flattenedResults.length) {
        return;
      }
      setActiveIndex((current) => (current - 1 + flattenedResults.length) % flattenedResults.length);
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      executeAtIndex(activeIndex);
      return;
    }
  };

  let runningIndex = -1;

  return (
    <div className="command-palette-backdrop" role="presentation" onClick={onClose}>
      <div
        className="command-palette glass-panel"
        ref={modalRef}
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="glass-panel__shine" />
        <div className="command-palette__input-row">
          <WorkspaceIcon name={mode === "navigate" ? "globe" : "search"} className="command-palette__input-icon" />
          <input
            ref={inputRef}
            className="command-palette__input"
            type="text"
            aria-label={mode === "navigate" ? "Type a portal page" : "Type a command or search"}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={mode === "navigate" ? "Type a portal page..." : "Type a command or search..."}
          />
        </div>
        <div className="command-palette__list">
          {flattenedResults.length ? (
            sections.map(([section, sectionCommands]) => (
              <section key={section} className="command-palette__section">
                <header className="command-palette__section-title">{section}</header>
                <div className="command-palette__section-body">
                  {sectionCommands.map((command) => {
                    runningIndex += 1;
                    const itemIndex = runningIndex;
                    const isActive = itemIndex === activeIndex;
                    return (
                      <button
                        key={command.id}
                        type="button"
                        className={`command-palette__item${isActive ? " command-palette__item--active" : ""}`}
                        onMouseEnter={() => setActiveIndex(itemIndex)}
                        onClick={() => onExecute(command)}
                      >
                        <span className="command-palette__label">{command.label}</span>
                        <span className="command-palette__meta">{command.mode === "navigate" ? "Portal" : command.group}</span>
                      </button>
                    );
                  })}
                </div>
              </section>
            ))
          ) : (
            <div className="command-palette__empty">
              {mode === "navigate" ? "No portal pages matched. Try /ecl or /returns dashboard." : "No commands matched. Try gstr 1, 2b vs books, or ecl."}
            </div>
          )}
        </div>
        <div className="command-palette__footer">
          <span>Enter run</span>
          <span>Esc close</span>
          <span>/ portal navigation</span>
        </div>
      </div>
    </div>
  );
}
