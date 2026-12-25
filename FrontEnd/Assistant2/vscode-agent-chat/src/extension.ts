import * as vscode from 'vscode';
import { ChatViewProvider } from './chatViewProvider';
import { DiffPreview } from './diffPreview';

export function activate(context: vscode.ExtensionContext): void {
  const diffPreview = new DiffPreview();
  const provider = new ChatViewProvider(context.extensionUri, diffPreview);

  context.subscriptions.push(
    diffPreview.register(),
    vscode.window.registerWebviewViewProvider(ChatViewProvider.viewType, provider, {
      // Keep the conversation (and any open review) when the sidebar is hidden.
      webviewOptions: { retainContextWhenHidden: true },
    }),
    vscode.commands.registerCommand('aiCodingAssistant.newSession', () => provider.startNewSession())
  );
}

export function deactivate(): void {}
