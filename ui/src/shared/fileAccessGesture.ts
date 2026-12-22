export type FileAccessAction = "open" | "reveal" | null;

type FileAccessGestureEvent = Pick<MouseEvent, "ctrlKey" | "metaKey" | "shiftKey">;

/**
 * Resolve the cross-platform shortcut used to access a downloaded file.
 * Shift intentionally wins when several modifiers are held.
 */
export function getFileAccessAction(event: FileAccessGestureEvent): FileAccessAction {
  if (event.shiftKey) return "reveal";
  if (event.ctrlKey || event.metaKey) return "open";
  return null;
}
