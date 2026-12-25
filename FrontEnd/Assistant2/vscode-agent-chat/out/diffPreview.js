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
exports.DiffPreview = void 0;
const vscode = __importStar(require("vscode"));
const SCHEME = 'ai-coding-assistant';
/**
 * Opens a proposed change in VS Code's own diff editor: the file on disk on
 * the left, the proposed content (which only exists in memory) on the right.
 */
class DiffPreview {
    constructor() {
        this._files = new Map();
        this._revision = 0;
    }
    register() {
        return vscode.workspace.registerTextDocumentContentProvider(SCHEME, this);
    }
    setFiles(files) {
        this._files = new Map(files.map((f) => [f.file, f]));
        this._revision++; // new URIs, so VS Code doesn't show a cached older proposal
    }
    provideTextDocumentContent(uri) {
        const { file, side } = JSON.parse(uri.query);
        return side === 'proposed' ? this._files.get(file)?.new_content ?? '' : '';
    }
    async open(file) {
        const entry = this._files.get(file);
        if (!entry) {
            return;
        }
        const left = entry.is_new ? this._uri(entry, 'empty') : vscode.Uri.file(entry.file);
        await vscode.commands.executeCommand('vscode.diff', left, this._uri(entry, 'proposed'), `${entry.display_path} (${entry.is_new ? 'new file' : 'proposed changes'})`, { preview: true });
    }
    _uri(entry, side) {
        return vscode.Uri.from({
            scheme: SCHEME,
            path: `/${entry.display_path}`, // keeps the extension, so syntax highlighting works
            query: JSON.stringify({ file: entry.file, side, revision: this._revision }),
        });
    }
}
exports.DiffPreview = DiffPreview;
//# sourceMappingURL=diffPreview.js.map