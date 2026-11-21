const localTime = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "long",
  timeStyle: "medium",
  hourCycle: "h23",
});

export function displayTime(value: string): string {
  const parts =
    /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(Z|[+-]\d{2}:\d{2})?)?$/.exec(
      value,
    );
  if (!parts) return value;
  const parsed = new Date(value.replace(" ", "T"));
  if (Number.isNaN(parsed.getTime())) return value;
  if (parts[5]) return localTime.format(parsed);
  const date = `${parts[1]}年${Number(parts[2])}月${Number(parts[3])}日`;
  return parts[4] ? `${date} ${parts[4]}` : date;
}
