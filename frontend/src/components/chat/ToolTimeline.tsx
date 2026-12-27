import { useState } from 'react'
import { CheckCircle2, ChevronDown, Loader2, Sparkles, XCircle } from 'lucide-react'
import type { ToolUi } from '../../state/ChatContext'
import { toolMeta, toolSummary } from './toolMeta'

/**
 * MCP tool execution timeline: each tool call with running / completed /
 * failed state. Rows expand to show the raw arguments.
 */
export function ToolTimeline({ tools }: { tools: ToolUi[] }) {
  const [expanded, setExpanded] = useState<string | null>(null)
  const running = tools.filter((t) => t.status === 'running').length

  return (
    <div className="panel overflow-hidden rounded-2xl">
      <div className="flex items-center gap-2 border-b border-line/70 px-3.5 py-2.5">
        <Sparkles className={`h-3.5 w-3.5 ${running ? 'text-accent-soft animate-pulse-soft' : 'text-violet'}`} />
        <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-500">
          {running > 0 ? 'Genie is working' : 'Tool activity'}
        </span>
        <span className="ml-auto text-[11px] tabular-nums text-ink-700">
          {tools.filter((t) => t.status !== 'running').length}/{tools.length}
        </span>
      </div>

      <ul className="divide-y divide-line/50">
        {tools.map((tool) => {
          const meta = toolMeta(tool.name)
          const summary = toolSummary(tool)
          const isOpen = expanded === tool.key
          const args = Object.entries(tool.args ?? {})
          return (
            <li key={tool.key} className="animate-fade-up">
              <button
                type="button"
                onClick={() => setExpanded(isOpen ? null : tool.key)}
                className="flex w-full items-center gap-3 px-3.5 py-2.5 text-left transition hover:bg-panel-2/50"
                aria-expanded={isOpen}
              >
                <span
                  className={`grid h-7 w-7 shrink-0 place-items-center rounded-lg border ${meta.tint}`}
                >
                  <meta.icon className="h-3.5 w-3.5" />
                </span>

                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2">
                    <span className="truncate text-[13px] font-medium text-white">{meta.label}</span>
                    {tool.status === 'running' && (
                      <span className="flex items-center gap-1 text-[11px] text-accent-soft">
                        <Loader2 className="h-3 w-3 animate-spin" /> running
                      </span>
                    )}
                    {tool.status === 'done' && (
                      <span className="flex items-center gap-1 text-[11px] text-mint">
                        <CheckCircle2 className="h-3 w-3" /> done
                      </span>
                    )}
                    {tool.status === 'error' && (
                      <span className="flex items-center gap-1 text-[11px] text-rose">
                        <XCircle className="h-3 w-3" /> failed
                      </span>
                    )}
                  </span>
                  {(summary || tool.error) && (
                    <span className="mt-0.5 block truncate text-[12px] text-ink-500">
                      {tool.error ?? summary}
                    </span>
                  )}
                </span>

                {args.length > 0 && (
                  <ChevronDown
                    className={`h-3.5 w-3.5 shrink-0 text-ink-700 transition ${isOpen ? 'rotate-180' : ''}`}
                  />
                )}
              </button>

              {isOpen && args.length > 0 && (
                <div className="border-t border-line/50 bg-ink/50 px-3.5 py-2.5">
                  <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-ink-700">
                    Arguments
                  </div>
                  <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[12px]">
                    {args.map(([key, value]) => (
                      <div key={key} className="contents">
                        <dt className="text-ink-700">{key}</dt>
                        <dd className="truncate font-mono text-ink-300">
                          {typeof value === 'string' ? value : JSON.stringify(value)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
