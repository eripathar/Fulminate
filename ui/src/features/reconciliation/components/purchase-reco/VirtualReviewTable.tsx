import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type UIEvent,
} from "react";

const PAGE_SIZE = 200;
const MAX_CACHE_PAGES = 5;
const OVERSCAN = 8;
const MAX_MOUNTED_ROWS = 80;
const ROW_HEIGHT = 41;

type PositionedRow = { position: number; row_key: string };

type Props<T extends PositionedRow> = {
  total: number;
  columns: ReactNode;
  footer?: ReactNode;
  loadPage: (start: number, limit: number) => Promise<T[]>;
  renderRow: (row: T) => ReactNode;
  ariaLabel: string;
};

export function VirtualReviewTable<T extends PositionedRow>({
  total,
  columns,
  footer,
  loadPage,
  renderRow,
  ariaLabel,
}: Props<T>) {
  const cacheRef = useRef(new Map<number, readonly T[]>());
  const pendingRef = useRef(new Set<number>());
  const frameRef = useRef<number | null>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const focusedPositionRef = useRef<number | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportHeight, setViewportHeight] = useState(260);
  const [cacheVersion, setCacheVersion] = useState(0);
  const [loadError, setLoadError] = useState("");

  const requestPage = useCallback(async (pageStart: number) => {
    if (pageStart < 0 || pageStart >= total || cacheRef.current.has(pageStart) || pendingRef.current.has(pageStart)) return;
    pendingRef.current.add(pageStart);
    try {
      const rows = Object.freeze(await loadPage(pageStart, PAGE_SIZE).then((items) => [...items]));
      const cache = cacheRef.current;
      cache.delete(pageStart);
      cache.set(pageStart, rows);
      while (cache.size > MAX_CACHE_PAGES) {
        const focusedPage = focusedPositionRef.current === null
          ? null
          : Math.floor(focusedPositionRef.current / PAGE_SIZE) * PAGE_SIZE;
        const oldest = [...cache.keys()].find((candidate) => candidate !== focusedPage);
        if (oldest === undefined) break;
        cache.delete(oldest);
      }
      setLoadError("");
      setCacheVersion((value) => value + 1);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Could not load review rows.");
    } finally {
      pendingRef.current.delete(pageStart);
    }
  }, [loadPage, total]);

  useEffect(() => {
    cacheRef.current.clear();
    pendingRef.current.clear();
    setCacheVersion((value) => value + 1);
    void requestPage(0);
  }, [requestPage]);

  useEffect(() => {
    const node = wrapRef.current;
    if (!node) return;
    const observer = new ResizeObserver(() => setViewportHeight(node.clientHeight || 260));
    observer.observe(node);
    setViewportHeight(node.clientHeight || 260);
    return () => observer.disconnect();
  }, []);

  let first = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN);
  let last = Math.min(total, Math.ceil((scrollTop + viewportHeight) / ROW_HEIGHT) + OVERSCAN);
  if (last - first > MAX_MOUNTED_ROWS) last = first + MAX_MOUNTED_ROWS;
  const focused = focusedPositionRef.current;
  const focusedOutsideWindow = focused !== null && (focused < first || focused >= last);
  if (focusedOutsideWindow && last - first >= MAX_MOUNTED_ROWS) {
    if (focused < first) last -= 1;
    else first += 1;
  }

  const positions: number[] = [];
  for (let position = first; position < last; position += 1) {
    positions.push(position);
  }
  if (focusedOutsideWindow) positions.push(focused);
  positions.sort((left, right) => left - right);

  const visible: Array<{ position: number; row?: T }> = [];
  for (const position of positions) {
    const pageStart = Math.floor(position / PAGE_SIZE) * PAGE_SIZE;
    const row = cacheRef.current.get(pageStart)?.[position - pageStart];
    visible.push({ position, row });
  }
  void cacheVersion;

  useEffect(() => {
    if (total === 0) return;
    const firstPage = Math.floor(first / PAGE_SIZE) * PAGE_SIZE;
    const lastPage = Math.floor(Math.max(first, last - 1) / PAGE_SIZE) * PAGE_SIZE;
    void requestPage(firstPage);
    if (lastPage !== firstPage) void requestPage(lastPage);
    void requestPage(firstPage - PAGE_SIZE);
    void requestPage(lastPage + PAGE_SIZE);
  }, [first, last, requestPage, total]);

  function handleScroll(event: UIEvent<HTMLDivElement>) {
    const next = event.currentTarget.scrollTop;
    if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
    frameRef.current = requestAnimationFrame(() => {
      frameRef.current = null;
      setScrollTop(next);
    });
  }

  return (
    <>
      <div
        ref={wrapRef}
        className="purchase-table-wrap purchase-prologue-table-wrap"
        onScroll={handleScroll}
        onFocusCapture={(event) => {
          const row = (event.target as HTMLElement).closest<HTMLElement>("[data-review-position]");
          focusedPositionRef.current = row ? Number(row.dataset.reviewPosition) : null;
        }}
        onBlurCapture={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) focusedPositionRef.current = null;
        }}
      >
        <table className="purchase-table purchase-prologue-table" aria-label={ariaLabel}>
          <thead>{columns}</thead>
          <tbody>
            {visible.flatMap(({ position, row }, index) => {
              const previous = index === 0 ? -1 : visible[index - 1].position;
              const gap = position - previous - 1;
              return [
                gap > 0 ? <tr key={`spacer-${previous + 1}`} aria-hidden="true"><td colSpan={99} style={{ height: gap * ROW_HEIGHT, padding: 0, border: 0 }} /></tr> : null,
                <tr key={row?.row_key ?? `loading-${position}`} data-review-position={position} aria-busy={!row}>
                  {row ? renderRow(row) : <td colSpan={99} style={{ height: ROW_HEIGHT, padding: 0 }} />}
                </tr>,
              ];
            })}
            {visible.length > 0 && visible[visible.length - 1].position + 1 < total
              ? <tr aria-hidden="true"><td colSpan={99} style={{ height: (total - visible[visible.length - 1].position - 1) * ROW_HEIGHT, padding: 0, border: 0 }} /></tr>
              : null}
          </tbody>
          {footer ? <tfoot>{footer}</tfoot> : null}
        </table>
      </div>
      {loadError ? (
        <div className="purchase-inline-error">
          {loadError}{" "}
          <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => void requestPage(Math.floor(first / PAGE_SIZE) * PAGE_SIZE)}>
            Retry
          </button>
        </div>
      ) : null}
    </>
  );
}
