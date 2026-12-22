import { Component, type ErrorInfo, type ReactNode } from "react";

type OptionalModuleBoundaryProps = {
  moduleName: string;
  children: ReactNode;
};

type OptionalModuleBoundaryState = {
  failed: boolean;
};

export class OptionalModuleBoundary extends Component<OptionalModuleBoundaryProps, OptionalModuleBoundaryState> {
  state: OptionalModuleBoundaryState = { failed: false };

  static getDerivedStateFromError(): OptionalModuleBoundaryState {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`Optional ${this.props.moduleName} UI failed to load.`, error.name, info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <section className="glass-panel ui-panel" role="alert">
        <h2>{this.props.moduleName} UI could not load</h2>
        <p>Restart the app to retry this optional module.</p>
        <button className="pill-button" type="button" onClick={() => window.location.reload()}>
          Reload app
        </button>
      </section>
    );
  }
}
