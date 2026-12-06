// 역할: 앱 전역 아이콘 레지스트리, 크기·선굵기 규격 및 브랜드 로고 아이콘 컴포넌트

import type { SVGProps } from "react";
import type { LucideIcon } from "lucide-react";
import {
  AlertTriangle,
  ArrowLeft,
  BookmarkPlus,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Circle,
  ClipboardPaste,
  Clock,
  Copy,
  Download,
  Expand,
  ExternalLink,
  FastForward,
  Film,
  FolderOpen,
  FolderPlus,
  GripVertical,
  HardDrive,
  Image as ImageIcon,
  LayoutGrid,
  List,
  ListPlus,
  Lock,
  Maximize,
  Minimize,
  Moon,
  MoreHorizontal,
  MoreVertical,
  Pause,
  Pencil,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Rewind,
  RotateCcw,
  RotateCw,
  Save,
  Scissors,
  Search,
  Shrink,
  Square,
  Sun,
  Trash2,
  Unlock,
  Upload,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { cn } from "@/shared/utils/cn";

export type IconSize = "xs" | "sm" | "md" | "lg";

export const ICON_SIZE_CLASS: Record<IconSize, string> = {
  xs: "w-3 h-3",
  sm: "w-3.5 h-3.5",
  md: "w-4 h-4",
  lg: "w-5 h-5",
};

export const ICON_STROKE_WIDTH = 1.85;

export function AppIcon({
  icon: Icon,
  size = "md",
  strokeWidth = ICON_STROKE_WIDTH,
  className,
}: {
  icon: LucideIcon;
  size?: IconSize;
  strokeWidth?: number;
  className?: string;
}) {
  return (
    <Icon
      aria-hidden="true"
      strokeWidth={strokeWidth}
      className={cn("shrink-0", ICON_SIZE_CLASS[size], className)}
    />
  );
}

export function RecorderBrandIcon({
  className,
  ...props
}: SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 24 24" width="17" height="17" fill="none" aria-hidden="true" className={className} {...props}>
      <rect x="2" y="4" width="20" height="16" rx="4" stroke="currentColor" strokeWidth="1.8" />
      <polygon points="10,8.5 10,15.5 16,12" fill="currentColor" />
    </svg>
  );
}

export function MediaBrandIcon({
  className,
  ...props
}: SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" aria-hidden="true" className={className} {...props}>
      <rect x="2" y="4" width="20" height="16" rx="4" stroke="currentColor" strokeWidth="1.8" />
      <polygon points="10,8.5 10,15.5 16,12" fill="currentColor" />
    </svg>
  );
}

export const AppIcons = {
  add: Plus,
  alert: AlertTriangle,
  back: ArrowLeft,
  bookmarkAdd: BookmarkPlus,
  chevronDown: ChevronDown,
  chevronRight: ChevronRight,
  chevronUp: ChevronUp,
  clipboardPaste: ClipboardPaste,
  clock: Clock,
  close: X,
  copy: Copy,
  delete: Trash2,
  download: Download,
  drag: GripVertical,
  edit: Pencil,
  expand: Expand,
  externalLink: ExternalLink,
  fastForward: FastForward,
  film: Film,
  folderOpen: FolderOpen,
  folderPlus: FolderPlus,
  hardDrive: HardDrive,
  image: ImageIcon,
  layoutGrid: LayoutGrid,
  list: List,
  listPlus: ListPlus,
  lock: Lock,
  maximize: Maximize,
  minimize: Minimize,
  moon: Moon,
  more: MoreVertical,
  moreHorizontal: MoreHorizontal,
  pause: Pause,
  play: Play,
  radio: Radio,
  recordDot: Circle,
  refresh: RefreshCw,
  retry: RotateCcw,
  rewind: Rewind,
  rotate: RotateCw,
  save: Save,
  search: Search,
  shrink: Shrink,
  split: Scissors,
  stopSquare: Square,
  sun: Sun,
  unlock: Unlock,
  upload: Upload,
  volume: Volume2,
  volumeMute: VolumeX,
} as const;
