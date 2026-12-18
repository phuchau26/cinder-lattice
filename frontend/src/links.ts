export function safeLink(value: string): boolean {
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password;
  } catch {
    return false;
  }
}

export function articleLink(value: string): boolean {
  if (!safeLink(value)) return false;
  const url = new URL(value);
  return (
    url.hostname === "support.optisigns.com" &&
    !url.port &&
    !url.search &&
    !url.hash &&
    /^\/hc\/[a-z0-9-]+\/articles\/\d+(?:-[A-Za-z0-9_-]+)?\/?$/.test(
      url.pathname,
    )
  );
}
