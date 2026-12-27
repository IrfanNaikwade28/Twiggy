/**
 * Chat endpoints: SSE streaming (POST /api/chat/stream) and conversation
 * history. The SSE contract mirrors backend/app/api/chat.py:
 *
 *   event: message_start   data: {type, conversation_id}
 *   event: message_delta   data: {type, text}
 *   event: tool_start      data: {type, round, id, name, arguments}
 *   event: tool_result     data: {type, round, id, name, payload}
 *   event: tool_error      data: {type, round, id, name, payload}
 *   event: done            data: {type, conversation_id, message, tool_trace,
 *                                 state, stopped_reason}
 *   event: error           data: {type, error, message, status}
 *
 * The last event of a successful turn is `done`.
 */

import { API_BASE, apiFetch, getToken, toApiError, ApiError } from './client'
import type { ChatState, ChatToolCall, ConversationDetail, ConversationSummary } from '../types'

export interface StreamTool {
  round: number
  id: string | null
  name: string
  arguments: Record<string, unknown>
  /** Raw payload from tool_result/tool_error (undefined while running). */
  payload?: ToolPayload
}

export interface ToolPayload {
  is_error: boolean
  result?: unknown
  error?: string
  message?: string
  status_code?: number | null
}

export interface DonePayload {
  conversation_id: string
  message: string
  /** Raw SSE trace entries: outcome under `payload` (see toolFromTrace). */
  tool_trace: ChatToolCall[]
  state: ChatState
  stopped_reason: string
}

export interface StreamHandlers {
  /** Fired as soon as the backend names the conversation (first message of a new chat too). */
  onConversationId?: (id: string) => void
  onDelta?: (text: string) => void
  onToolStart?: (tool: StreamTool) => void
  onToolResult?: (tool: StreamTool, isError: boolean) => void
  onDone?: (done: DonePayload) => void
  onError?: (error: { error: string; message: string }) => void
}

export async function streamChat(
  message: string,
  conversationId: string | null,
  handlers: StreamHandlers,
): Promise<void> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'text/event-stream',
  }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`

  let res: Response
  try {
    res = await fetch(`${API_BASE}/api/chat/stream`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ message, conversation_id: conversationId }),
    })
  } catch {
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Is the backend running?')
  }

  if (!res.ok) {
    const text = await res.text()
    let payload: unknown = null
    try {
      payload = JSON.parse(text)
    } catch {
      payload = null
    }
    throw toApiError(res.status, payload)
  }
  if (!res.body) {
    throw new ApiError(0, 'stream_error', 'The server returned no response stream.')
  }

  const dispatch = (block: string): void => {
    let event = 'message'
    let data = ''
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) data += line.slice(5).trim()
    }
    if (!data) return

    let payload: Record<string, unknown>
    try {
      payload = JSON.parse(data) as Record<string, unknown>
    } catch {
      return
    }

    switch (event) {
      case 'message_start': {
        const id = payload.conversation_id
        if (typeof id === 'string') handlers.onConversationId?.(id)
        break
      }
      case 'message_delta': {
        const text = payload.text
        if (typeof text === 'string' && text) handlers.onDelta?.(text)
        break
      }
      case 'tool_start': {
        handlers.onToolStart?.({
          round: Number(payload.round ?? 0),
          id: (payload.id as string | null) ?? null,
          name: String(payload.name ?? 'tool'),
          arguments: (payload.arguments as Record<string, unknown>) ?? {},
        })
        break
      }
      case 'tool_result':
      case 'tool_error': {
        const tool: StreamTool = {
          round: Number(payload.round ?? 0),
          id: (payload.id as string | null) ?? null,
          name: String(payload.name ?? 'tool'),
          arguments: (payload.arguments as Record<string, unknown>) ?? {},
          payload: payload.payload as ToolPayload,
        }
        handlers.onToolResult?.(tool, event === 'tool_error')
        break
      }
      case 'done': {
        handlers.onDone?.(payload as unknown as DonePayload)
        break
      }
      case 'error': {
        handlers.onError?.({
          error: String(payload.error ?? 'agent_error'),
          message: String(payload.message ?? 'The assistant failed to respond.'),
        })
        break
      }
      default:
        break
    }
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let boundary = buffer.indexOf('\n\n')
    while (boundary !== -1) {
      dispatch(buffer.slice(0, boundary))
      buffer = buffer.slice(boundary + 2)
      boundary = buffer.indexOf('\n\n')
    }
  }
  if (buffer.trim()) dispatch(buffer)
}

// ---------------------------------------------------------------------------
// Conversation history
// ---------------------------------------------------------------------------

export function listConversations(): Promise<ConversationSummary[]> {
  return apiFetch<{ conversations: ConversationSummary[] }>('/api/conversations').then(
    (res) => res.conversations,
  )
}

export function getConversation(id: string): Promise<ConversationDetail> {
  return apiFetch<ConversationDetail>(`/api/conversations/${id}`)
}
