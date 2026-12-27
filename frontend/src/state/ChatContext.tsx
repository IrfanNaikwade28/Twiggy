import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { streamChat, type DonePayload, type StreamTool } from '../api/chat'
import * as chatApi from '../api/chat'
import { ApiError } from '../api/client'
import type {
  ChatState,
  ChatToolCall,
  ConversationSummary,
  MessageOut,
} from '../types'
import { useAuth } from './AuthContext'
import { useCart } from './CartContext'

// ---------------------------------------------------------------------------
// UI-level message model
// ---------------------------------------------------------------------------

export type ToolStatus = 'running' | 'done' | 'error'

export interface ToolUi {
  key: string
  round: number
  name: string
  args: Record<string, unknown>
  status: ToolStatus
  /** Tool result payload (search results, cart, order …) when available. */
  result?: unknown
  /** Human-readable failure message. */
  error?: string
}

export interface UiMessage {
  key: string
  role: 'user' | 'assistant'
  text: string
  tools: ToolUi[]
  /** Server confirmation state; drives the approval card (assistant only). */
  state?: ChatState | null
  status: 'streaming' | 'done' | 'error'
  errorMessage?: string
}

let seq = 0
function uid(prefix = 'm'): string {
  seq += 1
  return `${prefix}-${Date.now().toString(36)}-${seq}`
}

function toolKey(round: number, id: string | null, name: string): string {
  return id ? `${round}:${id}` : `${round}:${name}`
}

function toolFromStream(tool: StreamTool, status: ToolStatus): ToolUi {
  const payload = tool.payload
  return {
    key: toolKey(tool.round, tool.id, tool.name),
    round: tool.round,
    name: tool.name,
    args: tool.arguments ?? {},
    status,
    result: payload?.result,
    error:
      status === 'error' ? (payload?.message ?? payload?.error ?? 'Tool failed') : undefined,
  }
}

function toolFromTrace(entry: ChatToolCall): ToolUi {
  // Two real shapes reach this function:
  //  - REST/`GET conversation` returns flattened ChatToolCall fields, while
  //    the SSE `done` event carries the raw stored trace entry whose tool
  //    outcome lives under `payload` ({is_error, result, error, message}).
  const raw = entry as unknown as {
    payload?: { is_error?: boolean; result?: unknown; error?: string; message?: string }
  }
  const payload = raw.payload
  const isError = payload ? !!payload.is_error : !!entry.is_error
  const result = payload ? payload.result : entry.result
  const errorText = isError
    ? (payload?.message ??
      payload?.error ??
      entry.message ??
      entry.error ??
      'Tool failed')
    : undefined
  return {
    key: toolKey(entry.round ?? 0, entry.id ?? null, entry.name),
    round: entry.round ?? 0,
    name: entry.name,
    args: entry.arguments ?? {},
    status: isError ? 'error' : 'done',
    result,
    error: errorText,
  }
}

function messagesFromHistory(messages: MessageOut[], state: ChatState): UiMessage[] {
  const out: UiMessage[] = messages.map((m, index) => {
    const isLast = index === messages.length - 1
    if (m.role === 'user') {
      return { key: uid('h'), role: 'user', text: m.content, tools: [], status: 'done' }
    }
    return {
      key: uid('h'),
      role: 'assistant',
      text: m.content,
      tools: (m.tool_trace ?? []).map(toolFromTrace),
      // The live confirmation state belongs on the newest assistant bubble.
      state: isLast ? state : null,
      status: 'done',
    }
  })
  return out
}

// ---------------------------------------------------------------------------
// Context
// ---------------------------------------------------------------------------

const TITLES_KEY = 'twiggy.titles'

function loadTitles(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(TITLES_KEY) ?? '{}') as Record<string, string>
  } catch {
    return {}
  }
}

function saveTitles(titles: Record<string, string>): void {
  try {
    localStorage.setItem(TITLES_KEY, JSON.stringify(titles))
  } catch {
    /* ignore */
  }
}

interface ChatContextValue {
  messages: UiMessage[]
  conversations: ConversationSummary[]
  /** Local display titles (first user message) keyed by conversation id. */
  titles: Record<string, string>
  activeId: string | null
  streaming: boolean
  historyLoading: boolean
  send: (text: string) => Promise<void>
  startNew: () => void
  openConversation: (id: string) => Promise<void>
  refreshConversations: () => Promise<void>
  /** Push a (possibly changed) confirmation state onto the last assistant bubble. */
  applyConversationState: (state: ChatState) => void
}

