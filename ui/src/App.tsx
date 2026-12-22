import { AppStartupGate } from "./app/bootstrap/AppStartupGate";
import { AccountSetupGate } from "./app/bootstrap/AccountSetupGate";
import { AppNotificationStack } from "./app/notifications/AppNotificationStack";
import { AppRoutes } from "./app/routes/AppRoutes";
import { ModuleRegistryProvider } from "./app/modules/ModuleRegistryProvider";
import { AppStatusProvider } from "./app/status/AppStatusContext";
import { ThemeProvider } from "./app/theme/ThemeProvider";
import { OpeningScreenGate } from "./app/bootstrap/OpeningScreenGate";

export default function App() {
  return (
    <ThemeProvider>
      <AppStatusProvider>
        <AppStartupGate>
          <OpeningScreenGate><AccountSetupGate>
            {(username, consumeUsername) => <ModuleRegistryProvider>
              <AppRoutes initialSetupUsername={username} consumeSetupUsername={consumeUsername} />
              <AppNotificationStack />
            </ModuleRegistryProvider>}
          </AccountSetupGate></OpeningScreenGate>
        </AppStartupGate>
      </AppStatusProvider>
    </ThemeProvider>
  );
}
