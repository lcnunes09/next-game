/** IANA zone names from the browser (the same database the server checks against). */
export function availableTimeZones(): string[] {
  const intl = Intl as typeof Intl & { supportedValuesOf?: (key: string) => string[] }
  const zones = intl.supportedValuesOf?.("timeZone") ?? []
  return zones.includes("UTC") ? zones : ["UTC", ...zones]
}

/** The zone this device is set to, or null when the browser does not say. */
export function deviceTimeZone(): string | null {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || null
}