const ChatContext = createContext<ChatContextValue | null>(null)

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return 'The assistant could not respond. Please try again.'
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth()
  const { refresh: refreshCart } = useCart()
  const [messages, setMessages] = useState<UiMessage[]>([])
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [titles, setTitles] = useState<Record<string, string>>(loadTitles)
  const [activeId, setActiveId] = useState<string | null>(null)
  const [streaming, setStreaming] = useState(false)
  const [historyLoading, setHistoryLoading] = useState(false)
  const activeRef = useRef<string | null>(null)

  const rememberTitle = useCallback((id: string, title: string) => {
    setTitles((prev) => {
      if (prev[id]) return prev
      const next = { ...prev, [id]: title }
      saveTitles(next)
      return next
    })
  }, [])

  const refreshConversations = useCallback(async () => {
    if (status !== 'authed') return
    try {
      const list = await chatApi.listConversations()
      setConversations(list)
    } catch {
      /* conversation list is non-critical; keep the previous one */
    }
  }, [status])

  const patchMessage = useCallback((key: string, update: (m: UiMessage) => UiMessage) => {
    setMessages((prev) => prev.map((m) => (m.key === key ? update(m) : m)))
  }, [])

  const send = useCallback(
    async (text: string) => {
      const trimmed = text.trim()
      if (!trimmed || streaming) return

      const assistantKey = uid()
      setMessages((prev) => [
        ...prev,
        { key: uid('u'), role: 'user', text: trimmed, tools: [], status: 'done' },
        { key: assistantKey, role: 'assistant', text: '', tools: [], status: 'streaming' },
      ])
      setStreaming(true)

      // Collected from stream callbacks (arrays keep TypeScript honest about
      // values assigned inside closures).
      const dones: DonePayload[] = []
      const errors: { message: string }[] = []

      try {
        await streamChat(trimmed, activeRef.current, {
          onConversationId: (id) => {
            if (activeRef.current !== id) rememberTitle(id, trimmed)
            activeRef.current = id
            setActiveId(id)
          },
          onDelta: (chunk) => {
            patchMessage(assistantKey, (m) => ({ ...m, text: m.text + chunk }))
          },
          onToolStart: (tool) => {
            patchMessage(assistantKey, (m) => ({
              ...m,
              tools: [...m.tools, toolFromStream(tool, 'running')],
            }))
          },
          onToolResult: (tool, isError) => {
            patchMessage(assistantKey, (m) => {
              const key = toolKey(tool.round, tool.id, tool.name)
              const next = m.tools.map((t) =>
                t.key === key ? toolFromStream(tool, isError ? 'error' : 'done') : t,
              )
              // A result without a matching start (defensive): append it.
              if (!m.tools.some((t) => t.key === key)) {
                next.push(toolFromStream(tool, isError ? 'error' : 'done'))
              }
              return { ...m, tools: next }
            })
          },
          onDone: (payload) => {
            dones.push(payload)
          },
          onError: (error) => {
            errors.push({ message: error.message })
          },
        })
      } catch (error) {
        errors.push({ message: errorMessage(error) })
      }

      // Settle the assistant bubble with the authoritative turn result.
      const donePayload = dones[0]
      const streamError = errors[0]
      if (donePayload) {
        const payload = donePayload
        patchMessage(assistantKey, (m) => ({
          ...m,
          text: payload.message,
          tools: payload.tool_trace.map(toolFromTrace),
          state: payload.state,
          status: 'done',
        }))
      } else if (streamError) {
        patchMessage(assistantKey, (m) => ({
          ...m,
          status: 'error',
          errorMessage: streamError.message,
        }))
      } else {
        // The stream ended without `done` or `error` — never pretend success.
        patchMessage(assistantKey, (m) => ({
          ...m,
          status: 'error',
          errorMessage: 'The response stream ended unexpectedly. Please try again.',
        }))
      }

      setStreaming(false)
      void refreshConversations()
      void refreshCart()
    },
    [streaming, patchMessage, refreshConversations, refreshCart, rememberTitle],
  )

  const startNew = useCallback(() => {
    if (streaming) return
    activeRef.current = null
    setActiveId(null)
    setMessages([])
  }, [streaming])

  const openConversation = useCallback(
    async (id: string) => {
      if (streaming || id === activeRef.current) return
      setHistoryLoading(true)
      try {
        const detail = await chatApi.getConversation(id)
        activeRef.current = detail.id
        setActiveId(detail.id)
        setMessages(messagesFromHistory(detail.messages, detail.state))
        const firstUser = detail.messages.find((m) => m.role === 'user')
        if (firstUser) rememberTitle(id, firstUser.content)
      } catch (error) {
        // Surface as a transient banner via a synthetic system bubble.
        setMessages([
          {
            key: uid('e'),
            role: 'assistant',
            text: '',
            tools: [],
            status: 'error',
            errorMessage: errorMessage(error),
          },
        ])
      } finally {
        setHistoryLoading(false)
      }
    },
    [streaming, rememberTitle],
  )

  const applyConversationState = useCallback(
    (state: ChatState) => {
      setMessages((prev) => {
        for (let i = prev.length - 1; i >= 0; i--) {
          if (prev[i].role === 'assistant') {
            const next = [...prev]
            next[i] = { ...next[i], state }
            return next
          }
        }
        return prev
      })
    },
    [],
  )

  // Load the conversation list when the session starts.
  useEffect(() => {
    if (status === 'authed') void refreshConversations()
  }, [status, refreshConversations])

  const value = useMemo<ChatContextValue>(
    () => ({
      messages,
      conversations,
      titles,
      activeId,
      streaming,
      historyLoading,
      send,
      startNew,
      openConversation,
      refreshConversations,
      applyConversationState,
    }),
    [
      messages,
      conversations,
      titles,
      activeId,
      streaming,
      historyLoading,
      send,
      startNew,
      openConversation,
      refreshConversations,
      applyConversationState,
    ],
  )

  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>
}

export function useChat(): ChatContextValue {
  const ctx = useContext(ChatContext)
  if (!ctx) throw new Error('useChat must be used within ChatProvider')
  return ctx
}
