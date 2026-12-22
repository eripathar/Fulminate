import { RecoSettingsBasicSections } from "./RecoSettingsRenderer";
import type { RecoSettingsDraft } from "./recoSettingsState";
import type { RecoSettingsSection } from "../../recoSettingsRecords";
import type { OptionLabelOverrides } from "./RecoSettingsFieldRenderers";

export function SharedRecoSettingsBasicPanel({
  sections,
  draft,
  isBusy,
  onUpdateDraft,
  onUpdateBinding,
  onOpenAdvanced,
  onOpenGeneral,
  onCommitSettings,
  optionLabelOverrides,
}: {
  sections: RecoSettingsSection[];
  draft: RecoSettingsDraft;
  isBusy: boolean;
  onUpdateDraft: (fieldId: string, value: string | boolean) => void;
  onUpdateBinding: (fieldIds: string[], value: boolean) => void;
  onOpenAdvanced: () => void;
  onOpenGeneral: () => void;
  onCommitSettings?: () => void;
  optionLabelOverrides?: OptionLabelOverrides;
}) {
  return (
    <RecoSettingsBasicSections
      sections={sections}
      draft={draft}
      isBusy={isBusy}
      onUpdateDraft={onUpdateDraft}
      onUpdateBinding={onUpdateBinding}
      onOpenAdvanced={onOpenAdvanced}
      onOpenGeneral={onOpenGeneral}
      onCommitSettings={onCommitSettings}
      optionLabelOverrides={optionLabelOverrides}
    />
  );
}
