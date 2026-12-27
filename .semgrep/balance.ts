// The case Semgrep's test mode holds the frontend rule in balance.yml to (#1995).

export async function load(path: string) {
  // ruleid: balance-fetch-outside-api-client
  return fetch(path);
}
