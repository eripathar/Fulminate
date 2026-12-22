import { UserRoundPen } from "lucide-react";

export type PortalExecutionOptionsState = {
  withLogin: boolean;
  showBrowser: boolean;
  keepBrowserOpen?: boolean;
  saveScreenshots: boolean;
};

export function PortalExecutionOptions({
  loginClientLabel = "",
  onChange,
  onChangeLoginClient,
  options,
}: {
  loginClientLabel?: string;
  onChange: (changes: Partial<PortalExecutionOptionsState>) => void;
  onChangeLoginClient?: () => void;
  options: PortalExecutionOptionsState;
}) {
  return <>
    <span className="search-tp-with-login-control">
      <label title={options.withLogin ? "Using GST portal login" : "Run without GST portal login"}>
        <input type="checkbox" checked={options.withLogin} onChange={(event) => onChange({ withLogin: event.target.checked })} />
        <span>{loginClientLabel ? <>With Login - <strong className="search-tp-login-client-name">{loginClientLabel}</strong></> : "With Login"}</span>
      </label>
      {loginClientLabel && onChangeLoginClient ? (
        <button className="search-tp-change-client" type="button" title="Change client" aria-label="Change login client" onClick={onChangeLoginClient}>
          <UserRoundPen size={15} />
        </button>
      ) : null}
    </span>
    <label>
      <input type="checkbox" checked={options.showBrowser} onChange={(event) => onChange({ showBrowser: event.target.checked })} />
      <span>Show Browser</span>
    </label>
    {options.keepBrowserOpen !== undefined ? <label>
      <input type="checkbox" checked={options.keepBrowserOpen} onChange={(event) => onChange({ keepBrowserOpen: event.target.checked, ...(event.target.checked ? { showBrowser: true } : {}) })} />
      <span>Keep Browser Open</span>
    </label> : null}
    <label>
      <input type="checkbox" checked={options.saveScreenshots} onChange={(event) => onChange({ saveScreenshots: event.target.checked })} />
      <span>Save screenshots</span>
    </label>
  </>;
}
