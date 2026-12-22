import { Component, Suspense, type ReactNode } from "react";

type Props = { label: string; children: ReactNode; resetKey?: string; onClose?: () => void; failureMessage?: string };

export class LazyFeatureBoundary extends Component<Props, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidUpdate(previous: Props) {
    if (this.state.failed && previous.resetKey !== this.props.resetKey) {
      this.setState({ failed: false });
    }
  }

  render() {
    if (this.state.failed) {
      return (
        <section className="glass-panel ui-panel" role="alert">
          <p>{this.props.failureMessage ?? `${this.props.label} could not load. Other screens remain available.`}</p>
          {this.props.onClose ? <button className="pill-button" type="button" onClick={this.props.onClose}>Close</button> : null}
        </section>
      );
    }
    return <Suspense fallback={<p role="status">Loading {this.props.label}...</p>}>{this.props.children}</Suspense>;
  }
}
