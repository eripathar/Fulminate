export type IncomeTaxModuleTransitionStyle = 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10;

// Module transition presets for UI motion testing across income tax routes.
export const INCOME_TAX_TRANSITION_NAMES: Record<IncomeTaxModuleTransitionStyle, string> = {
  1: "Shadow Sweep",
  2: "Deep Focus",
  3: "Eclipse",
  4: "Scanner",
  5: "Minimal Shift",
  6: "Desaturate",
  7: "Sinking Glass",
  8: "Cinematic",
  9: "Ghost",
  10: "Blink",
};
