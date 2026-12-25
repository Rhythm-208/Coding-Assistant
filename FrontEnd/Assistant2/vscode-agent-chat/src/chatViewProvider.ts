import * as vscode from 'vscode';
import { randomBytes, randomUUID } from 'crypto';
import { sendMessageToAgent, AgentApiError, AgentReply } from './agentClient';
import { DiffPreview } from './diffPreview';

/**
 * Webview sidebar that lets the user chat with the Agent2.py backend.
 * Every user message is sent with the current thread_id and the
 * workspace's repo_path; the reply is posted back into the panel.
 */
export class ChatViewProvider implements vscode.WebviewViewProvider {
  public static readonly viewType = 'aiCodingAssistant.chatView';

  private _view?: vscode.WebviewView;
  private _threadId: string = randomUUID();

  constructor(private readonly _extensionUri: vscode.Uri, private readonly _diffPreview: DiffPreview) {}

  public resolveWebviewView(webviewView: vscode.WebviewView): void {
    this._view = webviewView;

    webviewView.webview.options = {
      enableScripts: true,
      localResourceRoots: [vscode.Uri.joinPath(this._extensionUri, 'media')],
    };

    webviewView.webview.html = this._getHtml(webviewView.webview);

    webviewView.webview.onDidReceiveMessage(async (msg: { type: string; value?: string }) => {
      switch (msg.type) {
        case 'userMessage':
          await this._handleUserMessage(msg.value ?? '');
          break;
        case 'openDiff':
          await this._diffPreview.open(msg.value ?? '');
          break;
        case 'newSession':
          this.startNewSession();
          break;
      }
    });
  }

  /** Called from the command palette or the panel's button to start a fresh thread. */
  public startNewSession(): void {
    this._threadId = randomUUID();
    this._post('sessionReset');
  }

  private async _handleUserMessage(message: string): Promise<void> {
    const trimmed = message.trim();
    if (!trimmed) {
      return;
    }

    const repoPath = this._getRepoPath();
    if (!repoPath) {
      this._post('agentMessage', {
        response: 'No workspace folder is open. Open the repo you want the assistant to work on and try again.',
      });
      return;
    }

    const baseUrl = vscode.workspace
      .getConfiguration('aiCodingAssistant')
      .get<string>('serverUrl', 'http://127.0.0.1:8000');

    const threadId = this._threadId;
    let reply: AgentReply;
    this._post('agentThinking', true);
    try {
      reply = await sendMessageToAgent(trimmed, threadId, repoPath, baseUrl);
    } catch (err) {
      const text = err instanceof AgentApiError ? err.message : `Unexpected error: ${(err as Error).message}`;
      reply = { response: `⚠️ ${text}` };
    }

    if (threadId !== this._threadId) {
      return; // the user started a new session while this was running
    }
    this._diffPreview.setFiles(reply.interrupt?.files ?? []);
    this._post('agentThinking', false);
    this._post('agentMessage', reply);
  }

  private _getRepoPath(): string | undefined {
    return vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
  }

  private _post(type: string, value?: unknown): void {
    this._view?.webview.postMessage({ type, value });
  }

  private _getHtml(webview: vscode.Webview): string {
    const scriptUri = webview.asWebviewUri(vscode.Uri.joinPath(this._extensionUri, 'media', 'main.js'));
    const styleUri = webview.asWebviewUri(vscode.Uri.joinPath(this._extensionUri, 'media', 'main.css'));
    const nonce = randomBytes(16).toString('hex');

    return /* html */ `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta
    http-equiv="Content-Security-Policy"
    content="default-src 'none'; style-src ${webview.cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}';"
  />
  <link href="${styleUri}" rel="stylesheet" />
  <title>AI Coding Assistant</title>
</head>
<body>
  <div id="toolbar">
    <button id="new-session-btn" title="Start a new conversation">New session</button>
  </div>
  <div id="chat-log" role="log"></div>
  <div id="input-row">
    <textarea id="message-input" rows="2" aria-label="Message" placeholder="Ask about the code, or describe a bug to fix or a feature to add…"></textarea>
    <button id="send-btn">Send</button>
  </div>
  <script nonce="${nonce}" src="${scriptUri}"></script>
</body>
</html>`;
  }
}
