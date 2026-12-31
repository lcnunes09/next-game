import { cn } from "@/lib/utils"

export type AchievementEmblemName =
  | "psn-platinum"
  | "psn-gold"
  | "psn-silver"
  | "psn-bronze"
  | "xbox-gamerscore"
  | "xbox-achievement"
  | "xbox-mythic"
  | "steam-ribbon-base"
  | "steam-ribbon-dlc"

const EMBLEM_LABELS: Record<AchievementEmblemName, string> = {
  "psn-platinum": "Platinum trophy",
  "psn-gold": "Gold trophy",
  "psn-silver": "Silver trophy",
  "psn-bronze": "Bronze trophy",
  "xbox-gamerscore": "Xbox Gamerscore",
  "xbox-achievement": "Xbox Achievements",
  "xbox-mythic": "Xbox Mythic Achievement",
  "steam-ribbon-base": "Steam Base 100% Ribbon",
  "steam-ribbon-dlc": "Steam DLC Set Ribbon",
}

interface AchievementEmblemProps {
  name: AchievementEmblemName
  size?: number
  alt?: string
  decorative?: boolean
  className?: string
}

const PNG_EMBLEMS = new Set<AchievementEmblemName>([
  "psn-platinum",
  "psn-gold",
  "psn-silver",
  "psn-bronze",
])

export function AchievementEmblem({
  name,
  size = 24,
  alt,
  decorative = true,
  className,
}: AchievementEmblemProps) {
  const ext = PNG_EMBLEMS.has(name) ? "png" : "svg"
  return (
    <img
      src={`/icons/achievements/${name}.${ext}`}
      width={size}
      height={size}
      alt={decorative ? "" : (alt ?? EMBLEM_LABELS[name])}
      aria-hidden={decorative ? true : undefined}
      className={cn("shrink-0 select-none object-contain", className)}
      draggable={false}
    />
  )
}
