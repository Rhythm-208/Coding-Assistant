/**
 * Thin HTTP client for the Agent2.py FastAPI server.
 *
 *   POST /sessions
 *   body: { message: string, thread_id: string, repo_path: string }
 *   returns: { response: string, interrupt: object | null }
 *
 * The same call handles a normal chat turn AND answers a paused workflow.
 * `interrupt` is set while the server is waiting for a plan or diff review.
 */

import * as http from 'http';
import * as https from 'https';

export interface PlanStep {
  file: string;
  display_path?: string;
  instruction: string;
  action?: string;
}

export interface DiffHunk {
  old_start: number;
  old_count: number;
  new_start: number;
  new_count: number;
  lines: { type: 'context' | 'add' | 'remove'; content: string }[];
}

export interface DiffFile {
  file: string;
  display_path: string;
  is_new: boolean;
  new_content: string;
  hunks: DiffHunk[];
}

export interface AgentInterrupt {
  type: string;
  message?: string;
  diagnosis?: string;
  changes_to_make?: PlanStep[];
  files?: DiffFile[];
}

export interface AgentReply {
  response: string;
  interrupt?: AgentInterrupt | null;
}

export class AgentApiError extends Error {
  constructor(message: string, public readonly status?: number) {
    super(message);
    this.name = 'AgentApiError';
  }
}

/**
 * Sends one chat turn to the agent.
 *
 * Uses http.request rather than fetch: Node's fetch gives up after 5 minutes
 * without response headers, and a multi-file run can take longer than that.
 */
export async function sendMessageToAgent(
  message: string,
  threadId: string,
  repoPath: string,
  baseUrl: string
): Promise<AgentReply> {
  const body = JSON.stringify({ message, thread_id: threadId, repo_path: repoPath });

  let status: number;
  let text: string;
  try {
    ({ status, text } = await post(new URL('/sessions', baseUrl), body));
  } catch (err) {
    throw new AgentApiError(
      `Could not reach the agent server at ${baseUrl}. Is it running? Start it with start_backend.ps1. (${(err as Error).message})`
    );
  }

  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    data = undefined;
  }

  if (status !== 200 || !data) {
    const detail = (data as { detail?: unknown } | undefined)?.detail ?? text;
    throw new AgentApiError(
      `Agent request failed (${status}): ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`,
      status
    );
  }
  return data as AgentReply;
}

function post(url: URL, body: string): Promise<{ status: number; text: string }> {
  const client = url.protocol === 'https:' ? https : http;
  return new Promise((resolve, reject) => {
    const req = client.request(
      url,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body) },
      },
      (res) => {
        const chunks: Buffer[] = [];
        res.on('data', (c: Buffer) => chunks.push(c));
        res.on('end', () => resolve({ status: res.statusCode ?? 0, text: Buffer.concat(chunks).toString('utf8') }));
        res.on('error', reject);
      }
    );
    req.on('error', reject);
    req.end(body);
  });
}
