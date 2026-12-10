// The names of the sites a source's text came from, as staff know them.

const SITE_NAMES: Record<string, string> = {
  "ecfr.gov": "eCFR",
  "sos.ms.gov": "Mississippi Secretary of State",
  "law.resource.org": "Public.Resource.Org",
  "federalregister.gov": "Federal Register",
  "govinfo.gov": "GovInfo",
  "ssa.gov": "Social Security Administration",
};

export function siteName(url: string): string | null {
  try {
    const parsed = new URL(url);
    if (!/^https?:$/.test(parsed.protocol)) return null;
    const host = parsed.hostname.replace(/^www\./, "");
    return host ? (SITE_NAMES[host] ?? host) : null;
  } catch {
    return null;
  }
}
