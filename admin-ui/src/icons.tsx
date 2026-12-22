/**
 * Lucide icon compatibility layer.
 *
 * ALKAID uses lucide-react with 14–16px, 2px-stroke line icons throughout its
 * shell and dashboard. Sandbox-PTS historically used @ant-design/icons, which
 * has a different silhouette/stroke language (and is visibly inconsistent in
 * the shared dark shell). Keep the existing call sites / semantic names, but
 * render every icon from the same Lucide family as ALKAID.
 *
 * The outer span intentionally keeps the `anticon` class so existing size,
 * spacing and animation rules continue to work. `size="1em"` lets those rules
 * control the SVG just like the former font icons.
 */
import type { CSSProperties } from "react";
import {
  Activity as LucideActivity,
  ArrowDown,
  ArrowRight,
  ArrowUp,
  BarChart3,
  Bot,
  Boxes,
  Check,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  CirclePlay,
  CircleStop,
  CircleX,
  Clock,
  Code,
  Container,
  Copy,
  Download,
  ExternalLink,
  File,
  FileStack,
  FileText,
  Folder,
  FolderOpen,
  Gauge,
  Globe,
  HardDrive,
  History,
  Inbox,
  LayoutGrid,
  ListOrdered,
  LoaderCircle,
  LockOpen,
  Maximize2,
  MessageSquare,
  MessagesSquare,
  Minimize2,
  Monitor,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  PieChart,
  Pin,
  Plus,
  RefreshCw,
  Search,
  Server,
  ServerCog,
  Settings,
  ShieldCheck,
  SquareMinus,
  SquarePen,
  SquarePlus,
  Star,
  Trash2,
  TriangleAlert,
  Trophy,
  UploadCloud,
  User,
  Video,
  Wrench,
  X,
  Zap,
  type LucideIcon,
} from "lucide-react";

type CompatIconProps = {
  className?: string;
  style?: CSSProperties;
  spin?: boolean;
  "aria-hidden"?: boolean | "true" | "false";
};

function compatIcon(Icon: LucideIcon, options?: { filled?: boolean }) {
  return function CompatIcon({ className, style, spin, ...rest }: CompatIconProps) {
    return (
      <span
        className={`anticon lucide-compat${className ? ` ${className}` : ""}${spin ? " lucide-spin" : ""}`}
        style={style}
        {...rest}
      >
        <Icon size="1em" strokeWidth={2} fill={options?.filled ? "currentColor" : "none"} aria-hidden="true" />
      </span>
    );
  };
}

// Names kept identical to the former @ant-design/icons imports so page code
// remains readable and the migration is mechanical/reversible.
export const AppstoreAddOutlined = compatIcon(Boxes);
export const AppstoreOutlined = compatIcon(LayoutGrid);
export const ArrowDownOutlined = compatIcon(ArrowDown);
export const ArrowRightOutlined = compatIcon(ArrowRight);
export const ArrowUpOutlined = compatIcon(ArrowUp);
export const AuditOutlined = compatIcon(ShieldCheck);
export const BarChartOutlined = compatIcon(BarChart3);
export const CheckCircleFilled = compatIcon(CircleCheck);
export const CheckCircleOutlined = compatIcon(CircleCheck);
export const CheckOutlined = compatIcon(Check);
export const ChevronDownOutlined = compatIcon(ChevronDown);
export const ClockCircleOutlined = compatIcon(Clock);
export const CloseCircleOutlined = compatIcon(CircleX);
export const CloseOutlined = compatIcon(X);
export const CloudServerOutlined = compatIcon(Server);
export const CloudUploadOutlined = compatIcon(UploadCloud);
export const CodeOutlined = compatIcon(Code);
export const CopyOutlined = compatIcon(Copy);
export const DashboardOutlined = compatIcon(Gauge);
export const DeleteOutlined = compatIcon(Trash2);
export const DeploymentUnitOutlined = compatIcon(ServerCog);
export const DesktopOutlined = compatIcon(Monitor);
export const DownloadOutlined = compatIcon(Download);
export const EditOutlined = compatIcon(Pencil);
export const ExportOutlined = compatIcon(ExternalLink);
export const FileOutlined = compatIcon(File);
export const FileTextOutlined = compatIcon(FileText);
export const FolderOpenOutlined = compatIcon(FolderOpen);
export const FolderOutlined = compatIcon(Folder);
export const FormOutlined = compatIcon(SquarePen);
export const FullscreenExitOutlined = compatIcon(Minimize2);
export const FullscreenOutlined = compatIcon(Maximize2);
export const GlobalOutlined = compatIcon(Globe);
export const HddOutlined = compatIcon(HardDrive);
export const HistoryOutlined = compatIcon(History);
export const InboxOutlined = compatIcon(Inbox);
export const LoadingOutlined = compatIcon(LoaderCircle);
export const MenuFoldOutlined = compatIcon(PanelLeftClose);
export const MenuUnfoldOutlined = compatIcon(PanelLeftOpen);
export const MessageOutlined = compatIcon(MessageSquare);
export const MessagesOutlined = compatIcon(MessagesSquare);
export const MinusSquareOutlined = compatIcon(SquareMinus);
export const OrderedListOutlined = compatIcon(ListOrdered);
export const PieChartOutlined = compatIcon(PieChart);
export const PlayCircleOutlined = compatIcon(CirclePlay);
export const PlusOutlined = compatIcon(Plus);
export const PlusSquareOutlined = compatIcon(SquarePlus);
export const PushpinFilled = compatIcon(Pin, { filled: true });
export const PushpinOutlined = compatIcon(Pin);
export const ReloadOutlined = compatIcon(RefreshCw);
export const RightOutlined = compatIcon(ChevronRight);
export const RobotOutlined = compatIcon(Bot);
export const SafetyCertificateOutlined = compatIcon(ShieldCheck);
export const SearchOutlined = compatIcon(Search);
export const SettingOutlined = compatIcon(Settings);
export const StarOutlined = compatIcon(Star);
export const StopOutlined = compatIcon(CircleStop);
export const ThunderboltOutlined = compatIcon(Zap);
export const ToolOutlined = compatIcon(Wrench);
export const TrophyOutlined = compatIcon(Trophy);
export const UnlockOutlined = compatIcon(LockOpen);
export const UserOutlined = compatIcon(User);
export const VideoCameraOutlined = compatIcon(Video);
export const WarningOutlined = compatIcon(TriangleAlert);

// Extra semantic aliases for the module-level navigation (not AntD names).
export const FileStackIcon = compatIcon(FileStack);
export const ContainerIcon = compatIcon(Container);
export const ActivityIcon = compatIcon(LucideActivity);
