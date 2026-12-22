import type { LucideProps } from "lucide-react";
import {
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  ArrowRightLeft,
  Bell,
  BookText,
  CalendarSync,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  CircleHelp,
  CircleAlert,
  Clock3,
  FileText,
  Globe,
  LayoutDashboard,
  ListChecks,
  LogOut,
  MessageSquare,
  MoonStar,
  Package,
  PanelTopClose,
  Pencil,
  PencilRuler,
  Search,
  Settings,
  SunMedium,
  Timer,
  Users,
  UserPlus,
  Wallet,
  X,
  type LucideIcon,
} from "lucide-react";

export type WorkspaceIconName =
  | "dashboard"
  | "download"
  | "swap_horiz"
  | "description"
  | "inventory_2"
  | "list_checks"
  | "calendar_sync"
  | "help"
  | "logout"
  | "notifications"
  | "light_mode"
  | "dark_mode"
  | "settings"
  | "chat_bubble"
  | "account_balance_wallet"
  | "rebase_edit"
  | "list_alt"
  | "chevron_right"
  | "chevron_left"
  | "keyboard_double_arrow_left"
  | "keyboard_double_arrow_right"
  | "arrow_right_alt"
  | "person_add"
  | "users"
  | "search"
  | "close"
  | "arrow_back"
  | "edit"
  | "globe"
  | "minimize_to_tray"
  | "check_circle"
  | "schedule"
  | "warning"
  | "hourglass";

type WorkspaceIconProps = LucideProps & {
  name: WorkspaceIconName;
};

const iconMap: Record<WorkspaceIconName, LucideIcon> = {
  dashboard: LayoutDashboard,
  download: ArrowDownToLine,
  swap_horiz: ArrowRightLeft,
  description: FileText,
  inventory_2: Package,
  list_checks: ListChecks,
  calendar_sync: CalendarSync,
  help: CircleHelp,
  logout: LogOut,
  notifications: Bell,
  light_mode: SunMedium,
  dark_mode: MoonStar,
  settings: Settings,
  chat_bubble: MessageSquare,
  account_balance_wallet: Wallet,
  rebase_edit: PencilRuler,
  list_alt: BookText,
  chevron_right: ChevronRight,
  chevron_left: ChevronLeft,
  keyboard_double_arrow_left: ChevronsLeft,
  keyboard_double_arrow_right: ChevronsRight,
  arrow_right_alt: ArrowRight,
  person_add: UserPlus,
  users: Users,
  search: Search,
  close: X,
  arrow_back: ArrowLeft,
  edit: Pencil,
  globe: Globe,
  minimize_to_tray: PanelTopClose,
  check_circle: CheckCircle2,
  schedule: Clock3,
  warning: CircleAlert,
  hourglass: Timer,
};

export function WorkspaceIcon({ name, className, ...props }: WorkspaceIconProps) {
  const Icon = iconMap[name];
  return <Icon aria-hidden="true" className={className} {...props} />;
}
