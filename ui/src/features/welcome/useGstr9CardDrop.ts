import { useState, type ClipboardEvent, type DragEvent } from "react";
import { isRemoteBrowser } from "../../api/runtimeMode";
import { extractFilesFromClipboard } from "../../shared/components/fileSelectorUtils";
import type { DroppedItem } from "./useGstr9Workbook";

const REMOTE_PATHS = "Select a file on this PC to upload it. Host paths are unavailable remotely.";

function carriesFiles(event: DragEvent<HTMLElement>): boolean {
  return Array.from(event.dataTransfer.types).includes("Files");
}

function nameFromPath(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

/**
 * Drop and Ctrl+V anywhere on the GSTR-9 card, boxes included, sort mixed files into their boxes.
 * Capture-phase handlers stop the event before a box's own single-type handler sees it.
 */
export function useGstr9CardDrop(addSorted: (items: DroppedItem[], folders: string[]) => void, setMessage: (text: string) => void, disabled: boolean) {
  const [dragging, setDragging] = useState(false);

  function onDragEnterCapture(event: DragEvent<HTMLElement>) {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    event.stopPropagation();
    if (!disabled) setDragging(true);
  }

  function onDragOverCapture(event: DragEvent<HTMLElement>) {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = disabled ? "none" : "copy";
  }

  function onDragLeave(event: DragEvent<HTMLElement>) {
    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
  }

  function onDropCapture(event: DragEvent<HTMLElement>) {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    event.stopPropagation();
    setDragging(false);
    if (disabled) return;
    const items: DroppedItem[] = [];
    const folders: string[] = [];
    const fileItems = Array.from(event.dataTransfer.items ?? []).filter((item) => item.kind === "file");
    if (fileItems.length) {
      for (const item of fileItems) {
        const entry = item.webkitGetAsEntry?.();
        const file = item.getAsFile();
        if (entry?.isDirectory) folders.push(entry.name);
        else if (file) items.push({ name: file.name, file });
      }
    } else {
      for (const file of Array.from(event.dataTransfer.files)) items.push({ name: file.name, file });
    }
    addSorted(items, folders);
  }

  function onPasteCapture(event: ClipboardEvent<HTMLElement>) {
    if (disabled) return;
    const files = extractFilesFromClipboard(event);
    if (files.length) {
      event.preventDefault();
      event.stopPropagation();
      addSorted(files.map((file) => ({ name: file.name, file })), []);
      return;
    }
    if (event.target instanceof HTMLInputElement) return; // Text typed into the file panel's filter stays text.
    const paths = event.clipboardData.getData("text/plain").split(/\r?\n/).map((part) => part.trim().replace(/^"|"$/g, "")).filter(Boolean);
    if (!paths.length) return; // The box under focus explains what can be pasted.
    event.preventDefault();
    event.stopPropagation();
    if (isRemoteBrowser()) {
      setMessage(REMOTE_PATHS);
      return;
    }
    addSorted(paths.map((path) => ({ name: nameFromPath(path), path })), []);
  }

  return { dragging: dragging && !disabled, handlers: { onDragEnterCapture, onDragOverCapture, onDragLeave, onDropCapture, onPasteCapture } };
}
