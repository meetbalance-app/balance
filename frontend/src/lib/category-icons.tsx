import type { LucideIcon } from "lucide-react";
import {
  ArrowLeftRight,
  Baby,
  Bike,
  BookOpen,
  Briefcase,
  Building2,
  Bus,
  Car,
  CircleHelp,
  Coffee,
  Coins,
  CreditCard,
  Dumbbell,
  Fuel,
  Gift,
  GraduationCap,
  Hammer,
  HeartHandshake,
  HeartPulse,
  Home,
  KeyRound,
  Landmark,
  Music,
  PartyPopper,
  PawPrint,
  PiggyBank,
  Plane,
  Receipt,
  Scissors,
  Shield,
  Shirt,
  ShoppingBag,
  ShoppingCart,
  Sparkles,
  Tag,
  Ticket,
  TrendingUp,
  Tv,
  Utensils,
  Wallet,
  Wifi,
  Wrench,
  Zap,
  Banknote,
} from "lucide-react";

export type CategoryIconOption = {
  value: string;
  label: string;
  Icon: LucideIcon;
};

export const CATEGORY_ICON_OPTIONS: CategoryIconOption[] = [
  { value: "tag", label: "Tag", Icon: Tag },
  { value: "help-circle", label: "Help", Icon: CircleHelp },
  { value: "arrow-left-right", label: "Transfer", Icon: ArrowLeftRight },
  { value: "briefcase", label: "Work", Icon: Briefcase },
  { value: "shopping-cart", label: "Groceries", Icon: ShoppingCart },
  { value: "home", label: "Home", Icon: Home },
  { value: "car", label: "Car", Icon: Car },
  { value: "utensils", label: "Dining", Icon: Utensils },
  { value: "heart-pulse", label: "Health", Icon: HeartPulse },
  { value: "tv", label: "TV", Icon: Tv },
  { value: "piggy-bank", label: "Savings", Icon: PiggyBank },
  { value: "trending-up", label: "Income", Icon: TrendingUp },
  { value: "shopping-bag", label: "Shopping", Icon: ShoppingBag },
  { value: "hammer", label: "Tools", Icon: Hammer },
  { value: "scissors", label: "Care", Icon: Scissors },
  { value: "banknote", label: "Cash", Icon: Banknote },
  { value: "wallet", label: "Wallet", Icon: Wallet },
  { value: "zap", label: "Energy", Icon: Zap },
  { value: "shield", label: "Insurance", Icon: Shield },
  { value: "wifi", label: "Internet", Icon: Wifi },
  { value: "dumbbell", label: "Fitness", Icon: Dumbbell },
  { value: "plane", label: "Travel", Icon: Plane },
  { value: "graduation-cap", label: "Education", Icon: GraduationCap },
  { value: "shirt", label: "Clothing", Icon: Shirt },
  { value: "landmark", label: "Taxes", Icon: Landmark },
  { value: "credit-card", label: "Loans", Icon: CreditCard },
  { value: "key-round", label: "Housing", Icon: KeyRound },
  { value: "coins", label: "Investments", Icon: Coins },
  { value: "receipt", label: "Bills", Icon: Receipt },
  { value: "coffee", label: "Coffee", Icon: Coffee },
  { value: "gift", label: "Gifts", Icon: Gift },
  { value: "music", label: "Music", Icon: Music },
  { value: "book-open", label: "Books", Icon: BookOpen },
  { value: "bus", label: "Transit", Icon: Bus },
  { value: "bike", label: "Bike", Icon: Bike },
  { value: "fuel", label: "Fuel", Icon: Fuel },
  { value: "paw-print", label: "Pets", Icon: PawPrint },
  { value: "baby", label: "Kids", Icon: Baby },
  { value: "party-popper", label: "Party", Icon: PartyPopper },
  { value: "ticket", label: "Tickets", Icon: Ticket },
  { value: "building-2", label: "Government", Icon: Building2 },
  { value: "wrench", label: "Maintenance", Icon: Wrench },
  { value: "sparkles", label: "Extras", Icon: Sparkles },
  { value: "heart-handshake", label: "Charity", Icon: HeartHandshake },
];

const ICON_MAP = new Map(CATEGORY_ICON_OPTIONS.map((option) => [option.value, option]));

export function getCategoryIconOption(iconName: string | null | undefined): CategoryIconOption {
  if (iconName) {
    const normalized = iconName.trim().toLowerCase();
    const option = ICON_MAP.get(normalized);
    if (option) {
      return option;
    }
  }
  // CATEGORY_ICON_OPTIONS is a non-empty const literal, so index 0 (the "tag" option) is always present.
  return ICON_MAP.get("tag") ?? CATEGORY_ICON_OPTIONS[0]!;
}

export function getCategoryIcon(iconName: string | null | undefined): LucideIcon {
  return getCategoryIconOption(iconName).Icon;
}
