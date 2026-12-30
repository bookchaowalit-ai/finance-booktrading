/** The backend writes field names in snake_case, the finance types use camelCase. */
function rename(value: unknown, change: (key: string) => string): unknown {
  if (Array.isArray(value)) return value.map((item) => rename(item, change));
  if (value === null || typeof value !== 'object') return value;
  return Object.fromEntries(Object.entries(value).map(([key, item]) => [change(key), rename(item, change)]));
}

export const toCamel = (value: unknown): unknown =>
  rename(value, (key) => key.replace(/_([a-z0-9])/g, (_, c: string) => c.toUpperCase()));

export const toSnake = (value: unknown): unknown =>
  rename(value, (key) => key.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`));

/** A day from a date field as the time the backend expects; nothing for an empty field. */
export const dayToTime = (day: string): string | undefined => (day ? `${day.slice(0, 10)}T00:00:00Z` : undefined);
