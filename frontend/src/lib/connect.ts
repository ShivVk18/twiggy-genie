/** How each assistant is told about an MCP server. Checked against their own docs in December 2026. */

export interface Client {
  id: string
  name: string
  /** Where the text goes. */
  where: string
  snippet(url: string, token: string): string
  after?: string
}

const json = (value: unknown) => JSON.stringify(value, null, 2)
const bearer = (token: string) => ({ Authorization: `Bearer ${token}` })

export const CLIENTS: Client[] = [
  {
    id: 'claude-code',
    name: 'Claude Code',
    where: 'Run this in your terminal.',
    snippet: (url, token) => `claude mcp add --transport http twiggy-genie ${url} \\\n  --header "Authorization: Bearer ${token}"`,
    after: 'Then type /mcp in Claude Code to see that it is connected.',
  },
  {
    id: 'claude',
    name: 'Claude app',
    where: 'On the web or desktop: Settings, Connectors, Add custom connector. Fill in these.',
    snippet: (url, token) => `URL:            ${url}\nRequest header: Authorization\nValue:          Bearer ${token}`,
    after: 'Request headers are in beta. If you do not see them, your account does not have them yet: use Claude Code instead.',
  },
  {
    id: 'codex',
    name: 'Codex',
    where: 'Run this in your terminal.',
    snippet: (url, token) => `export TWIGGY_GENIE_TOKEN="${token}"\ncodex mcp add twiggy-genie --url ${url} \\\n  --bearer-token-env-var TWIGGY_GENIE_TOKEN`,
    after: 'Codex reads the token each time it starts, so put the export line in your shell profile too.',
  },
  {
    id: 'antigravity',
    name: 'Antigravity',
    where: 'Add this to ~/.gemini/config/mcp_config.json. Older versions use ~/.gemini/antigravity/mcp_config.json.',
    snippet: (url, token) => json({ mcpServers: { 'twiggy-genie': { serverUrl: url, headers: bearer(token) } } }),
  },
  {
    id: 'cursor',
    name: 'Cursor',
    where: 'Add this to ~/.cursor/mcp.json.',
    snippet: (url, token) => json({ mcpServers: { 'twiggy-genie': { url, headers: bearer(token) } } }),
  },
  {
    id: 'vscode',
    name: 'VS Code',
    where: 'Run "MCP: Open User Configuration" from the command palette, and add this.',
    snippet: (url, token) => json({ servers: { 'twiggy-genie': { type: 'http', url, headers: bearer(token) } } }),
  },
  {
    id: 'gemini',
    name: 'Gemini CLI',
    where: 'Add this to ~/.gemini/settings.json.',
    snippet: (url, token) => json({ mcpServers: { 'twiggy-genie': { httpUrl: url, headers: bearer(token) } } }),
  },
  {
    id: 'windsurf',
    name: 'Windsurf',
    where: 'Add this to ~/.codeium/windsurf/mcp_config.json.',
    snippet: (url, token) => json({ mcpServers: { 'twiggy-genie': { serverUrl: url, headers: bearer(token) } } }),
  },
  {
    id: 'other',
    name: 'Another app',
    where: 'Any app that connects to a remote MCP server and can send a header works.',
    snippet: (url, token) => `Transport: Streamable HTTP\nURL:       ${url}\nHeader:    Authorization: Bearer ${token}`,
    after: 'Apps that only offer an OAuth sign-in, such as ChatGPT, cannot connect yet.',
  },
]

/** Set only when the website is hosted apart from the backend, as in vercel.json. */
export const mcpUrl = () => `${import.meta.env.VITE_BACKEND_URL ?? location.origin}/mcp`
