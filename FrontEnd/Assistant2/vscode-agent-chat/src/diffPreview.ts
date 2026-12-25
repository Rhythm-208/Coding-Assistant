import * as vscode from 'vscode';
import { DiffFile } from './agentClient';

const SCHEME = 'ai-coding-assistant';

/**
 * Opens a proposed change in VS Code's own diff editor: the file on disk on
 * the left, the proposed content (which only exists in memory) on the right.
 */
export class DiffPreview implements vscode.TextDocumentContentProvider {
  private _files = new Map<string, DiffFile>();
  private _revision = 0;

  public register(): vscode.Disposable {
    return vscode.workspace.registerTextDocumentContentProvider(SCHEME, this);
  }

  public setFiles(files: DiffFile[]): void {
    this._files = new Map(files.map((f) => [f.file, f]));
    this._revision++; // new URIs, so VS Code doesn't show a cached older proposal
  }

  public provideTextDocumentContent(uri: vscode.Uri): string {
    const { file, side } = JSON.parse(uri.query) as { file: string; side: string };
    return side === 'proposed' ? this._files.get(file)?.new_content ?? '' : '';
  }

  public async open(file: string): Promise<void> {
    const entry = this._files.get(file);
    if (!entry) {
      return;
    }
    const left = entry.is_new ? this._uri(entry, 'empty') : vscode.Uri.file(entry.file);
    await vscode.commands.executeCommand(
      'vscode.diff',
      left,
      this._uri(entry, 'proposed'),
      `${entry.display_path} (${entry.is_new ? 'new file' : 'proposed changes'})`,
      { preview: true }
    );
  }

  private _uri(entry: DiffFile, side: string): vscode.Uri {
    return vscode.Uri.from({
      scheme: SCHEME,
      path: `/${entry.display_path}`, // keeps the extension, so syntax highlighting works
      query: JSON.stringify({ file: entry.file, side, revision: this._revision }),
    });
  }
}
