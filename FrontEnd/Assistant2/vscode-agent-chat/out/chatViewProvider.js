"use strict";
var __createBinding = (this && this.__createBinding) || (Object.create ? (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    var desc = Object.getOwnPropertyDescriptor(m, k);
    if (!desc || ("get" in desc ? !m.__esModule : desc.writable || desc.configurable)) {
      desc = { enumerable: true, get: function() { return m[k]; } };
    }
    Object.defineProperty(o, k2, desc);
}) : (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    o[k2] = m[k];
}));
var __setModuleDefault = (this && this.__setModuleDefault) || (Object.create ? (function(o, v) {
    Object.defineProperty(o, "default", { enumerable: true, value: v });
}) : function(o, v) {
    o["default"] = v;
});
var __importStar = (this && this.__importStar) || (function () {
    var ownKeys = function(o) {
        ownKeys = Object.getOwnPropertyNames || function (o) {
            var ar = [];
            for (var k in o) if (Object.prototype.hasOwnProperty.call(o, k)) ar[ar.length] = k;
            return ar;
        };
        return ownKeys(o);
    };
    return function (mod) {
        if (mod && mod.__esModule) return mod;
        var result = {};
        if (mod != null) for (var k = ownKeys(mod), i = 0; i < k.length; i++) if (k[i] !== "default") __createBinding(result, mod, k[i]);
        __setModuleDefault(result, mod);
        return result;
    };
})();
Object.defineProperty(exports, "__esModule", { value: true });
exports.ChatViewProvider = void 0;
const vscode = __importStar(require("vscode"));
const crypto_1 = require("crypto");
const agentClient_1 = require("./agentClient");
/**
 * Webview sidebar that lets the user chat with the Agent2.py backend.
 * Every user message is sent with the current thread_id and the
 * workspace's repo_path; the reply is posted back into the panel.
 */
class ChatViewProvider {
    constructor(_extensionUri, _diffPreview) {
        this._extensionUri = _extensionUri;
        this._diffPreview = _diffPreview;
        this._threadId = (0, crypto_1.randomUUID)();
    }
    resolveWebviewView(webviewView) {
        this._view = webviewView;
        webviewView.webview.options = {
            enableScripts: true,
            localResourceRoots: [vscode.Uri.joinPath(this._extensionUri, 'media')],
        };
        webviewView.webview.html = this._getHtml(webviewView.webview);
        webviewView.webview.onDidReceiveMessage(async (msg) => {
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
    startNewSession() {
        this._threadId = (0, crypto_1.randomUUID)();
        this._post('sessionReset');
    }
    async _handleUserMessage(message) {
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
            .get('serverUrl', 'http://127.0.0.1:8000');
        const threadId = this._threadId;
        let reply;
        this._post('agentThinking', true);
        try {
            reply = await (0, agentClient_1.sendMessageToAgent)(trimmed, threadId, repoPath, baseUrl);
        }
        catch (err) {
            const text = err instanceof agentClient_1.AgentApiError ? err.message : `Unexpected error: ${err.message}`;
            reply = { response: `⚠️ ${text}` };
        }
        if (threadId !== this._threadId) {
            return; // the user started a new session while this was running
        }
        this._diffPreview.setFiles(reply.interrupt?.files ?? []);
        this._post('agentThinking', false);
        this._post('agentMessage', reply);
    }
    _getRepoPath() {
        return vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
    }
    _post(type, value) {
        this._view?.webview.postMessage({ type, value });
    }
    _getHtml(webview) {
        const scriptUri = webview.asWebviewUri(vscode.Uri.joinPath(this._extensionUri, 'media', 'main.js'));
        const styleUri = webview.asWebviewUri(vscode.Uri.joinPath(this._extensionUri, 'media', 'main.css'));
        const nonce = (0, crypto_1.randomBytes)(16).toString('hex');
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
exports.ChatViewProvider = ChatViewProvider;
ChatViewProvider.viewType = 'aiCodingAssistant.chatView';
//# sourceMappingURL=chatViewProvider.js.map