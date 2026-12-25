"use strict";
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
exports.AgentApiError = void 0;
exports.sendMessageToAgent = sendMessageToAgent;
const http = __importStar(require("http"));
const https = __importStar(require("https"));
class AgentApiError extends Error {
    constructor(message, status) {
        super(message);
        this.status = status;
        this.name = 'AgentApiError';
    }
}
exports.AgentApiError = AgentApiError;
/**
 * Sends one chat turn to the agent.
 *
 * Uses http.request rather than fetch: Node's fetch gives up after 5 minutes
 * without response headers, and a multi-file run can take longer than that.
 */
async function sendMessageToAgent(message, threadId, repoPath, baseUrl) {
    const body = JSON.stringify({ message, thread_id: threadId, repo_path: repoPath });
    let status;
    let text;
    try {
        ({ status, text } = await post(new URL('/sessions', baseUrl), body));
    }
    catch (err) {
        throw new AgentApiError(`Could not reach the agent server at ${baseUrl}. Is it running? Start it with start_backend.ps1. (${err.message})`);
    }
    let data;
    try {
        data = JSON.parse(text);
    }
    catch {
        data = undefined;
    }
    if (status !== 200 || !data) {
        const detail = data?.detail ?? text;
        throw new AgentApiError(`Agent request failed (${status}): ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`, status);
    }
    return data;
}
function post(url, body) {
    const client = url.protocol === 'https:' ? https : http;
    return new Promise((resolve, reject) => {
        const req = client.request(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body) },
        }, (res) => {
            const chunks = [];
            res.on('data', (c) => chunks.push(c));
            res.on('end', () => resolve({ status: res.statusCode ?? 0, text: Buffer.concat(chunks).toString('utf8') }));
            res.on('error', reject);
        });
        req.on('error', reject);
        req.end(body);
    });
}
//# sourceMappingURL=agentClient.js.map